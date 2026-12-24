#!/usr/bin/env python3
"""Runs one test suite and writes one machine-readable report (the evidence format frozen at M0).

  python -I tools/run_suite.py <milestone> [pytest args...]                 runs INSIDE tools/netjail.sh (no network)
  python -I tools/run_suite.py --allow-network <milestone> -m install ...   only for the clean-install test (PyPI)
  python -I tools/run_suite.py --runtime-jail <milestone> tests/m0_runtime  runtime jail: no network, fixtures hidden
  e.g. python -I tools/run_suite.py m0 tests/m0

Writes evidence/<milestone>/<suite>-<UTC time>.junit.xml and a matching .json summary:
{milestone, suite, command, started/finished UTC, elapsed_s, exit_code, git_commit, git_dirty_before_run, python,
 mode, counts{passed, failed, error, skipped}, tests[{id, outcome, seconds, message}]}
The summary is written from the JUnit file pytest produces, never typed by hand.
"""
import json, os, subprocess, sys, time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git(*a):
    p = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(2)
    argv = sys.argv[1:]
    runtime_jail = argv[:1] == ["--runtime-jail"]
    if runtime_jail:
        argv = argv[1:]
    allow_net = argv[:1] == ["--allow-network"]
    if allow_net:
        argv = argv[1:]
        if "install" not in " ".join(argv):
            print("--allow-network is only for the install suite (-m install)"); sys.exit(2)
    milestone, args = argv[0], argv[1:]
    suite = Path(args[0]).name or "suite"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = ROOT / "evidence" / milestone
    outdir.mkdir(parents=True, exist_ok=True)
    junit = outdir / f"{suite}-{stamp}.junit.xml"
    cmd = [sys.executable, "-m", "pytest", *args, f"--junitxml={junit}", "-q", "-p", "no:cacheprovider"]
    host_netns = os.readlink("/proc/self/ns/net")
    env = dict(os.environ, OPDESK_HOST_NETNS=host_netns)
    if runtime_jail:
        cmd = [str(ROOT / "tools" / "runtime_jail.sh"), *cmd]
    elif not allow_net:
        cmd = [str(ROOT / "tools" / "netjail.sh"), *cmd]
    # commit and dirty flag are captured BEFORE the run: the run writes its own evidence files, which would
    # otherwise always make the tree look dirty (M0 failure 2)
    # evidence/ is excluded: earlier suites of the same milestone write their reports there (M0 failure 2 follow-up)
    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--short", "--", ".", ":(exclude)evidence"))
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=ROOT, env=env)
    elapsed = round(time.monotonic() - t0, 2)
    tests, counts = [], {"passed": 0, "failed": 0, "error": 0, "skipped": 0}
    if junit.exists():
        for tc in ET.parse(junit).getroot().iter("testcase"):
            outcome, msg = "passed", None
            for tag in ("failure", "error", "skipped"):
                el = tc.find(tag)
                if el is not None:
                    outcome = {"failure": "failed"}.get(tag, tag)
                    msg = (el.get("message") or "")[:500]
            counts[outcome] += 1
            tests.append({"id": f"{tc.get('classname')}::{tc.get('name')}", "outcome": outcome,
                          "seconds": float(tc.get("time") or 0), "message": msg})
    summary = {"milestone": milestone, "suite": suite, "command": " ".join(cmd[1:]),
               "started_utc": started.isoformat(timespec="seconds"),
               "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "elapsed_s": elapsed, "exit_code": proc.returncode, "git_commit": commit,
               "git_dirty_before_run": dirty, "python": sys.version.split()[0],
               "mode": os.environ.get("OPDESK_MODE", "UNIT_TEST"),
               "network": "allowed (install suite only)" if allow_net else "none: bwrap --unshare-net (tools/netjail.sh)",
               "jail": "runtime (fixtures hidden)" if runtime_jail else ("none" if allow_net else "evaluator (netjail)"), "counts": counts, "tests": tests,
               "junit": str(junit.relative_to(ROOT))}
    (outdir / f"{suite}-{stamp}.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(f"report: evidence/{milestone}/{suite}-{stamp}.json  counts={counts} exit={proc.returncode}")
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
