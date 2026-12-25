"""M2 fixtures: a real Operator on a temp data folder, a private copy of the registries (tests may change rules),
an owner key, a scripted checker client and an outbox wired to the CURRENT registry (re-read at every gate)."""
import shutil, sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
NOW = "2026-01-05T08:00:00+00:00"


class ScriptedClient:
    """A checker client with a scripted answer (no network). cost_class as a real client would have."""
    def __init__(self, answers, name="scripted", cost_class="free"):
        self.answers, self.name, self.cost_class, self.prompts = list(answers), name, cost_class, []

    def ask(self, prompt):
        from opdesk.checker import Answer, ClientError
        self.prompts.append(prompt)
        a = self.answers.pop(0) if self.answers else '{"verdict": "pass", "reasons": []}'
        if isinstance(a, Exception):
            raise ClientError(str(a))
        return Answer(a, self.name, self.cost_class, 0.0 if self.cost_class == "free" else None)


class Env:
    def __init__(self, tmp_path, monkeypatch):
        self.m = monkeypatch
        monkeypatch.setenv("OPDESK_DATA_DIR", str(tmp_path))
        self.regdir = tmp_path / "registries"
        shutil.copytree(ROOT / "registries", self.regdir)
        monkeypatch.setenv("OPDESK_REGISTRY_DIR", str(self.regdir))
        from opdesk import owner, registry, outbox
        from opdesk.service import Operator
        self.op = Operator(tmp_path)
        self.c = self.op.conn
        owner.init_key(self.op.dir)
        self.registry = registry
        self.outbox = outbox.Outbox(self.op, lambda: registry.load(self.regdir))
        self.run = "run-m2"
        from m1.helpers import start_args
        self.op.call("start_session", start_args(self.run))

    def reg(self):
        return self.registry.load(self.regdir)

    def edit_rules(self, fn):
        p = self.regdir / "rules.yaml"
        d = yaml.safe_load(p.read_text()); fn(d); p.write_text(yaml.safe_dump(d, sort_keys=False))

    def edit_product(self, fn, name="delivery-harness.yaml"):
        p = self.regdir / "products" / name
        d = yaml.safe_load(p.read_text()); fn(d); p.write_text(yaml.safe_dump(d, sort_keys=False))

    def sign(self, action):
        from opdesk import owner
        return owner.sign(self.op.dir, action)

    def proposal(self, aid="a1", kind="send_message", body="Hello, a short note about our pilot.", person="p1", **kw):
        from opdesk.policy import Proposal
        from opdesk.policy import OWNER_KINDS
        payload = {"to": "owner" if kind in OWNER_KINDS else person, "subject": "Pilot", "body": body}
        return Proposal(action_id=aid, agent=kw.pop("agent", "outreach"), kind=kind, payload=payload, run_id=kw.pop("run_id", self.run),
                        person_id=person, prospect_id=kw.pop("prospect_id", f"team-{person}"),
                        product_id=kw.pop("product_id", "delivery-harness"), **kw)

    def check_pass(self, p, client=None):
        from opdesk import checker
        return checker.check(self.c, self.reg(), p, [client or ScriptedClient(['{"verdict": "pass", "reasons": []}'])])

    def approve(self, p, now=NOW, decision="approved"):
        from opdesk import approvals, policy
        from opdesk.db import tx
        reg = self.reg()
        d = policy.decide(self.c, reg, p, now)
        with tx(self.c):
            aid = approvals.create(self.c, reg, p, now, "summary", "send it", "do not send")
        row = self.c.execute("SELECT action_hash FROM approval_requests WHERE approval_id=?", (aid,)).fetchone()
        approvals.decide(self.c, self.op.dir, aid, decision,
                         self.sign(("approve", aid, row["action_hash"], decision, "ok")), "ok", now)
        return aid

    def apr(self, action):
        """The newest approval request id of an action (ids are digests of action, envelope, policy and conditions)."""
        aid = action if isinstance(action, str) else action.action_id
        r = self.c.execute("SELECT approval_id FROM approval_requests WHERE action_id=? ORDER BY created_at DESC,"
                           " rowid DESC LIMIT 1", (aid,)).fetchone()
        return r[0] if r else f"apr:none-for-{aid}"

    def approve_id(self, aid, now=NOW, decision="approved"):
        """The owner answers an existing request (signed, nonce used once)."""
        from opdesk import approvals
        h = self.c.execute("SELECT action_hash FROM approval_requests WHERE approval_id=?", (aid,)).fetchone()[0]
        return approvals.decide(self.c, self.op.dir, aid, decision, self.sign(("approve", aid, h, decision, "ok")),
                                "ok", now)

    def ready(self, p, now=NOW):
        """Checked and approved: what admission needs for a WAIT-tier message."""
        self.check_pass(p)
        return self.approve(p, now)

    def sent(self, person=None):
        from opdesk.outbox import SandboxMail
        return SandboxMail(self.op.dir).count(person)


@pytest.fixture
def env(tmp_path, monkeypatch):
    return Env(tmp_path, monkeypatch)
