# OFFER

Generated from `registries/products/*.yaml` by `tools/gen_offer.py`; do not edit by hand (a test checks it).
Registry version `rules-v1+21dad9085f83b08a`. Only products with status `live` are offered; every claim links to the evidence file its entry pins by sha256 (paths are relative to `registries/`).

## Supervised delivery pilot (Week 2 delivery harness) (`delivery-harness`, version 1)

**Status: live**

- What it delivers: One small new service app, built from your order and put live by the delivery harness, with up to two changes, supervised by the owner.
- For whom: Small teams with a backlog of small, new, self-contained services (not changes to large existing systems).
- Price: USD 1200 per pilot (pilot: one small service app, up to two changes)
- Discounts: none approved
- Pilot: up to 2 change(s) included; 1 at a time
- Delivery channel: Factory contract v1 front door (submit_order, order_status) (`factory_v1`)

### Claims and evidence

- **C1** The harness took an order to a released, live app with no person writing code or touching the gate, in two runs (47 and 20 minutes from order to release).
  - Evidence (verified): `evidence/delivery-harness/ffb229d/CLAIMS.md` (sha256 `36ab44cb926e`), `evidence/delivery-harness/ffb229d/ledger/larkspur-pantry-af9e81787909.jsonl` (sha256 `0d4b92fa3c50`), `evidence/delivery-harness/ffb229d/ledger/larkspur-pantry-d2a943fe2f14.jsonl` (sha256 `600a35257f8f`)
- **C2** Every rule the harness builds to names where it came from and why.
  - Evidence (verified): `evidence/delivery-harness/ffb229d/CLAIMS.md` (sha256 `36ab44cb926e`), `evidence/delivery-harness/ffb229d/molds/larkspur-pantry-af9e81787909.json` (sha256 `9c35a537d215`)
- **C3** The code is checked by tests written separately by a different model that the code writers never see.
  - Evidence (verified): `evidence/delivery-harness/ffb229d/CLAIMS.md` (sha256 `36ab44cb926e`), `evidence/delivery-harness/ffb229d/DESIGN.md` (sha256 `3c712c4d9833`)
- **C4** A repeated request gets the first answer and is not acted on twice.
  - Evidence (verified): `evidence/delivery-harness/ffb229d/CLAIMS.md` (sha256 `36ab44cb926e`), `evidence/delivery-harness/ffb229d/harness/deploy.py` (sha256 `364f09131d56`), `evidence/delivery-harness/ffb229d/RESULTS.md` (sha256 `89275bc9ca21`)

### What it does not do

- Its evidence covers building and releasing a new app from an order (DESIGN.md); changing an existing codebase was never shown, so it is not offered.
- In one graded run, outcome correctness was low (3 of 42), partly because of a service outage.
- Builds depend on outside model services; outages delayed every recorded run.

## Routing audit trial (Week 1 model-routing plugin for Pi 1.9.1) (`pilot-router-audit`, version 1)

**Status: paused** — not offered: no owner-approved price; live routing-off run with real models not performed (OI-11).

- What it delivers: The plugin installed with routing off and traces on, run on up to five of the team's tasks, with a receipt of model use and cost.
- For whom: Small teams that already use the Pi coding agent (version 1.9.1) and want an audit trail of model use and cost.
- Price: none approved by the owner, so no price may be quoted.
- Discounts: none approved
- Pilot: up to 0 change(s) included; 1 at a time
- Delivery channel: A signed trial becomes a task in the owner's queue; the owner installs and runs it and marks the status (`owner_task`)

### Claims and evidence

- **RA1** With routing switched off, the plugin pins the strong model (offline unit test of plugin 1.1.1). Measured on: plugin 1.1.1, commit d34944f, offline unit tests in a network jail, 25 Dec 2026 (49 of 49 pass).
  - Evidence (verified): `evidence/pilot-router-audit/d34944f/plugin/test/router.test.ts` (sha256 `23c6e7ecad2d`), `evidence/pilot-router-audit/d34944f/router-unit-tests-netjail.log` (sha256 `af123e9a3927`)

### What it does not do

- Routing did not beat the strong model: 1 of 5 held-out tasks against 2 of 5 (CLAIMS.md #1, plugin 1.0.1).
- Its own memo advises not to turn routing on for engineers yet (MEMO.md).
- Works only with Pi 1.9.1.
- No live run with real models and routing off has been made with the current version.
