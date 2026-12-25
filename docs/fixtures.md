# Evaluation and course fixtures (kept OUTSIDE the repository)

**Why:** course documents (the brief, operator contract, tutorial, plan, notes) and the interim scenarios'
sealed/rubric halves must not be in the operator repository, and runtime agents must not be able to read the
sealed criteria (M0 correction 1).

**Where:** `$OPDESK_FIXTURES`, default `~/trp2-week3-fixtures` (mode 700):
- `sources/`: brief.txt (incomplete copy, kept), brief-full.txt (full brief, 25 Dec), operator-contract-v1.pdf, plan-v3.1.md, main-notes.md, tutorial.pptx
- `interim-eval/<scenario-folder>/<scenario>/{sealed.yaml, rubric.yaml}`: 60 files, mirroring `interim/world/`
- `interim-packages/operator-desk-followup-1.0.6.zip`: the never-uploaded package, which contains a sealed half

**Pinned hashes:** `fixtures/MANIFEST.json` (in the repo) records the sha256, size and original location of each of the
66 files. Only hashes are committed, never contents. The move was checked byte-for-byte against the pre-move backup
`~/backups/trp2-week3-operator/pre-M0-corrections-20261224T190335.tar.gz`.

**Loading (evaluator or developer code only):**
```python
import sys; sys.path.insert(0, "tools"); import fixtures
text = fixtures.read_text("sources/brief.txt")        # raises FixtureError if missing, changed or not in the manifest
fixtures.verify()                                     # checks all 66
```
CLI: `micromamba run -n operator python -I tools/fixtures.py verify`.
Interim regression on a combined temporary copy: `python -I tools/run_interim_regress.py <scenarios-folder>`.

**To set up on another machine:** copy the folder from a backup, or recreate it from the original sources
(Downloads and the session transcript; see docs/sources/README.md), then run `tools/fixtures.py verify`.
Any hash mismatch is an error.

**Runtime isolation (two layers):**
1. Code: `src/opdesk/paths.runtime_open` refuses the fixture area (symlinks and `..` resolved first), any sealed/rubric
   file name, writes, and anything outside the runtime folders. A test checks that no other runtime module opens files
   directly, and that `src/opdesk` has no way to load fixtures.
2. OS: `tools/runtime_jail.sh` runs runtime processes with no network, with the fixture root replaced by an empty
   tmpfs. Verified by `tests/m0_runtime` (all 66 files unreadable), with a positive control in the evaluator jail.
Limitation (OI-16): both run as the same OS user, so runtime processes must be started through runtime_jail.sh.
