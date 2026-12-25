# Root causes: first run of Codex's agents code against Claude's independent tests (25 Dec, written BEFORE any fix)

First run: 25 passed, 13 failed (tests/m3/test_m3_03_agents.py + test_m3_04_inquiry.py). Each failure traced to its cause:

## Faults in Codex's code (fix in code + regression test)
- AG1 intents.py `unsupported_request`: "existing" / "legacy" must be followed IMMEDIATELY by system/code/app...,
  so "change our existing Java system" (persona B3, market/sim.py:50) is not recognised and goes to `unclear`.
- AG2 inquiry.py `_ZONE`: the look-ahead `(?![\d.:])` rejects a zone followed by a full stop, so
  "... 13:00-17:00 UTC+3." (end of sentence) is reported as having no time zone.
- AG3 inquiry.py `parse_daily_cap`: "more than" is in the vague list, so the exact cap "No more than 5 per day" is vague.

## Fault in Claude's registry text (fix in data + invariant test)
- AG4 registries/products/delivery-harness.yaml `delivers` (written by Claude in M3) repeats five consecutive words of
  claim C1 ("order to a released, live app"). The outreach playbook prints `delivers`, so EVERY introduction is held
  by the M2 rule R04 (claim wording without declaring the claim). The rule is right; the text is wrong.

## Faults in Claude's tests (fix the test; the code was right or the contract was silent)
- AG5 five tests read the checker prompt with `split("<message>")[1]`; the prompt header itself contains "<message>",
  so they examined the header and rules, not the message. Two tests that passed were therefore not checking the message.
- AG6 the third-change test sent `data.change_request.number`, a shape the contract never defines; the code reads
  `change_number` (task data, payload or detail).
- AG7 inquiry tests wrapped `record_answer` in the caller's transaction; the contract does not say the caller owns the
  transaction, and `record_answer` writes memory through `memory.put`, which owns its own.

## Contract gap (decided, recorded as decision I-47)
- AG8 `provisional_prospects`: the contract says "some criteria missing"; Codex counts only prospects with at least
  one piece of evidence, so an interested prospect with no evidence yet is reported nowhere. Decision: a prospect is
  provisional when it is active (stage not cold, lost or opted_out) or has evidence, and is not fully qualified.

## Classification of the 13 original failures (user asked for exact counts; Codex code untouched)
| # | test | cause | class |
|---|------|-------|-------|
| 1 | outreach waits for the owner | AG4 delivers text repeats C1 wording | data defect (Claude) |
| 2 | b3 unsupported request | AG1 | implementation defect (Codex) |
| 3 | b5 return after weeks | AG5 wrong prompt section | test defect (Claude) |
| 4 | unqualified booking never counts | expected "interested only" to be provisional: contradicts decision 5 | test defect (Claude) + contract gap |
| 5 | third change goes to the owner | AG6 field not in contract | test defect (Claude) |
| 6-7 | parse_call_hours "UTC+3." / "UTC+0." | AG2 | implementation defect (Codex) |
| 8 | parse_daily_cap "No more than 5" | AG3 | implementation defect (Codex) |
| 9 | vague answer kept | AG7 caller transaction | test defect (Claude) |
| 10 | contradictory answers held | AG7, then AG2 ("UTC+3.") | test defect + implementation defect |
| 11 | confirmed rule becomes a version | AG7 only | test defect (Claude) |
| 12 | confirmation must be the owner's | AG7, then AG2 | test defect + implementation defect |
| 13 | owner resolves a contradiction | AG7, AG2, and confirm() accepts only 'answered' status | test + implementation + contract gap (CG2) |

Totals by primary cause: test defects 7 (3,4,5,9,10,11,12 have a Claude test fault; 10 and 12 also hit AG2), data defect 1,
implementation defects 3 distinct (AG1, AG2, AG3) affecting 7 tests, contract gaps 2 (CG1 qualification categories of
decision 5 never carried into contract A; CG2 how the owner resolves a contradiction is not defined).
A further Claude test bug was introduced and caught while correcting (variable `msg` shadowed the helper in b2); fixed.

## Corrected baseline (tests corrected, Codex code untouched): 15 failed, 32 passed
Original-suite failures remaining: b3 (AG1), unqualified booking (CG1), parse x3 (AG2, AG3), contradictory (AG2),
confirmation (AG2), resolve contradiction (AG2 + CG2), b2 (Claude shadow bug, fixed: now passes); plus new regression tests.

## Test corrections did not weaken acceptance criteria
- AG5: msg() returns exactly the judged message; before, tests examined header+rules text, so they are now STRICTER
  (b2 now really checks the message). Every assertion kept.
- AG6: same assertion (pilot_scope_confirm proposed; nothing about the change sent to the customer); only the input
  field name changed to the one the code reads.
- AG7: same function, same inputs, same assertions; only the extra outer transaction removed.
- AG4: data text changed; R04 kept unchanged; new invariant test makes it permanent.
- CG1: the decision-5 test will assert interested-only is NOT provisional (stricter than before), pending the mapping.

## Fix of AG1-AG3 (user approved; implemented by Codex, reviewed by Claude)
Reproduced first on Codex's untouched code: 9 targeted regression cases failed (AG1 3, AG2 3, AG3 3).
Codex patch review: the three defect hunks are correct. Codex ALSO changed 5 unrelated places, 3 of them harmful:
budget regex altered, "I make the final decision" no longer recognised, open_questions() test replaced by
`q["id"] in ("confirmed",)` (confirmed questions would be asked again); plus a variable rename and a cosmetic line.
All unrelated changes rejected; only the three hunks applied verbatim (diff against the original = exactly 3 hunks).
After: all AG1-AG3 cases and nearby edge cases pass (14 + 8 + 7 cases incl. negatives); 3 remaining failures were
exactly the contract gaps CG1 and CG2, then decided by the user (I-47, I-48).

## CG1/CG2 (user decisions I-47, I-48; implemented by Codex, reviewed by Claude)
Tests written first; on the code before the change they failed only for the missing features (6x KeyError
'interested_prospects', 2x contradiction refused). Codex patch: 5 hunks, all within scope, nothing unrelated.
One review finding, Claude's fault: the prompt said contact_events has a prospect_id column; it does not, so the
connection query would fail. Corrected by removing that join condition (the person must be listed in this
prospect's own directory entry, which ties them to it).

## AG9 (found by the I-47 test test_cg1_no_need_means_not_provisional; written before the fix)
Root cause: intents._FACTS "need" accepts "we need" followed by ANY text, so "We need it by February." (a timing
statement whose object is the pronoun "it") is recorded as a need observation as well as timing. A prospect could then
be counted provisionally qualified without ever stating a need, weakening I-47. Implementation defect (Codex).
Required: a need whose object is only a pronoun (it/this/that/them/one) is not a need; real needs still are.

## Rejected unrelated changes in Codex's AG1-AG3 patch, and the regressions each would have introduced
| # | file / place | Codex's change | regression it would cause |
|---|--------------|----------------|---------------------------|
| R1 | intents.py `_FACTS` budget, 2nd alternative | `(?:is\s+(?:our|my|the)\s+)?budget` -> `(?:is\s+(?:our|my|the\s+)?budget` | the closing group moved: "$2,000 is our budget" no longer matches (the `\s+` after our/my is lost), so a stated budget is not recorded and the prospect can never become fully qualified |
| R2 | intents.py `_FACTS` authority | removed `(?:final\s+)?` from "make the decision" | "I make the final decision" is no longer an authority statement; qualification loses real evidence |
| R3 | inquiry.py `open_questions` | `if status(c, run_id, q["id"]) == "confirmed"` -> `if q["id"] in ("confirmed",)` | always false: confirmed questions stay "open" and would be asked again; also breaks the I-48 owner-change path (param set but question re-asked) |
| R4 | inquiry.py `status` | variable `row` renamed `result` | none functionally; rejected as out of scope |
| R5 | inquiry.py `record_answer` | `memory.get(...)` call split over two lines | none functionally; rejected as out of scope |
The CG patch (second Codex task) and AG9 prompt state that unrelated edits are rejected; the CG patch contained none.
I-48 scope test: test_i48_conflict_resolution_does_not_restrict_the_owners_own_rule_changes (passes: the owner's signed
registry change sets a value nobody answered while the question is contradictory).

## AG9 fix (Codex) review
Applied: the need pattern line only. Rejected unrelated changes:
| R6 | intents.py decline | `no[,\s]+thank\s+you` -> bare `thank\s+you` | "Thank you, we are interested" would be a DECLINE: contact stops and the prospect is marked lost |
| R7 | intents.py scheduling | `\d{1,2}(?::\d\d|\s*[ap]m)` -> `\d{1,2}(?::\d\d)?\s*[ap]m` | "available Tuesday 14:00" (24-hour time) no longer a call request |
Guard proof: tests r6_r7 run on a full scratch copy holding Codex's returned intents.py: 2 failed (R6, R7) of 3; on
the kept code 3 passed. Method note: tests/conftest.py puts the repo's own src first on sys.path, so a pre-fix proof
must run from a full copy of the repo (src + tests), never by PYTHONPATH alone. The M3 delivery pre-fix run
(evidence/m3/delivery-prefix-run.txt) used such a full copy (scratchpad m3pre holds tests/), so it stands.
