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


def main():
    out = Path(sys.argv[2])
    hn = os.readlink("/proc/self/ns/net")
    results = []
    with tempfile.TemporaryDirectory(prefix="breakcheck-") as tmp:
        for name, rel, old, new, sel in BREAKS_M1:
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
            r = subprocess.run(["tools/netjail.sh", PY, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "tests/m1",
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
