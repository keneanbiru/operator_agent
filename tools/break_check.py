"""Deliberate-break check: each protection is removed in a SCRATCH copy of the repo, and the tests that guard it must
then fail. A break the tests do not catch means a test is missing. The real repo is never modified.

usage: python -I tools/break_check.py <milestone> <out.json>
Runs every test inside tools/netjail.sh (no network)."""
import json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable

# (name, file, exact text, replacement, pytest -k selector over tests/m1)
BREAKS_M1 = [
    ("replay disabled", "src/opdesk/service.py",
     '        row = self.conn.execute("SELECT payload_hash, response_json FROM request_claims WHERE tool=? AND key=?",\n'
     '                                (tool, key)).fetchone()\n        if row is None:',
     '        row = None\n        if row is None:', "idempot"),
    ("stop leaves claimed jobs", "src/opdesk/service.py",
     "\" ('queued','held','claimed')\", (now, run))", "\" ('queued','held')\", (now, run))", "stop"),
    ("checkpoint durability not sync", "src/opdesk/workflow.py",
     'self._config(tid, token), durability="sync")', 'self._config(tid, token), durability="async")', "sync"),
    ("one-open-session index dropped", "src/opdesk/db.py",
     "CREATE UNIQUE INDEX sessions_one_open ON sessions(state) WHERE state = 'open';", "", "h1_database"),
    ("workflow guard ignores token", "src/opdesk/workflow.py",
     'if row is None or row["lock_owner"] != token or row["lock_until"] is None or row["lock_until"] < time.time():\n            raise LockLost(wid)',
     'if row is None:\n            raise LockLost(wid)', "n2_n3 or guard"),
    ("checkpoint writes not fenced", "src/opdesk/workflow.py",
     "    def put(self, config, checkpoint, metadata, new_versions):\n        self._check(config)",
     "    def put(self, config, checkpoint, metadata, new_versions):", "m10_h6_h7"),
    ("expired job lease can finish", "src/opdesk/jobs.py",
     "\" WHERE job_id=? AND state='claimed' AND lease_owner=? AND lease_until >= ?\",\n"
     "                            (state, error, now, job_id, owner, now))",
     "\" WHERE job_id=? AND state='claimed' AND lease_owner=? AND ? >= 0\",\n"
     "                            (state, error, now, job_id, owner, now))", "m10_h6_h7"),
    ("health envelope runs any tool", "src/opdesk/transport/relay.py",
     'if item.get("kind") == "health" and tool in (None, "describe"):', 'if item.get("kind") == "health" and tool in CALLS:',
     "n10"),
    ("relay re-executes answered message", "src/opdesk/transport/relay.py",
     "            out = self._stored(mid)\n            if out is None:", "            out = None\n            if out is None:", "h12"),
    ("relay marks any reply as sent", "src/opdesk/transport/relay.py",
     'new = {"accepted": "sent", "expired": "failed"}.get(status, "pending")', 'new = "sent"', "m8"),
    ("relay acks transient failures", "src/opdesk/transport/relay.py",
     "                    return                          # no reply, no ack: offered again",
     "                    out = {\"error\": {\"code\": \"internal_error\", \"message\": \"x\"}}", "transient"),
    ("identity keys not injective", "src/opdesk/service.py",
     '        return "~sur:" + json.dumps(v, ensure_ascii=True)[1:-1]', '        return _SURROGATE.sub("?", v)', "h14"),
    ("optional stop steps can undo the stop", "src/opdesk/service.py",
     '        self.conn.execute(f"SAVEPOINT {name}")\n        try:',
     '        if True:\n            fn(); return\n        try:', "h11 or h5"),
    ("orphan token files kept", "src/opdesk/service.py",
     '        d = self.dir / "secrets"\n        if not d.exists():', '        d = self.dir / "secrets"\n        if True:', "n7"),
    ("no back-off for a locked job", "src/opdesk/jobs.py", '             " AND not_before <= ?"', '             " AND ? IS NOT NULL"',
     "n9"),
    ("saved input not read", "src/opdesk/workflow.py",
     '            inp = self.saved_input(s["workflow_id"])', "            inp = {}", "m1_03 or m9"),
    ("owner close leaves work", "src/opdesk/service.py",
     '                self._end_run(run_id, "closed", "owner", redact.text(reason)[:500])',
     "                self.conn.execute(\"UPDATE sessions SET state='closed' WHERE run_id=?\", (run_id,))", "n8"),
    ("tracebacks printed raw", "src/opdesk/redact.py",
     "    print(text(traceback.format_exc()), file=sys.stderr, flush=True)",
     "    print(traceback.format_exc(), file=sys.stderr, flush=True)", "h10"),
    ("signed stop waits on webhook record", "src/opdesk/server.py",
     '(msg.get("params") or {}).get("name") in ("start_session", "deliver"):',
     '(msg.get("params") or {}).get("name") in ("start_session", "deliver", "stop"):', "h13"),
    ("lone surrogate breaks hashing", "src/opdesk/db.py",
     'separators=(",", ":"), ensure_ascii=True)', 'separators=(",", ":"), ensure_ascii=False)', "n6 or h14"),
    ("deliver queues malformed events", "src/opdesk/service.py",
     '        if not isinstance(payload, dict):\n            return "ignored", "malformed event: payload is not an object;',
     '        if False:\n            return "ignored", "malformed event: payload is not an object;', "malformed or n81"),
    ("held rejection not stored with the hold", "src/opdesk/service.py",
     '        self._emit({"error": {"code": "session_held", "message": redact.text(held_message(other))[:500]}})\n', "",
     "held_rejection"),
    ("second server may share the data folder", "src/opdesk/server.py",
     "        self._dir_lock = paths.lock_data_dir()", "        self._dir_lock = None", "h16 or second_server"),
    ("relay message locks never released", "src/opdesk/transport/relay.py",
     "                    self._msg_locks.pop(mid, None)", "                    pass", "m12"),
    ("saved input copied into checkpoints", "src/opdesk/workflow.py",
     '                self._invoke(tid, {"workflow_id": wid, "run_id": row["run_id"], "prospect_id": row["prospect_id"]}, token)',
     '                self._invoke(tid, {"workflow_id": wid, "run_id": row["run_id"], "prospect_id": row["prospect_id"],'
     ' "saved_input": self.saved_input(wid)}, token)', "m9"),
]


# M2: each line of authority removed in turn; selector over tests/m2
BREAKS_M2 = [
    ("opt-out not checked", "src/opdesk/policy.py",
     'CHECKS = (check_controls, check_recipient, check_opt_out,', 'CHECKS = (check_controls, check_recipient,', "opt_out"),
    ("unapproved price allowed", "src/opdesk/policy.py",
     "        if units is None:", "        if False:", "prices or price"),
    ("per-something wording allowed", "src/opdesk/policy.py", "        elif ambiguous:", "        elif False:", "h03"),
    ("forbidden not first", "src/opdesk/policy.py",
     '    if "NEVER" in outcomes:\n        outcome = "NEVER"\n    elif "HOLD" in outcomes:',
     '    if "HOLD" in outcomes:\n        outcome = "HOLD"\n    elif "NEVER" in outcomes:', "forbidden_first"),
    ("call hours not compared", "src/opdesk/policy.py",
     "    if not inside:\n        return [(\"WAIT\", \"R09\", f\"{why}; the booking waits for the owner\")]",
     "    if False:\n        pass", "booking"),
    ("send cap not counted", "src/opdesk/policy.py", "    if used >= cap:", "    if False:", "send_cap"),
    ("recipient not checked", "src/opdesk/policy.py", "    _, problem = recipient(p)\n", "    problem = None\n", "h01"),
    ("no or unknown session allowed", "src/opdesk/policy.py",
     '    if p.run_id is None:\n        out.append(("HOLD", "R12", "no session: an external action needs an open run"))\n    else:',
     '    if True:\n        pass\n    elif False:', "h02"),
    ("content does not set the tier", "src/opdesk/policy.py", "    for k in implied_kinds(p):", "    for k in []:", "h05"),
    ("prospect instruction allowed", "src/opdesk/policy.py",
     'INSTRUCTION_SAFE = ("handoff_to_owner",) + INTERNAL_KINDS',
     'INSTRUCTION_SAFE = ("send_message", "handoff_to_owner", "owner_notice") + INTERNAL_KINDS', "h06 or injected"),
    ("envelope misses run", "src/opdesk/policy.py",
     'AUTHORITY_FIELDS = ("action_id", "agent", "kind", "payload", "run_id",', 'AUTHORITY_FIELDS = ("action_id", "agent", "kind", "payload",', "h10"),
    ("checker not required", "src/opdesk/outbox.py",
     "        if p.kind in policy.MESSAGE_KINDS:\n            # the NEWEST", "        if False:\n            # the NEWEST",
     "check"),
    ("check not bound to policy version", "src/opdesk/outbox.py",
     '" policy_version=? ORDER BY generation DESC LIMIT 1",', '" ? IS NOT NULL ORDER BY generation DESC LIMIT 1",',
     "policy_change or rule_changed"),
    ("no full gate at dispatch", "src/opdesk/outbox.py",
     "            verified, why = self._verify(c, row, now_v)",
     "            verified, why = (json.loads(row['payload_json']), None), None",
     "after_admission or restart or pause or h14"),
    ("late success dropped", "src/opdesk/outbox.py",
     "\" claim_owner=NULL, claim_until=NULL, updated_at=? WHERE action_key=? AND state!='sent'\",",
     "\" claim_owner=NULL, claim_until=NULL, updated_at=? WHERE action_key=? AND claim_owner IS NOT NULL\",", "h13"),
    ("contact counted only when sent", "src/opdesk/outbox.py",
     "    if p.kind not in policy.PROSPECT_KINDS:\n        return\n    kind =",
     "    if True:\n        return\n    kind =", "contact_counts"),
    ("approval not bound to text", "src/opdesk/approvals.py",
     '    if r["action_id"] != action_id or r["action_hash"] != action_hash(action_id, payload_hash):',
     '    if r["action_id"] != action_id:', "revocation or h10"),
    ("approval question not compared", "src/opdesk/approvals.py",
     '    if r["question_id"] != request_id(action_id, payload_hash, decision.policy_version, decision.wait_rules):',
     "    if False:", "h11"),
    ("forged approval accepted", "src/opdesk/approvals.py",
     '    if r["decided_by"] != "owner" or not r["decision_nonce"] or c.execute(',
     '    if False and c.execute(', "invent"),
    ("owner proof replay accepted", "src/opdesk/owner.py",
     '        conn.execute("INSERT INTO owner_nonces(nonce, purpose, at) VALUES (?,?,?)", (nonce, purpose[:200], time.time()))',
     '        pass', "duplicate_and_conflicting or pause"),
    ("unknown outcome resent", "src/opdesk/outbox.py",
     "                    k = c.execute(\"UPDATE outbox SET state='held', claim_owner=NULL, claim_until=NULL, hold_reason=?,\"",
     "                    k = c.execute(\"UPDATE outbox SET state='queued', claim_owner=NULL, claim_until=NULL, hold_reason=?,\"",
     "unclear or crash_before"),
    ("stop leaves queued messages", "src/opdesk/service.py",
     "        outbox.cancel_for_run(self.conn, run)\n", "", "stop_cancels_queued"),
    ("pause ignored at dispatch", "src/opdesk/outbox.py",
     "            if self._paused(c):\n                return None", "            if False:\n                return None",
     "pause_keeps"),
    ("budget limit not enforced", "src/opdesk/budget.py",
     "            if used + reserved_usd > lim[\"limit_usd\"] + 1e-12:", "            if False:", "concurrent_reservations"),
    ("NaN reservation accepted", "src/opdesk/budget.py",
     "not math.isfinite(x) or x < 0", "x != x + 0", "b01"),
    ("unverified claims accepted", "src/opdesk/registry.py",
     '        return [c for c in prod["claims"] if c.get("verified")]', '        return list(prod["claims"])', "m01"),
    ("checker started not recorded", "src/opdesk/checker.py",
     "latency_s, cost_usd, cost_status, at, generation, done) VALUES (?,?,?,?,'uncertain'",
     "latency_s, cost_usd, cost_status, at, generation, done) VALUES (?,?,?,?,'pass'", "m09"),
    # ---- second Codex review (evidence/m2/codex-review-2.txt) ----
    ("admission may run with an exclusion", "src/opdesk/outbox.py",
     "        if policy._EXCLUDE_REF.get() is not None:", "        if False:", "r2_n1"),
    ("a reason alone starts a new cycle", "src/opdesk/outbox.py",
     '"new_cycle" if d.new_cycle else p.kind', '"new_cycle" if p.new_cycle_reason else p.kind', "r2_n2"),
    ("unresolved earlier message ignored", "src/opdesk/policy.py",
     "check_pilot, check_declined, check_unresolved, check_contact_cadence", "check_pilot, check_declined, check_contact_cadence",
     "r2_h08 or r2_n7"),
    ("cap counted by admission day", "src/opdesk/policy.py",
     " AND action_key IS NOT ? AND (state='queued' OR (", " AND action_key IS NOT ? AND (0 OR (", "r2_h09"),
    ("approval survives a rule change", "src/opdesk/approvals.py",
     '    if r["policy_version"] != decision.policy_version:', "    if False:", "policy_change"),
    ("approval obligations reduced to rule ids", "src/opdesk/policy.py",
     "wait_rules=sorted({(f[3] if len(f) > 3 else f[1]) for f", "wait_rules=sorted({f[1] for f", "r2_h11"),
    ("old check generation can win", "src/opdesk/outbox.py",
     " policy_version=? ORDER BY generation DESC LIMIT 1", " policy_version=? ORDER BY at DESC, rowid DESC LIMIT 1",
     "r2_n3"),
    ("duplicate keys accepted", "src/opdesk/checker.py", "object_pairs_hook=_no_dupes", "object_pairs_hook=dict", "r2_m09"),
    ("unit not compared", "src/opdesk/policy.py", "        elif unit is not None and unit not in units:",
     "        elif False:", "r2_h03"),
    ("approved discount covers any concession", "src/opdesk/policy.py",
     "        other = sorted({w.lower() for w in words} - _DISCOUNT_PLAIN)", "        other = []", "r2_h04"),
    ("money in words not a quote", "src/opdesk/policy.py",
     "    if money_mentions(p.text) or money_in_words(p.text):", "    if money_mentions(p.text):", "r2_h05"),
    ("free-text instruction handoff", "src/opdesk/policy.py",
     '    if p.kind == "handoff_to_owner" and (p.payload or {}) != instruction_handoff',
     '    if False and (p.payload or {}) != instruction_handoff', "injected"),
    ("reminder shows raw kind", "src/opdesk/approvals.py",
     '    return kind if kind in MESSAGE_KINDS + INTERNAL_KINDS + ("book_call", "pilot_order") else "action"',
     "    return kind", "r2_n6"),
    ("notice decided while parent uncertain", "src/opdesk/outbox.py",
     " q.state IN ('sent','cancelled','failed')))\"\n",
     " (q.state IN ('sent','cancelled','failed') OR (q.state='held' AND q.hold_reason LIKE 'uncertain:%'))))\"\n",
     "r2_h13"),
    ("stored routing trusted", "src/opdesk/outbox.py", "            if row[col] != want:", "            if False:", "r2_h14"),
    ("truthy booking flags", "src/opdesk/policy.py",
     '    if b.get("qualified") is not True or b.get("slot_verified") is not True:',
     '    if not (b.get("qualified") and b.get("slot_verified")):', "r2_m02"),
    ("contacts ordered by text", "src/opdesk/policy.py", 'key=lambda r: (vtime(r["at_v"]), r["id"])',
     'key=lambda r: (r["at_v"], r["id"])', "r2_ri04"),
    ("all verified claims shown", "src/opdesk/checker.py", ' if c["id"] in declared) or "- none"', ') or "- none"',
     "r2_m01 or sees_text"),
    # ---- third Codex review (evidence/m2/codex-review-3.txt, root causes in root-causes-review-3.md) ----
    ("request id from action id only", "src/opdesk/approvals.py",
     "    qid = request_id(proposal.action_id, proposal.payload_hash, decision.policy_version, decision.wait_rules)",
     '    qid = f"apr:{proposal.action_id}"', "r3_h11 or r3_p2"),
    ("approval from a non-WAIT action", "src/opdesk/approvals.py", '    if decision.outcome != "WAIT":', "    if False:",
     "r3_n6"),
    ("reservation edited into the contact", "src/opdesk/outbox.py",
     '            if res is not None:\n                c.execute("DELETE',
     '            c.execute("UPDATE contact_events SET at_v=? WHERE ref=? AND direction=\'out\'", (at_v, row["action_key"]))\n'
     '            if False:\n                c.execute("DELETE', "r3_p1"),
    ("repeat admission of a dead row succeeds", "src/opdesk/outbox.py",
     '                elif old["state"] not in LIVE_STATES:', "                elif False:", "r3_p3"),
    ("provider-reached action reactivated", "src/opdesk/outbox.py",
     '    if c.execute("SELECT 1 FROM outbox_attempts WHERE action_key=? AND (ended_at IS NULL OR outcome IS NOT \'not_sent\')",',
     '    if False and c.execute("SELECT 1 FROM outbox_attempts WHERE action_key=? AND (ended_at IS NULL OR outcome IS NOT \'not_sent\')",',
     "r3_p3"),
    ("person text in trusted prose", "src/opdesk/policy.py", "(person ref {ref})", "(person {person_id})", "r3_h06"),
    ("boolean offset accepted", "src/opdesk/policy.py",
     "        if isinstance(off, bool) or not isinstance(off, (int, float)) or",
     "        if not isinstance(off, (int, float)) or", "r3_m02"),
    ("claim wording undeclared", "src/opdesk/policy.py",
     '            if c["id"] not in p.claims and body & _ngrams(c.get("text")):', "            if False:", "r3_m01"),
    ("broken evidence still sends", "src/opdesk/policy.py",
     '        if broken:\n            out.append(("HOLD", "R04"', '        if False:\n            out.append(("HOLD", "R04"',
     "r3_m01 or m01_claims"),
    # ---- fourth Codex review (evidence/m2/codex-review-4.txt, root causes written first: root-causes-review-4.md) ----
    ("approval checked by subset again", "src/opdesk/approvals.py",
     '    if r["question_id"] != request_id(action_id, payload_hash, decision.policy_version, decision.wait_rules):',
     '    if set(decision.wait_rules) - set(json.loads(r["rule_ids_json"])):', "r4_ra_h11"),
    ("expired question never re-asked", "src/opdesk/approvals.py",
     '    issuance = (last["issuance"] + 1) if last is not None else 1',
     '    if last is not None:\n        return last["approval_id"]\n    issuance = 1', "r4_ra_p3b"),
    ("refused question re-asked", "src/opdesk/approvals.py",
     '        if last["state"] == "refused" or last["revoked_at"] is not None:', "        if False:", "refused_question"),
    ("approval request ignores own reservation nowhere", "src/opdesk/outbox.py",
     '            tok = policy._EXCLUDE_REF.set(f"act:{p.action_id}")\n            try:\n                return approvals.create(',
     '            tok = policy._EXCLUDE_REF.set(None)\n            try:\n                return approvals.create(', "r4_rb_p3a"),
    ("admit attaches nothing silently", "src/opdesk/outbox.py",
     '                elif approval_id is not None and old["approval_id"] != approval_id:',
     '                elif approval_id is not None and old["approval_id"] not in (None, approval_id):', "r4_rb_admit"),
    ("occurrence copies the old marker", "src/opdesk/outbox.py",
     '"new_cycle" if d is not None and d.new_cycle else row["kind"]', 'res["kind"] if False else row["kind"]',
     "r4_rc_q1 or r2_n2"),
    ("reservation marker not refreshed", "src/opdesk/outbox.py",
     '    if c.execute("UPDATE contact_events SET kind=? WHERE ref=? AND direction=\'out\'", (kind, key)).rowcount == 0:',
     '    if c.execute("SELECT 1 FROM contact_events WHERE ref=? AND direction=\'out\'", (key,)).fetchone() is None:',
     "r4_rc_q1"),
    ("notice cancelled under a held action", "src/opdesk/outbox.py",
     " q.state IN ('sent','cancelled','failed')))\"\n", " q.state IN ('sent','cancelled','failed','held')))\"\n",
     "r4_rd_q2"),
    ("call hours container not checked", "src/opdesk/policy.py",
     '        if not isinstance(wd, list) or not wd or len(set(wd)) != len(wd) or \\',
     '        if not wd or \\', "r4_re_m02"),
    ("older answer still authorizes", "src/opdesk/approvals.py", "    if later is not None:\n        return False,",
     "    if False:\n        return False,", "r5_rf"),
]
BREAKS = {"m1": BREAKS_M1, "m2": BREAKS_M2}


def main():
    out = Path(sys.argv[2])
    hn = os.readlink("/proc/self/ns/net")
    results = []
    with tempfile.TemporaryDirectory(prefix="breakcheck-") as tmp:
        for name, rel, old, new, sel in BREAKS[sys.argv[1]]:
            work = Path(tmp) / "repo"
            if work.exists():
                shutil.rmtree(work)
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "evidence", "__pycache__", "data"))
            f = work / rel
            text = f.read_text()
            if text.count(old) != 1:
                results.append({"break": name, "file": rel, "applied": False, "caught": None,
                                "why": f"pattern found {text.count(old)} times"})
                print(f"NOT APPLIED  {name}", flush=True)
                continue
            f.write_text(text.replace(old, new))
            t = time.time()
            r = subprocess.run(["tools/netjail.sh", PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", f"tests/{sys.argv[1]}",
                                "-k", sel], cwd=work, env={**os.environ, "OPDESK_HOST_NETNS": hn},
                               capture_output=True, text=True, timeout=900)
            last = (r.stdout.strip().splitlines() or [""])[-1]
            caught = r.returncode == 1 and "failed" in last
            results.append({"break": name, "file": rel, "selector": sel, "applied": True, "caught": caught,
                            "pytest": last[:200], "seconds": round(time.time() - t, 1)})
            print(f"{'CAUGHT ' if caught else 'MISSED '} {name}: {last[:120]}", flush=True)
    summary = {"milestone": sys.argv[1], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "applied": sum(r["applied"] for r in results), "caught": sum(bool(r["caught"]) for r in results),
               "results": results}
    out.write_text(json.dumps(summary, indent=2))
    print(f"applied {summary['applied']} of {len(results)}; caught {summary['caught']}")
    return 0 if summary["caught"] == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
