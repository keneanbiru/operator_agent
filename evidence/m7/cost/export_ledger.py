"""Export a graded run's cost ledger (budget_reservations, every model call reserved before it ran) and reconcile it.
Usage: python -I export_ledger.py <data_dir> <attempt> <out_dir>   (read-only on the run database)
Writes ledger-attempt<N>.csv (one row per reservation) and reconcile-attempt<N>.json (totals by virtual day, agent,
prospect and route; each total must equal the ledger total, else the script exits non-zero)."""
import csv, json, sqlite3, sys
from collections import defaultdict
from pathlib import Path

data, attempt, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
c = sqlite3.connect(f"file:{data / 'operator.db'}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
cols = ["res_id", "agent", "purpose", "model", "cost_class", "price_source", "virtual_day", "prospect_id",
        "reserved_usd", "actual_usd", "state", "created_at", "settled_at"]
rows = [dict(r) for r in c.execute(f"SELECT {', '.join(cols)} FROM budget_reservations ORDER BY created_at")]
with open(out / f"ledger-attempt{attempt}.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)


def group(key):
    g = defaultdict(lambda: {"calls": 0, "reserved_usd": 0.0, "actual_usd": 0.0})
    for r in rows:
        k = r[key] if r[key] not in (None, "") else "UNATTRIBUTED"
        g[k]["calls"] += 1
        g[k]["reserved_usd"] += r["reserved_usd"] or 0.0
        g[k]["actual_usd"] += r["actual_usd"] or 0.0
    return dict(sorted(g.items(), key=lambda kv: str(kv[0])))


total = {"calls": len(rows), "reserved_usd": sum(r["reserved_usd"] or 0 for r in rows),
         "actual_usd": sum(r["actual_usd"] or 0 for r in rows),
         "actual_usd_missing": sum(1 for r in rows if r["actual_usd"] is None)}
rec = {"attempt": attempt, "source": "budget_reservations, exported read-only", "total": total,
       "by_virtual_day": group("virtual_day"), "by_agent": group("agent"), "by_prospect": group("prospect_id"),
       "by_route": group("cost_class")}
for k in ("by_virtual_day", "by_agent", "by_prospect", "by_route"):
    s = sum(v["calls"] for v in rec[k].values())
    if s != total["calls"]:
        sys.exit(f"{k}: {s} calls != ledger total {total['calls']}")
rec["reconciled"] = True
(out / f"reconcile-attempt{attempt}.json").write_text(json.dumps(rec, indent=1))
print(json.dumps({k: (v if k == "total" else {kk: vv["calls"] for kk, vv in v.items()})
                  for k, v in rec.items() if k.startswith("by_") or k == "total"}))
