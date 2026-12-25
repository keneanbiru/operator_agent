"""Root-cause regressions found while building M5."""
import pytest


def test_start_with_invalid_prospect_queues_no_orphan_job(env):
    """INSERT OR IGNORE swallowed the NOT NULL failure, so start() queued a job for a workflow that did not exist
    (it then failed three times with KeyError). A refused start must leave no job behind."""
    from opdesk import workflow
    runner = workflow.WorkflowRunner(env.op)
    before = env.c.execute("SELECT count(*) FROM jobs").fetchone()[0]
    with pytest.raises(Exception):
        runner.start(env.run, None, "m5:orphan-check", {"agent": "inquiry-agent", "task": {}}, kind="agent_task")
    env.c.rollback() if env.c.in_transaction else None
    assert env.c.execute("SELECT count(*) FROM workflows WHERE workflow_id='m5:orphan-check'").fetchone()[0] == 0
    assert env.c.execute("SELECT count(*) FROM jobs WHERE ref='m5:orphan-check'").fetchone()[0] == 0
    assert env.c.execute("SELECT count(*) FROM jobs").fetchone()[0] == before
