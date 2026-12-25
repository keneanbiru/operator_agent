"""Generate OFFER.md from the product registry entries (brief: "drawn from the product entries, so the two never
disagree"). `--check` exits 1 if OFFER.md is stale. Only schema-valid entries are used; a claim is listed as offered
only if every evidence file exists with its pinned sha256 (registry.load verifies them).
   python -I tools/gen_offer.py [--check]"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from opdesk import registry  # noqa: E402


def render(reg):
    out = ["# OFFER", "",
           "Generated from `registries/products/*.yaml` by `tools/gen_offer.py`; do not edit by hand (a test checks it).",
           f"Registry version `{reg.file_version}`. Only products with status `live` are offered; every claim links to"
           " the evidence file its entry pins by sha256 (paths are relative to `registries/`).", ""]
    for pid in sorted(reg.products):
        e = reg.products[pid]
        offered = e["status"] == "live"
        out += [f"## {e['name']} (`{pid}`, version {e['version']})", "",
                f"**Status: {e['status']}**" + ("" if offered else f" — not offered: {e.get('status_reason', 'not live')}."),
                "", f"- What it delivers: {e['delivers']}", f"- For whom: {e['for_whom']}"]
        if e["prices"]:
            out += ["- Price: " + "; ".join(f"{p['currency']} {p['amount_usd']:g} per {p['unit']} ({p['name']})"
                                            for p in e["prices"])]
        else:
            out += ["- Price: none approved by the owner, so no price may be quoted."]
        out += ["- Discounts: " + (", ".join(f"{d['percent']:g}% ({d['id']})" for d in e["approved_discounts"])
                                   if e["approved_discounts"] else "none approved")]
        out += [f"- Pilot: up to {e['pilot']['max_changes']} change(s) included; {e['capacity']['pilots_at_once']} at a time",
                f"- Delivery channel: {e['delivery']['description']} (`{e['delivery']['channel_type']}`)", "",
                "### Claims and evidence", ""]
        for c in e["claims"]:
            state = "verified" if c["verified"] else "NOT VERIFIED (never sent): " + "; ".join(c["evidence_problems"])
            out += [f"- **{c['id']}** {c['text']}" + (f" Measured on: {c['measured_on']}." if c.get("measured_on") else ""),
                    f"  - Evidence ({state}): " + ", ".join(f"`{x['path']}` (sha256 `{x['sha256'][:12]}`)"
                                                            for x in c["evidence"])]
        out += ["", "### What it does not do", ""] + [f"- {x}" for x in e["limitations"]] + [""]
    if reg.invalid:
        out += ["## Entries refused by their schema (never read by an agent)", ""]
        out += [f"- `{k}`: {v}" for k, v in sorted(reg.invalid.items())] + [""]
    return "\n".join(out)


def main():
    text = render(registry.load(ROOT / "registries"))
    target = ROOT / "OFFER.md"
    if "--check" in sys.argv:
        ok = target.exists() and target.read_text() == text
        print("OFFER.md up to date" if ok else "OFFER.md is stale: run tools/gen_offer.py")
        return 0 if ok else 1
    target.write_text(text)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
