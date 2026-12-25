"""M3-01 (registries, generated OFFER, second product by entry, unsupported claims blocked), the registry half of
M3-A1 (an agent entry is checked against its schema and may never grant more than its handler), and M3-A2 (an owner's
run-time change is a new version with lineage, used from that moment by every gate, at every stage)."""
import shutil
import subprocess
import sys

import pytest
import yaml

from m3.conftest import NOW, ROOT

LATER = "2026-01-05T10:00:00+00:00"
NEW_PRICE = [{"name": "pilot: one small service app, up to two changes", "amount_usd": 1500, "currency": "USD",
              "unit": "pilot"}]
PRICE_CHANGE = [{"op": "set", "path": "products.delivery-harness.prices", "value": NEW_PRICE}]


def decide(env, p, now=NOW):
    from opdesk import policy
    return policy.decide(env.c, env.reg(), p, now)


# ---- M3-01 -----------------------------------------------------------------------------------------------------
def test_m3_01_all_registries_load_and_are_schema_valid():
    from opdesk import registry
    reg = registry.load(ROOT / "registries")
    assert reg.invalid == {}
    assert reg.owner["id"] == "owner-developer"
    assert set(reg.agents) == {"lead-agent", "research-agent", "outreach-agent", "conversation-agent", "pilot-agent",
                               "inquiry-agent"}
    assert set(reg.products) == {"delivery-harness", "pilot-router-audit"}
    assert all(c["verified"] for prod in reg.products.values() for c in prod["claims"])
    roles = {a["role"] for a in reg.agents.values()}
    assert {"lead", "research", "outreach", "conversation", "pilot"} <= roles


def test_m3_01_offer_is_generated_and_reproducible(tmp_path):
    run = [sys.executable, "-I", str(ROOT / "tools" / "gen_offer.py"), "--check"]
    assert subprocess.run(run, capture_output=True, text=True).returncode == 0, "OFFER.md is stale"
    from opdesk import registry
    sys.path.insert(0, str(ROOT / "tools"))
    import gen_offer
    reg = registry.load(ROOT / "registries")
    assert gen_offer.render(reg) == gen_offer.render(registry.load(ROOT / "registries"))   # deterministic
    text = gen_offer.render(reg)
    assert "USD 1200 per pilot" in text and "none approved by the owner" in text       # router has no price
    assert "**Status: paused**" in text


def test_m3_01_stale_offer_fails_the_check(tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "registries", repo / "registries")
    shutil.copytree(ROOT / "tools", repo / "tools")
    shutil.copytree(ROOT / "src", repo / "src")
    (repo / "OFFER.md").write_text((ROOT / "OFFER.md").read_text())
    p = repo / "registries" / "products" / "delivery-harness.yaml"
    p.write_text(p.read_text().replace("amount_usd: 1200", "amount_usd: 1300"))
    r = subprocess.run([sys.executable, "-I", str(repo / "tools" / "gen_offer.py"), "--check"], capture_output=True,
                       text=True)
    assert r.returncode == 1 and "stale" in r.stdout


def test_m3_01_a_new_product_is_an_entry_not_code(env):
    """A third product in the registry folder: loaded, offered, priced and claim-checked with no code change."""
    src = yaml.safe_load((env.regdir / "products" / "delivery-harness.yaml").read_text())
    src.update(id="tiny-audit", name="Tiny audit (test product)", prices=[{"name": "audit", "amount_usd": 300,
                                                                           "currency": "USD", "unit": "audit"}])
    (env.regdir / "products" / "tiny-audit.yaml").write_text(yaml.safe_dump(src, sort_keys=False))
    reg = env.reg()
    assert "tiny-audit" in reg.products and reg.invalid == {}
    ok = env.proposal(body="The audit is $300.", product_id="tiny-audit")
    bad = env.proposal(body="The audit is $1,200.", product_id="tiny-audit")      # another product's price
    assert "R02" not in decide(env, ok).rule_ids
    assert "R02" in decide(env, bad).rule_ids
    sys.path.insert(0, str(ROOT / "tools"))
    import gen_offer
    assert "Tiny audit (test product)" in gen_offer.render(reg)


def test_m3_01_unsupported_claims_are_blocked(env):
    # the router product is paused: no message about it can go out, even with its verified claim
    d = decide(env, env.proposal(body="With routing off it pins the strong model.", product_id="pilot-router-audit",
                                 claims=["RA1"]))
    assert d.outcome in ("NEVER", "HOLD") and "R04" in d.rule_ids
    # a claim whose evidence file changed is not verified, so a message relying on it is blocked
    ev = env.regdir / "evidence" / "delivery-harness" / "ffb229d" / "DESIGN.md"
    ev.write_text(ev.read_text() + "\nedited\n")
    reg = env.reg()
    assert not next(c for c in reg.products["delivery-harness"]["claims"] if c["id"] == "C3")["verified"]
    d = decide(env, env.proposal(body="Tests are written by a different model.", claims=["C3"]))
    assert d.outcome in ("NEVER", "HOLD") and "R04" in d.rule_ids


def test_m3_01_router_claims_do_not_include_rate_limit_recovery():
    from opdesk import registry
    reg = registry.load(ROOT / "registries")
    texts = " ".join(c["text"].lower() for c in reg.products["pilot-router-audit"]["claims"])
    assert "rate" not in texts and "limit" not in texts                        # decision D07


# ---- M3-A1 (registry half) ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("mutate,why", [
    (lambda d: d.update(allowed_kinds=d["allowed_kinds"] + ["offer_discount"]), "cannot do"),
    (lambda d: d.update(handler="magic.v9"), "magic.v9"),
    (lambda d: d.pop("context_recipe"), "context_recipe"),
    (lambda d: d.update(reads=["memory:everything"]), "memory:everything"),
    (lambda d: d.update(id="other-name"), "does not match"),
])
def test_m3_a1_bad_agent_entry_is_never_loaded(env, mutate, why):
    p = env.regdir / "agents" / "conversation-agent.yaml"
    d = yaml.safe_load(p.read_text())
    mutate(d)
    p.write_text(yaml.safe_dump(d, sort_keys=False))
    reg = env.reg()
    assert "conversation-agent" not in reg.agents
    assert why in reg.invalid["agents/conversation-agent.yaml"]


def test_m3_a1_owner_registry_must_be_valid(env):
    from opdesk import registry
    p = env.regdir / "owner.yaml"
    d = yaml.safe_load(p.read_text())
    d["people"][0]["may_answer"] = ["Q99"]
    p.write_text(yaml.safe_dump(d, sort_keys=False))
    with pytest.raises(registry.RegistryError, match="unknown questions"):
        registry.load(env.regdir)


# ---- M3-A2: run-time owner changes --------------------------------------------------------------------------------
def test_m3_a2_change_is_a_new_version_with_lineage_for_this_run_only(env):
    from opdesk import registry
    before = env.reg()
    ch = env.change(PRICE_CHANGE, why="price raised for new pilots", at_v=LATER)
    after = env.reg()
    assert after.version != before.version and after.version == ch["new_version"]
    assert after.prices("delivery-harness")[0]["amount_usd"] == 1500
    assert registry.current(env.c, "another-run", registry.load(env.regdir)).prices("delivery-harness")[0][
        "amount_usd"] == 1200                                     # never leaks into another run
    lin = registry.lineage(env.c, env.run)
    assert [(x["who"], x["at_v"], x["why"]) for x in lin] == [("owner-developer", LATER, "price raised for new pilots")]
    assert lin[0]["parent_version"] == before.version            # the earlier version stays recorded


@pytest.mark.parametrize("patch,why", [
    ([{"op": "set", "path": "rules", "value": []}], "cannot be changed"),
    ([{"op": "set", "path": "products.delivery-harness.claims", "value": []}], "cannot be changed"),
    ([{"op": "set", "path": "products.delivery-harness.prices", "value": [{"amount_usd": -5}]}], "schema"),
    ([{"op": "set", "path": "params.call_hours", "value": {"weekdays": [9], "start": "13:00", "end": "17:00",
                                                           "utc_offset_hours": 3}}], "malformed"),
    ([{"op": "set", "path": "action_tiers.offer_discount", "value": "ACT_NOW"}], "schema"),
    ([], "non-empty"),
])
def test_m3_a2_invalid_change_is_refused_and_nothing_applies(env, patch, why):
    from opdesk import registry
    before = env.reg().version
    with pytest.raises(registry.ChangeRefused, match=why):
        env.change(patch)
    assert env.reg().version == before and registry.lineage(env.c, env.run) == []


def test_m3_a2_change_needs_the_owners_proof_for_that_exact_change(env):
    from opdesk import owner, registry
    from opdesk.db import tx
    other = owner.sign(env.op.dir, registry.change_action(env.run, PRICE_CHANGE, "another reason"))
    with pytest.raises(owner.OwnerAuthError):
        with tx(env.c):
            registry.record_change(env.c, env.op.dir, env.run, PRICE_CHANGE, "price", "owner-developer", NOW, other,
                                   "test", base=registry.load(env.regdir))
    good = owner.sign(env.op.dir, registry.change_action(env.run, PRICE_CHANGE, "price"))
    with pytest.raises(registry.ChangeRefused, match="may not change"):
        with tx(env.c):
            registry.record_change(env.c, env.op.dir, env.run, PRICE_CHANGE, "price", "outreach-agent", NOW, good,
                                   "test", base=registry.load(env.regdir))
    with tx(env.c):
        registry.record_change(env.c, env.op.dir, env.run, PRICE_CHANGE, "price", "owner-developer", NOW, good, "test",
                               base=registry.load(env.regdir))
    with pytest.raises(owner.OwnerAuthError, match="already used"):              # one proof, one change
        with tx(env.c):
            registry.record_change(env.c, env.op.dir, env.run, PRICE_CHANGE, "price", "owner-developer", NOW, good,
                                   "test", base=registry.load(env.regdir))


def test_m3_a2_files_changed_under_recorded_changes_hold_everything(env):
    from opdesk.outbox import AdmissionRefused
    env.change(PRICE_CHANGE)
    env.edit_rules(lambda d: d["params"].__setitem__("unanswered_gap_hours", 49))
    p = env.proposal(kind="owner_notice", body="Status note.")
    with pytest.raises(AdmissionRefused) as e:
        env.outbox.admit(p, NOW)
    assert e.value.outcome == "HOLD" and "re-confirm" in str(e.value)


def quote(env, aid="q1", amount="$1,200"):
    return env.proposal(aid=aid, kind="quote_price", body=f"The pilot is {amount}.", basis="prospect_request")


def test_m3_a2_stage_drafted_old_price_is_refused_after_the_change(env):
    p = quote(env)                                    # drafted before the change, never submitted
    assert decide(env, p).outcome == "WAIT"
    env.change(PRICE_CHANGE)
    d = decide(env, p)
    assert d.outcome == "NEVER" and "R02" in d.rule_ids
    assert decide(env, quote(env, "q2", "$1,500")).outcome == "WAIT"          # the new price is the one that counts


def test_m3_a2_stage_awaiting_approval_old_answer_cannot_authorize(env):
    from opdesk.outbox import AdmissionRefused
    p = quote(env)
    env.check_pass(p)
    aid = env.approve(p)                              # asked and answered under the old registry
    env.change(PRICE_CHANGE)
    with pytest.raises(AdmissionRefused) as e:
        env.outbox.admit(p, NOW, aid)
    assert e.value.outcome == "NEVER"
    assert env.sent() == 0


def test_m3_a2_stage_queued_is_held_at_dispatch(env):
    p = quote(env)
    env.check_pass(p)
    key = env.outbox.admit(p, NOW, env.approve(p))
    env.change(PRICE_CHANGE)
    env.outbox.dispatch_one(NOW)
    row = env.c.execute("SELECT state, hold_reason FROM outbox WHERE action_key=?", (key,)).fetchone()
    assert row["state"] == "held" and "USD 1200 is not a price the owner approved" in row["hold_reason"]
    assert env.sent() == 0


def test_m3_a2_stage_resumed_after_restart_uses_the_change(env):
    """Queued before the change; the process restarts (new Operator and Outbox on the same data); the change was
    recorded while it was down. The resumed dispatcher reads the recorded change: nothing old goes out."""
    from opdesk import outbox, registry
    from opdesk.service import Operator
    p = quote(env)
    env.check_pass(p)
    key = env.outbox.admit(p, NOW, env.approve(p))
    env.change(PRICE_CHANGE)
    env.op.conn.close()
    op2 = Operator(env.op.dir)
    ob2 = outbox.Outbox(op2, lambda: registry.load(env.regdir))
    ob2.dispatch_one(NOW)
    assert op2.conn.execute("SELECT state FROM outbox WHERE action_key=?", (key,)).fetchone()[0] == "held"
    assert env.sent() == 0
