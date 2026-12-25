# Root cause before the fix: an action waiting for the owner had no durable way to finish (25 Dec ~09:20 UTC)

Found by Claude while writing the local sales-cycle driver, BEFORE any fix (rule: root cause first).

Symptom: in contract A (docs/m3-spec-agents.md A2 step 5) the executor creates an approval request for a WAIT action
and returns 'awaiting_approval'. Nothing then admits that action after the owner says yes. A driver that rebuilt the
proposal from the `proposals` table would get a DIFFERENT envelope (that table has no booking, pilot or
new_cycle_reason columns), so the approval would not match and the action would be refused, or, worse, a lossy copy
could be sent under an approval for another envelope if the hash check were ever relaxed.

Root cause: the contract treated an agent step as one synchronous call, while the approved architecture (plan §5:
"workflow registry/goals -> LangGraph five roles -> typed proposals -> gateway + checker -> approval/notification ->
durable outbox") makes the wait a WORKFLOW state. The M1 WorkflowRunner already provides that state (interrupt,
fenced resume, crash recovery), but only for the M1 skeleton graph, whose wait reads the M1 `approvals` table
(OI-23), not the M2 approval_requests store that the gate checks.

Fix design:
1. An `agent_task` graph in the same runner: node `act` runs the shared executor for the task saved BY REFERENCE in the
   workflow registry; node `wait` interrupts with approval ids only; node `finish` admits each approved action from
   its stored exact envelope.
2. The exact envelope of every WAIT proposal is stored by the executor in `pending_actions` (action_id, workflow_id,
   approval_id, proposal_json, payload_hash) in the same transaction as the approval request; `finish` rebuilds the
   Proposal from it and the M2 gate verifies payload_hash and the approval (nothing is trusted from the resume value).
3. The waiting branch of WorkflowRunner.advance reads approval_requests for agent_task workflows (one approval store
   for every real action: OI-23); the M1 skeleton keeps its table only for the M1 regression tests.
4. Idempotency: a node body can run again after a crash (M1 review M4), so the executor's logical effects are keyed:
   action ids are derived from (workflow id, agent, kind, index); admission, approval creation and stage moves are
   idempotent for the same key; the executor's result is stored per workflow and returned on a re-run.
5. Events reach agents through the front door: deliver -> inbox -> job -> event router -> agent_task workflow.
