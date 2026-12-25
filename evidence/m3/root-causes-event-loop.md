# Root cause: approved agent workflows never finish (written BEFORE the fix, 25 Dec)
Symptom: tests/m3/test_m3_08_event_loop.py 4 failed; after the owner approves and a tick arrives, the agent_task
workflow runs its wait node again and stays 'waiting'; no node:finish, nothing admitted.
Root cause (Claude's code, src/opdesk/workflow.py advance()): it resumes with `Command(resume={})`. LangGraph 1.3.6
(pregel/_loop.py:1078) treats a dict whose keys are all interrupt ids as a RESUME MAP; an empty dict qualifies
(all() of no keys is True), so it maps no interrupt, the wait node re-executes and interrupt() pauses again.
Fix: resume with a plain non-dict value ("settled"). The value still grants nothing: finish re-reads every approval
state and stored envelope itself.

# Two wiring defects found while building the four-week driver (written BEFORE the fixes; both Claude's code)
EL2 owner answers cannot reach the inquiry agent. Contract A6 defines owner answers as their own normalized kind
`owner.answer` {from, question_id, body, in_reply_to}, and inquiry.record_answer accepts only that kind. But
App.route (src/opdesk/server.py) maps only `mail.received` from an owner person to inquiry-agent, passing a
mail.received event (rejected by the inquiry code: "expected owner.answer"), and does not map `owner.answer` at all
(recorded as not routed). My event-loop test only checked that a workflow was created, not that the answer was stored,
so it passed while the path was broken.
EL3 a question meant for the owner's assistant reaches the owner instead. The inquiry notice keeps the policy
destination to="owner" and names the person in payload "addressee"; the sandbox owner inbox stores only payload["to"],
so the intended person is lost and the market treats every question as sent to owner-developer.
Fixes: route `owner.answer` (from an owner person, with question_id and body) to inquiry-agent; an owner person's
`mail.received` is recorded as not routed (no question id; never guessed). The sandbox owner inbox records the
addressee when present. Tests check the stored answer, not only the workflow.
Revision of the EL2 fix (before any commit): `owner.answer` is NOT one of the six front-door kinds of the frozen
operator contract (service.CONTRACT_KINDS), so it must not be added there. An owner answer arrives as mail.received
from an owner person whose in_reply_to is the provider key (outbox action_key) of the question notice we sent; the
router finds that question through outbox.action_id -> inquiries.action_id and builds the internal owner.answer event
(contract A6). Owner mail that replies to no question of ours is recorded as not routed.
