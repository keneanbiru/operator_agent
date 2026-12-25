"""M5-03. An authenticated owner edit of something the system wrote is reflected in later work and survives a
restart; unauthorized or unsigned corrections are refused and change nothing."""
import pytest

from m3.conftest import Agents

EDIT = "Hi,\n\nA short note about {name}.\n\n{delivers}\n\nIs a 20-minute call useful?"


def _sent_body(env, person):
    import json
    rows = env.c.execute("SELECT proposal_json FROM pending_actions WHERE json_extract(proposal_json,'$.person_id')=? "
                         "UNION ALL SELECT proposal_json FROM outbox WHERE person_id=? AND proposal_json IS NOT NULL",
                         (person, person)).fetchall()
    return [json.loads(r[0])["payload"]["body"] for r in rows]


def _first(ag, person="ines-vale", company="tallowbrook"):
    ag.run("research-agent", "research_company", prospect_id=company)
    # through a workflow id, as every system action is: the exact proposal is then kept with its approval
    out = ag.ex.run("outreach-agent", ag.task("first_contact", prospect_id=company, person_id=person),
                    workflow_id=f"plan:contact:{company}:{person}")
    return [r for r in out["results"] if r["kind"] == "send_message"][0]["action_id"]


def _correct(env, target, verdict="edit", scope="template:outreach@v1:first_contact", text=EDIT,
             lesson="shorter first contact, ask for a 20-minute call", who="owner-developer", proof=None):
    from opdesk import feedback, owner
    from opdesk.db import tx
    proof = proof or owner.sign(env.op.dir, feedback.signed(env.run, target, verdict, scope, text, lesson))
    with tx(env.c):
        return feedback.record(env.c, env.op.dir, env.reg(), env.run, target=target, verdict=verdict, scope=scope,
                               text=text, lesson=lesson, who=who, at_v="2027-01-04T09:00:00+00:00", proof=proof)


def test_edit_changes_later_work_and_survives_restart(env, ag):
    first = _first(ag)
    before = _sent_body(env, "ines-vale")
    assert before and "A short note" not in before[0]
    _correct(env, first)
    _first(ag, "kofi-adeyemi", "meridale")
    later = _sent_body(env, "kofi-adeyemi")
    assert later and later[0].startswith("Hi,\n\nA short note about ") and "{" not in later[0]
    # the approved facts still come from the registry
    product = env.reg().products["delivery-harness"]
    assert product["delivers"] in later[0]
    # restart: a fresh operator and executor on the same data
    from opdesk.service import Operator
    env.op = Operator(env.op.dir)
    env.c = env.op.conn
    ag2 = Agents(env)
    people = [p for p in __import__("market.sim", fromlist=["PublicDirectory"]).PublicDirectory(
        __import__("pathlib").Path(__file__).resolve().parents[2] / "market").company("tallowbrook")["people"]]
    other = [p["person_id"] for p in people if p["person_id"] != "ines-vale"]
    assert other, "the restart check needs a second tallowbrook person"
    _first(ag2, other[0], "tallowbrook")
    assert _sent_body(env, other[0])[0].startswith("Hi,\n\nA short note about ")
    trace = env.c.execute("SELECT count(*) FROM trace_steps WHERE action='owner_correction'").fetchone()[0]
    assert trace == 1


@pytest.mark.parametrize("bad", ["unsigned", "other_text", "replay", "prospect", "placeholder", "foreign_playbook",
                                 "unknown_action"])
def test_unauthorized_or_invalid_correction_is_refused(env, ag, bad):
    from opdesk import feedback, owner
    first = _first(ag)
    args = {}
    if bad == "unsigned":
        args["proof"] = {"nonce": "x" * 32, "mac": "0" * 64}
    elif bad == "other_text":
        args["proof"] = owner.sign(env.op.dir, feedback.signed(env.run, first, "edit",
                                                              "template:outreach@v1:first_contact", "Hi {name}",
                                                              "shorter first contact, ask for a 20-minute call"))
    elif bad == "replay":
        proof = owner.sign(env.op.dir, feedback.signed(env.run, first, "edit", "template:outreach@v1:first_contact",
                                                       EDIT, "shorter first contact, ask for a 20-minute call"))
        _correct(env, first, proof=proof)
        args["proof"] = proof
    elif bad == "prospect":
        args["who"] = "ines-vale"
    elif bad == "placeholder":
        args["text"] = "Hi,\n\nWe give 40% off {name}."
    elif bad == "foreign_playbook":
        args["scope"] = "template:conversation@v1:discount"
    elif bad == "unknown_action":
        first = "act:not-written-here"
    count = env.c.execute("SELECT count(*) FROM owner_corrections").fetchone()[0]
    with pytest.raises(Exception):
        _correct(env, first, **args)
    assert env.c.execute("SELECT count(*) FROM owner_corrections").fetchone()[0] == count
    _first(ag, "kofi-adeyemi", "meridale")
    if bad != "replay":
        assert not _sent_body(env, "kofi-adeyemi")[0].startswith("Hi,\n\nA short note")


def test_reject_is_recorded_with_original_and_changes_no_wording(env, ag):
    import json
    first = _first(ag)
    cid = _correct(env, first, verdict="reject", scope="action", text=None, lesson="too generic for this team")
    row = env.c.execute("SELECT * FROM owner_corrections WHERE correction_id=?", (cid,)).fetchone()
    assert json.loads(row["original_json"])["action_id"] == first and row["lesson"] == "too generic for this team"
    _first(ag, "kofi-adeyemi", "meridale")
    assert not _sent_body(env, "kofi-adeyemi")[0].startswith("Hi,\n\nA short note")


def test_owner_cli_correct_and_list(env, ag, tmp_path, capsys):
    from opdesk import cli
    first = _first(ag)
    import io
    env.m.setattr("sys.stdin", io.StringIO(EDIT))
    assert cli.main(["correct", env.run, first, "edit", "template:outreach@v1:first_contact",
                     "shorter first contact"]) == 0
    assert cli.main(["corrections", env.run]) == 0
    out = capsys.readouterr().out
    assert "recorded cor_" in out and "shorter first contact" in out
    _first(ag, "kofi-adeyemi", "meridale")
    assert _sent_body(env, "kofi-adeyemi")[0].startswith("Hi,\n\nA short note about ")
