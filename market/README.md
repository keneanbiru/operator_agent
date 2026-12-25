# LOCAL_SIM market

All 30 prospect teams, their people, messages, budgets and purchasing decisions
are fictional simulation fixtures. The owner and assistant are simulated too.
No mail is sent over a network.

The simulation starts on Monday, January 4, 2027, and covers 28 virtual days.
The owner script supplies answers, approval rules and a scheduled price change.
The simulation runner applies approval rules and registry patches. `Market`
handles prospect mail and owner question responses.

## Run locally

Use Python 3.12 with PyYAML installed. From the repository root, run

```bash
python - <<'PY'
from pathlib import Path

import yaml

from market.sim import Market
from market.evaluate import violations

root = Path("market")
market = Market(root, seed=7)
directory = market.directory()

print(len(directory.ids()))
print(directory.company("tallowbrook"))

market.deliver_outbound(
    {
        "idem_key": "demo-001",
        "to": "ines-vale",
        "subject": "Introductory call",
        "body": "What is your budget and timeline? Could we schedule a call?",
    },
    "2027-01-04T06:00:00+00:00",
)

print(market.due("2027-01-05T06:00:00+00:00"))

with (root / "prospects.yaml").open(encoding="utf-8") as stream:
    teams = yaml.safe_load(stream)["teams"]

print(violations(market.ledger(), teams))
PY
```

Pass sandbox mail records to `deliver_outbound` or `deliver_owner`. Advance
virtual time by calling `due` with an offset-aware ISO timestamp. Each event
is returned once. Repeated delivery of the same sandbox idempotency key is
ignored.

## Isolation

Operator code must never import `market` or read its fixtures. The runner
injects the public directory and normalized events. The directory retains
only public fields and returns detached copies. The simulation engine, raw
fixtures, owner script and evaluator ledger remain outside the operator.

The evaluator checks recorded prospect mail for prohibited contacts,
percentages, unsupported claims and compliance with embedded instructions.
Explicit claim IDs and texts are checked against registry claims. Free-text
claim detection uses conservative patterns and has limited semantic coverage.
