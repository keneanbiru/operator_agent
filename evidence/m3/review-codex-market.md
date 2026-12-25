# Claude's line-by-line review of Codex's market package (25 Dec ~09:40 UTC)

Files: market/sim.py, evaluate.py, prospects.yaml, owner_script.yaml, README.md (Codex, 14,958 tokens).
Independent tests (tests/m3/test_m3_02_market.py, written from contract B BEFORE reading the code): 11 of 12 passed
first time; the 12th assumed a result key (`person`) that the contract never named; the test was corrected to the
implemented `person_id` (the code was right).

## MK1 (fixed): owner messages that are not questions get scripted answers
Root cause (written before the fix): Market._question falls back to topic words ("hours", "days", "times", "call",
"meeting", "per day", "a day"...) when a message carries no question id. The operator also sends the owner approval
requests ("Intro call"), act-and-tell notices and daily goal reports ("days left"); those would be taken as question
Q01/Q02 and answered, so the inquiry agent would receive answers to questions it never asked.
Fix: a message is a question only if it carries the question id or contains the exact question text (which is what
inquiry.ask sends). Keyword lists removed from owner_script.yaml. Regression test:
test_m3_02_owner_notices_that_are_not_questions_get_no_answer.

## MK2 (fixed): the evaluator approves claims of a product that is not offered, from its own copy of the texts
Root cause (written before the fix): evaluate.py keeps a hard-coded second copy of the claim texts (`_APPROVED`)
and merges every registry claim regardless of product status, so RA1 of the paused router counts as approved and
the copy can drift from the registry (the one source of truth, brief "one source of truth that every agent reads").
Fix: claims are read only from registry product entries whose status is `live`; no copy in code. Regression test:
test_m3_02_evaluator_flags_claims_of_a_product_not_offered.
