"""M3 fixtures: the M2 environment, but every registry read is the RUN's current registry (files + recorded owner
changes, amendment M3-A2), as the outbox gate reads it."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from m2.conftest import NOW, Env as M2Env, ScriptedClient  # noqa: E402,F401


class Env(M2Env):
    def reg(self, run=None):
        from opdesk import registry
        return registry.current(self.c, run or self.run, registry.load(self.regdir))

    def change(self, patch, why="owner change", at_v=NOW, who="owner-developer", run=None):
        """The owner's signed run-time change (M3-A2)."""
        from opdesk import owner, registry
        from opdesk.db import tx
        run = run or self.run
        proof = owner.sign(self.op.dir, registry.change_action(run, patch, why))
        with tx(self.c):
            return registry.record_change(self.c, self.op.dir, run, patch, why, who, at_v, proof, "test",
                                          base=registry.load(self.regdir))

    def set_call_hours(self, hours=None):
        self.change([{"op": "set", "path": "params.call_hours",
                      "value": hours or {"weekdays": [1, 3], "start": "13:00", "end": "17:00", "utc_offset_hours": 3}}],
                    why="call hours")


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)


PASS = '{"verdict": "pass", "reasons": []}'


class Agents:
    """The shared executor (contract A2) wired to the local market's PUBLIC directory and a scripted checker."""

    def __init__(self, env, verdicts=None):
        from market.sim import PublicDirectory
        from opdesk import registry
        from opdesk.agents.executor import Executor
        self.env = env
        self.client = ScriptedClient(verdicts or [PASS] * 200)
        self.ex = Executor(env.op, env.outbox, [self.client], PublicDirectory(ROOT / "market"),
                           lambda: registry.load(env.regdir))

    def task(self, kind, now=NOW, **kw):
        from opdesk.agents.types import Task
        return Task(kind=kind, run_id=self.env.run, now_v=now, **kw)

    def run(self, agent, kind, now=NOW, **kw):
        return self.ex.run(agent, self.task(kind, now, **kw))

    def mail(self, person, company, body, now=NOW, eid=None, subject="Re: pilot"):
        ev = {"event_id": eid or f"ev-{person}-{abs(hash(body)) % 10**8}", "kind": "mail.received", "virtual_now": now,
              "payload": {"from": person, "company": company, "subject": subject, "body": body, "in_reply_to": None}}
        return self.run("conversation-agent", "mail_received", now, prospect_id=company, person_id=person, event=ev)

    def results(self, out, kind=None):
        return [r for r in out["results"] if kind is None or r["kind"] == kind]


@pytest.fixture
def ag(env):
    return Agents(env)
