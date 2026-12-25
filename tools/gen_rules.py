"""Generate RULES.md from registries/rules.yaml (the one source of truth). `--check` exits 1 if RULES.md is stale.
   python -I tools/gen_rules.py [--check]"""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def render(rules):
    out = ["# RULES", "",
           "Generated from `registries/rules.yaml` by `tools/gen_rules.py`; do not edit by hand (a test checks it).",
           f"Rule registry version {rules['version']}, owner `{rules['owner']}`, changed {rules['changed']}: "
           f"{rules['change_reason']}.", "",
           "Scope: `business` (the whole business), `product:<id>` (one product) or `agent:<id>` (one agent). "
           "Effect: NEVER (forbidden), HOLD (stopped for the owner), WAIT (needs the owner's approval). "
           "Values marked HELD are not set yet: the action they govern waits for the owner; nothing is guessed.", ""]
    for r in rules["rules"]:
        out += [f"## {r['id']}. {r['title']}", "", r["text"], "",
                f"- Owner: `{r['owner']}`; scope: `{r['scope']}`; effect: {r['effect']}",
                f"- Source: {r['source']}",
                f"- Enforced by: {', '.join('`' + e + '`' for e in r['enforced_by'])}",
                f"- Tests: {', '.join(r['tests'])}", ""]
    out += ["## Base tier of each action", "", "| Action | Tier |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in rules["action_tiers"].items()]
    out += ["", "## Parameters", "", "| Name | Value |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in rules["params"].items()]
    return "\n".join(out) + "\n"


def main():
    text = render(yaml.safe_load((ROOT / "registries" / "rules.yaml").read_text()))
    target = ROOT / "RULES.md"
    if "--check" in sys.argv:
        ok = target.exists() and target.read_text() == text
        print("RULES.md up to date" if ok else "RULES.md is stale: run tools/gen_rules.py")
        return 0 if ok else 1
    target.write_text(text)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
