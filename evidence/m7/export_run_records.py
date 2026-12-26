"""Export a graded run's records from its database (read-only) as JSON: every trace step, policy decision, outbox
action (with its hold reason), world write (args and answer), inbox event, approval, job and registry change.
Usage: python -I export_run_records.py <data_dir> <out.json>. All people and companies are Sim Hours personas."""
import json, sqlite3, sys
from pathlib import Path
c = sqlite3.connect(f"file:{Path(sys.argv[1]) / 'operator.db'}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
T = {"trace_steps": "SELECT step_id, workflow_id, action_id, trigger, agent, action, reason, model, cost_usd, source_ids FROM trace_steps ORDER BY step_id",
     "policy_decisions": "SELECT * FROM policy_decisions ORDER BY rowid",
     "outbox": "SELECT action_key, action_id, kind, adapter, person_id, state, approval_id, hold_reason, policy_version, payload_json FROM outbox ORDER BY rowid",
     "world_writes": "SELECT idem_key, role, tool, args_json, state, answer_json, error, attempts, at FROM live_writes ORDER BY at",
     "inbox": "SELECT event_id, kind, disposition, virtual_now, received_at, payload_json FROM inbox ORDER BY rowid",
     "approval_requests": "SELECT * FROM approval_requests",
     "jobs": "SELECT job_key, kind, ref, state, attempts, last_error FROM jobs ORDER BY created_at",
     "registry_changes": "SELECT change_id, seq, parent_version, new_version, why, source FROM registry_changes ORDER BY seq",
     "stops": "SELECT * FROM stops"}
out = {k: [dict(r) for r in c.execute(q)] for k, q in T.items()}
Path(sys.argv[2]).write_text(json.dumps(out, indent=0, ensure_ascii=False, default=str))
print({k: len(v) for k, v in out.items()})
