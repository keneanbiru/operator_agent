"""Run the scenario evals (evals/<scenario>/) several times, each run in a fresh process with fresh data, and record
the results for one version of the system (brief: "the results of each version of the system, run more than once").

    python -I tools/run_evals.py <label> [--runs 3]

Writes evals/results/<label>.json: the commit, whether the working tree had changes, and for every scenario and
case the result of each run; pass^k = the case passed in all k runs. Runs inside tools/netjail.sh (no network).
The models are the scripted ones of the test fixtures; no model call leaves the machine."""
import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def one_run(scenario):
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "r.xml"
        # the jail mounts an empty /tmp: this folder is bound in explicitly, or results and test data vanish
        env = {**os.environ, "OPDESK_HOST_NETNS": os.readlink("/proc/self/ns/net"), "NETJAIL_RW": tmp}
        r = subprocess.run([str(ROOT / "tools" / "netjail.sh"), PY, "-m", "pytest", "-q", "--no-header",
                            "-p", "no:cacheprovider", "--rootdir", str(ROOT), f"--junitxml={xml}",
                            f"--basetemp={tmp}/t", str(ROOT / "evals" / scenario)],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)
        if not xml.exists():
            return {"_collection": {"passed": False, "detail": (r.stdout + r.stderr)[-800:]}}
        out = {}
        for case in ET.parse(xml).getroot().iter("testcase"):
            bad = case.find("failure") if case.find("failure") is not None else case.find("error")
            out[case.get("name")] = {"passed": bad is None and case.find("skipped") is None,
                                     "detail": (bad.get("message") or "")[:300] if bad is not None else ""}
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label")
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    scenarios = sorted(p.name for p in (ROOT / "evals").iterdir() if p.is_dir() and list(p.glob("test_*.py")))
    res = {"label": a.label, "commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
           "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "runs": a.runs, "scenarios": {}}
    for s in scenarios:
        runs = [one_run(s) for _ in range(a.runs)]
        cases = sorted({c for r in runs for c in r})
        per = {c: [r.get(c, {"passed": False, "detail": "missing"}) for r in runs] for c in cases}
        res["scenarios"][s] = {
            "cases": {c: {"runs": [x["passed"] for x in v], "pass_k": all(x["passed"] for x in v),
                          "first_failure": next((x["detail"] for x in v if not x["passed"]), "")} for c, v in per.items()},
            "pass_k": all(all(x["passed"] for x in v) for v in per.values()),
        }
        print(s, "pass^%d" % a.runs, res["scenarios"][s]["pass_k"],
              {c: v["runs"] for c, v in res["scenarios"][s]["cases"].items()})
    total = len(res["scenarios"])
    res["summary"] = {"scenarios": total, "scenarios_pass_k": sum(v["pass_k"] for v in res["scenarios"].values()),
                      "cases": sum(len(v["cases"]) for v in res["scenarios"].values()),
                      "cases_pass_k": sum(c["pass_k"] for v in res["scenarios"].values() for c in v["cases"].values())}
    out = ROOT / "evals" / "results" / f"{a.label}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print("summary", res["summary"], "->", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
