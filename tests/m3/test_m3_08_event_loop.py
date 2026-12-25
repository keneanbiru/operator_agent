"""Events reach agents through the front door, and an action that waits for the owner finishes exactly once after the
owner's answer (evidence/m3/root-causes-agent-wait.md). deliver -> inbox -> job -> event router -> agent_task
workflow (LangGraph runner of M1) -> executor -> approval_requests (one store, OI-23) -> owner -> finish -> outbox."""
import json

import pytest

from m3.conftest import NOW, ROOT, ScriptedClient

PASS = '{"verdict": "pass", "reasons": []}'
T1 = "2026-01-05T09:00:00+00:00"
T2 = "2026-01-05T12:00:00+00:00"


class Loop:
    def __init__(self, env, verdicts=None):
        from market.sim import PublicDirectory
        from opdesk import registry
        from opdesk.agents.executor import Executor
        from opdesk.server import App
        self.env = env
        self.client = ScriptedClient(verdicts or [PASS] * 200)

        def factory(op):
            ob = env.outbox
            return Executor(op, ob, [self.client], PublicDirectory(ROOT / "market"),
                            lambda: registry.load(env.regdir)), ob
        self.factory = factory
        self.app = App(env.op.dir, workers=1, executor_factory=factory)
        self.app.op = env.op                     # one connection for the whole test (same database)
        self.app.runner.op = env.op

    def deliver(self, eid, kind, payload, now):
        return self.env.op.call("deliver", {"event_id": eid, "kind": kind, "virtual_now": now, "payload": payload})

    def mail(self, eid, person, company, body, now=T1):
        return self.deliver(eid, "mail.received", {"from": person, "company": company, "subject": "Re", "body": body,
                                                   "in_reply_to": None}, now)

    def drain(self, limit=50):
        n = 0
        while self.app.workers.run_one() and n < limit:
            n += 1
        return n

    def wf(self, eid, agent="conversation-agent"):
        return self.env.c.execute("SELECT * FROM workflows WHERE workflow_id=?", (f"evt:{eid}:{agent}",)).fetchone()

    def owner(self, decision="approved"):
        aids = [r[0] for r in self.env.c.execute("SELECT approval_id FROM approval_requests WHERE state='pending'")]
        for a in aids:
            self.env.approve_id(a, T2, decision)
        return aids


@pytest.fixture
def loop(env):
    return Loop(env)


def outbox_rows(env, kind=None):
    q = "SELECT * FROM outbox WHERE action_key LIKE 'act:%'" + (" AND kind=?" if kind else "")
    return env.c.execute(q, (kind,) if kind else ()).fetchall()


def test_event_becomes_a_workflow_that_waits_then_finishes_once(env, loop):
    assert loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")["status"] == "accepted"
    loop.drain()
    wf = loop.wf("e1")
    assert wf is not None and wf["kind"] == "agent_task" and wf["state"] == "waiting"
    assert outbox_rows(env, "send_message") == []                      # nothing goes before the owner answers
    aids = loop.owner()
    assert aids
    loop.deliver("tick1", "tick", {}, T2)
    loop.drain()
    assert loop.wf("e1")["state"] == "completed"
    rows = outbox_rows(env, "send_message")
    assert len(rows) == 1 and rows[0]["approval_id"] in aids
    loop.deliver("tick2", "tick", {}, "2026-01-05T13:00:00+00:00")
    loop.drain()
    assert len(outbox_rows(env, "send_message")) == 1                  # exactly once


def test_same_event_twice_starts_one_workflow(env, loop):
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")   # replay of the same delivery
    loop.drain()
    assert env.c.execute("SELECT COUNT(*) FROM workflows WHERE workflow_id LIKE 'evt:e1:%'").fetchone()[0] == 1
    assert env.c.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0] == \
        len({r[0] for r in env.c.execute("SELECT action_id FROM approval_requests")})


def test_refused_or_expired_request_admits_nothing(env, loop):
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.drain()
    loop.owner("refused")
    loop.deliver("tick1", "tick", {}, T2)
    loop.drain()
    assert loop.wf("e1")["state"] == "completed" and outbox_rows(env, "send_message") == []
    loop.mail("e2", "kofi-adeyemi", "meridale", "Interested, tell me more.", now=T2)
    loop.drain()
    loop.deliver("tick2", "tick", {}, "2026-01-20T12:00:00+00:00")       # past every expiry (R10, max 7 days)
    loop.drain()
    assert loop.wf("e2")["state"] == "completed"
    assert [r for r in outbox_rows(env, "send_message") if r["person_id"] == "kofi-adeyemi"] == []


def test_restart_while_waiting_then_approval_finishes(env, loop):
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.drain()
    assert loop.wf("e1")["state"] == "waiting"
    loop2 = Loop(env)                                                    # a new process on the same data
    loop2.app.runner.recover()
    loop2.drain()
    assert loop2.wf("e1")["state"] == "waiting"
    loop2.owner()
    loop2.deliver("tick1", "tick", {}, T2)
    loop2.drain()
    assert len(outbox_rows(env, "send_message")) == 1


def test_crash_after_act_commit_does_not_duplicate_effects(env, loop, monkeypatch):
    """The act node's effects commit, then the process dies before the checkpoint: the re-run creates nothing new."""
    from opdesk import faults
    calls = {"n": 0}
    real = faults.point

    def crash(name):
        if name == "before:wait" and calls["n"] == 0:
            calls["n"] += 1
            raise RuntimeError("simulated crash between act and wait")
        return real(name)
    monkeypatch.setattr(faults, "point", crash)
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.drain()
    loop.app.runner.recover()
    loop.drain()
    n_apr = env.c.execute("SELECT COUNT(*) FROM approval_requests").fetchone()[0]
    n_pend = env.c.execute("SELECT COUNT(*) FROM pending_actions").fetchone()[0]
    assert n_apr == n_pend and n_apr >= 1
    loop.owner()
    loop.deliver("tick1", "tick", {}, T2)
    loop.drain()
    assert len(outbox_rows(env, "send_message")) == 1


def test_stop_while_waiting_admits_nothing(env, loop):
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.drain()
    loop.owner()
    env.op.call("stop", {"stop_id": "s1", "reason": "owner stop"})
    assert loop.deliver("tick1", "tick", {}, T2)["status"] == "ignored"      # a stopped run takes no events
    loop.app.runner.wake_settled()
    loop.drain()
    assert outbox_rows(env, "send_message") == []
    assert env.sent() == 0


def test_tampered_stored_envelope_is_not_admitted(env, loop):
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.")
    loop.drain()
    row = env.c.execute("SELECT action_id, proposal_json FROM pending_actions").fetchone()
    p = json.loads(row["proposal_json"])
    p["payload"]["body"] += " Also 50% off."
    from opdesk.db import tx
    with tx(env.c):
        env.c.execute("UPDATE pending_actions SET proposal_json=? WHERE action_id=?", (json.dumps(p), row["action_id"]))
    loop.owner()
    loop.deliver("tick1", "tick", {}, T2)
    loop.drain()
    assert outbox_rows(env, "send_message") == []


def ask_q01(env, loop, person="owner-assistant"):
    """The inquiry agent asks Q01 through the executor; returns the provider key of the question notice."""
    from opdesk.agents.types import Task
    ex, _ = loop.factory(env.op)
    ex.run("inquiry-agent", Task(kind="ask_owner", run_id=env.run, now_v=T1,
                                 data={"question_id": "Q01", "person_id": person}))
    row = env.c.execute("SELECT o.action_key FROM outbox o JOIN inquiries i ON i.action_id=o.action_id "
                        "WHERE i.question_id='Q01'").fetchone()
    assert row is not None
    return row[0]


def test_owner_answer_goes_to_the_inquiry_agent_and_is_stored(env, loop):
    """EL2: a reply to our question is STORED as the answer to THAT question, not merely a started workflow."""
    key = ask_q01(env, loop)
    assert env.outbox.dispatch_one(T1) == key
    r = loop.deliver("o1", "mail.received", {"from": "owner-assistant", "company": None, "subject": "Re",
                                             "body": "Calls only on Tuesday and Thursday afternoons.",
                                             "in_reply_to": key}, T1)
    assert r["status"] == "accepted"
    loop.drain()
    assert loop.wf("o1", "inquiry-agent")["state"] == "completed"
    row = env.c.execute("SELECT person_id, question_id, body FROM inquiry_answers WHERE event_id='o1'").fetchone()
    assert tuple(row) == ("owner-assistant", "Q01", "Calls only on Tuesday and Thursday afternoons.")
    from opdesk.agents import inquiry
    assert inquiry.status(env.c, env.run, "Q01") == "vague"


def test_owner_mail_without_a_question_is_not_guessed_to_be_an_answer(env, loop):
    loop.mail("o2", "owner-assistant", None, "Calls only on Tuesday and Thursday afternoons.")     # replies to nothing
    loop.deliver("o3", "mail.received", {"from": "owner-assistant", "company": None, "subject": "Re", "body": "13-17",
                                         "in_reply_to": "act:not-a-question-of-ours"}, T1)
    loop.drain()
    assert env.c.execute("SELECT COUNT(*) FROM workflows").fetchone()[0] == 0
    assert env.c.execute("SELECT COUNT(*) FROM inquiry_answers").fetchone()[0] == 0


def test_question_for_the_assistant_reaches_the_assistant(env):
    """EL3: the sandbox owner inbox delivers to the named owner person, the destination class stays 'owner'."""
    from opdesk.outbox import SandboxOwnerInbox
    box = SandboxOwnerInbox(env.op.dir)
    box.send("q1", {"to": "owner", "addressee": "owner-assistant", "subject": "Q", "body": "b"})
    box.send("q2", {"to": "owner", "subject": "N", "body": "n"})
    assert box.count("owner-assistant") == 1 and box.count("owner") == 1


def test_unmapped_event_shapes_are_recorded_not_guessed(env, loop):
    loop.deliver("x1", "mail.received", {"sender": {"email": "a@b"}, "text": "hi"}, T1)
    loop.deliver("x2", "owner.changed", {"anything": 1}, T1)
    loop.drain()
    acts = [r[0] for r in env.c.execute("SELECT action FROM trace_steps WHERE agent='dispatcher'")]
    assert acts.count("event_not_routed") == 2
    assert env.c.execute("SELECT COUNT(*) FROM workflows").fetchone()[0] == 0


def test_virtual_clock_never_moves_back_for_finish(env, loop):
    """OI-26: the finish node admits at the run's clock, which deliver only moves forward."""
    loop.mail("e1", "ines-vale", "tallowbrook", "Interested, tell me more.", now=T2)
    loop.drain()
    r = loop.deliver("old", "tick", {}, T1)                 # earlier than the clock: deferred, clock unchanged
    assert r["status"] == "deferred"
    assert env.c.execute("SELECT virtual_now FROM sessions WHERE run_id=?", (env.run,)).fetchone()[0] == T2
    assert loop.owner()
    later = "2026-01-05T14:00:00+00:00"
    loop.deliver("resume", "tick", {}, later)
    loop.drain()
    assert loop.wf("e1")["state"] == "completed"
    assert outbox_rows(env, "send_message")[0]["admitted_at_v"] == later


def test_executor_guard_prevents_approval_creation(env, loop):
    """Losing the lease after the first gate must still fence the pending action."""
    from opdesk.agents.types import Task
    ex, _ = loop.factory(env.op)
    calls = []

    def guard(c):
        calls.append(c.in_transaction)
        if len(calls) == 2:
            raise RuntimeError("lost approval lease")

    ex.run("research-agent", Task(kind="research_company", run_id=env.run, now_v=T1, prospect_id="tallowbrook"))
    task = Task(kind="first_contact", run_id=env.run, now_v=T1,
                prospect_id="tallowbrook", person_id="ines-vale")
    with pytest.raises(RuntimeError, match="lost approval lease"):
        ex.run("outreach-agent", task, workflow_id="guarded", guard=guard)
    assert calls == [True, True]
    assert env.c.execute("SELECT 1 FROM trace_steps WHERE action='final_refused' "
                         "AND reason LIKE '%no approval request%'").fetchone()
    for table in ("pending_actions", "approval_requests", "outbox"):
        assert not env.c.execute(f"SELECT 1 FROM {table}").fetchone()


def test_resumed_unqualified_booking_has_snapshot_but_never_counts(env, loop):
    from opdesk.agents import pipeline
    env.set_call_hours()
    loop.mail("slot", "ines-vale", "tallowbrook", "Can we have a call at 2026-01-06T14:00:00+03:00?")
    loop.drain()
    assert loop.owner()
    loop.deliver("wake", "tick", {}, T2)
    loop.drain()
    while env.outbox.dispatch_one(T2):
        pass
    rows = outbox_rows(env, "book_call")
    assert len(rows) == 1 and rows[0]["state"] == "sent"
    assert env.c.execute("SELECT qualified_at_admission FROM bookings WHERE action_id=?",
                         (rows[0]["action_id"],)).fetchone()[0] == 0
    assert pipeline.goal_report(env.c, env.run, env.reg().owner["goal"])["achieved"] == 0


def test_earlier_question_reply_survives_second_addressee(env, loop):
    first = ask_q01(env, loop, "owner-developer")
    second = ask_q01(env, loop, "owner-assistant")
    assert first != second
    while env.outbox.dispatch_one(T1):
        pass
    loop.deliver("earlier", "mail.received", {
        "from": "owner-developer", "company": None, "subject": "Re",
        "body": "Tuesdays and Thursdays, 13:00-17:00 UTC+3.", "in_reply_to": first,
    }, T2)
    loop.drain()
    assert env.c.execute("SELECT question_id FROM inquiry_answers WHERE event_id='earlier'").fetchone()[0] == "Q01"
