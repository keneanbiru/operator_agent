"""Registry loader (M2; M3 adds the owner and agent registries and run-time owner changes). Files under registries/ are the ONE source of truth for
rules and products. Every entry is checked against its JSON schema; an entry that fails is never read by anything
(Appendix A: "An entry that fails its schema is never read by an agent").

The policy version is derived from the exact bytes of every file read, so any change to a rule or a price produces a
new version, and every decision records the version it used.

M3 (amendment M3-A2): an owner's change that arrives during a run is stored in registry_changes (who, when, why,
the exact patch, owner proof) and applied on top of the files for THAT run only (a practice run's change never leaks
into another run). registry.current(conn, run_id) is what every gate reads; its version chains the file version with
every applied change, so a decision made before the change can never authorize an action after it (the M2 gate
compares the version of the approval, the check and the decision). Earlier versions stay in the table for traces."""
from functools import lru_cache
import datetime as dt
import copy, hashlib, json, os, re, secrets, time
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema
import yaml

from . import paths


class RegistryError(RuntimeError):
    pass


def registry_dir() -> Path:
    return Path(os.environ.get("OPDESK_REGISTRY_DIR") or (paths.REPO / "registries")).expanduser().resolve()


def _read(p: Path) -> bytes:
    with paths.runtime_open(p, "rb") as f:
        return f.read()


@dataclass
class Registry:
    rules: dict
    products: dict                      # product_id -> entry (only schema-valid entries)
    invalid: dict = field(default_factory=dict)       # file name -> reason (never read)
    version: str = ""
    owner: dict = field(default_factory=dict)
    agents: dict = field(default_factory=dict)        # agent id -> schema-valid entry
    file_version: str = ""
    changes: list = field(default_factory=list)       # applied run-time changes (change ids), in order
    schemas: dict = field(default_factory=dict)

    @property
    def tiers(self):
        return self.rules["action_tiers"]

    @property
    def params(self):
        return self.rules["params"]

    def rule(self, rid):
        return next(r for r in self.rules["rules"] if r["id"] == rid)

    def prices(self, product_id):
        """The owner's approved prices of ONE live product (review H03: never pooled across products)."""
        prod = self.products.get(product_id)
        return list(prod["prices"]) if prod and prod["status"] == "live" else []

    def discounts(self, product_id):
        prod = self.products.get(product_id)
        return {float(d["percent"]) for d in prod.get("approved_discounts", [])} if prod and prod["status"] == "live" \
            else set()

    def approved_amounts(self, product_id=None):
        """Amounts (USD) approved for one product; with no product, for every live product (reporting only)."""
        ids = [product_id] if product_id else list(self.products)
        return {float(p["amount_usd"]) for i in ids for p in self.prices(i)}

    def claims(self, product_id):
        """Only claims whose every evidence file exists with its pinned sha256 (review M01)."""
        prod = self.products.get(product_id)
        return [c for c in prod["claims"] if c.get("verified")] if prod and prod["status"] == "live" else []

    def claim(self, product_id, claim_id):
        return next((c for c in self.claims(product_id) if c["id"] == claim_id), None)


def _verify_evidence(d, files, h):
    problems = []
    for e in files:
        p = (d / e["path"]).resolve()
        if not str(p).startswith(str(d.resolve()) + "/"):
            problems.append(f"{e['path']}: outside the registry")
            continue
        try:
            b = _read(p)
        except OSError:
            problems.append(f"{e['path']}: missing")
            continue
        got = hashlib.sha256(b).hexdigest()
        h.update(e["path"].encode() + b"\0" + got.encode())    # evidence is part of the version too
        if got != e["sha256"]:
            problems.append(f"{e['path']}: sha256 differs")
    return not problems, problems


# The most each handler may ever propose (closed set in code). An agent entry may only NARROW it (M3-01: "registry
# entries cannot grant unsupported capabilities"); an entry asking for more is invalid and never loaded.
HANDLER_MAX = {
    "lead.v1": {"internal_note", "owner_notice"},
    "research.v1": {"research_read", "internal_note"},
    "outreach.v1": {"draft_message", "send_message", "follow_up"},
    "conversation.v1": {"send_message", "quote_price", "book_call", "handoff_to_owner", "internal_note"},
    "pilot.v1": {"pilot_order", "pilot_scope_confirm", "send_message", "handoff_to_owner", "internal_note"},
    "inquiry.v1": {"owner_notice", "internal_note"},
    "followup.v1": {"follow_up", "internal_note"},
}


@lru_cache(maxsize=64)
def _parsed(raw):
    return yaml.safe_load(raw)


def _yaml(raw):
    return copy.deepcopy(_parsed(raw))


@lru_cache(maxsize=128)
def _validated(data, schema):
    jsonschema.validate(json.loads(data), json.loads(schema))


def _validate(data, schema):
    try:
        encoded = json.dumps(data, allow_nan=False)
    except (TypeError, ValueError):
        return jsonschema.validate(data, schema)
    if json.loads(encoded) != data:  # YAML mapping keys need not be strings
        return jsonschema.validate(data, schema)
    _validated(encoded, json.dumps(schema, allow_nan=False))


def _load_owner(d, h, schema):
    raw = _read(d / "owner.yaml")
    h.update(b"owner.yaml\0" + raw)
    owner = _yaml(raw)
    try:
        _validate(owner, schema)
    except jsonschema.ValidationError as e:
        raise RegistryError(f"owner.yaml fails its schema: {e.message}") from None   # authority itself: stop
    qids = [q["id"] for q in owner["open_questions"]]
    if len(qids) != len(set(qids)):
        raise RegistryError("owner.yaml: duplicate question id")
    for person in owner["people"]:
        unknown = set(person["may_answer"]) - set(qids)
        if unknown:
            raise RegistryError(f"owner.yaml: {person['id']} may answer unknown questions {sorted(unknown)}")
    return owner


def _load_agents(d, h, schema, tiers):
    agents, invalid = {}, {}
    adir = d / "agents"
    for f in sorted(adir.glob("*.yaml")) if adir.exists() else []:
        b = _read(f)
        h.update(b"agents/" + f.name.encode() + b"\0" + b)
        try:
            entry = _yaml(b)
            _validate(entry, schema)
            extra = set(entry["allowed_kinds"]) - HANDLER_MAX[entry["handler"]]
            if extra:
                raise RegistryError(f"grants kinds its handler {entry['handler']} cannot do: {sorted(extra)}")
            unknown = set(entry["allowed_kinds"]) - set(tiers)
            if unknown:
                raise RegistryError(f"kinds with no tier in rules.yaml: {sorted(unknown)}")
            if entry["id"] in agents:
                raise RegistryError(f"duplicate agent id {entry['id']}")
            if f.stem != entry["id"]:
                raise RegistryError(f"file name {f.name} does not match id {entry['id']}")
            agents[entry["id"]] = entry
        except (jsonschema.ValidationError, yaml.YAMLError, RegistryError, TypeError, AttributeError) as e:
            invalid[f"agents/{f.name}"] = getattr(e, "message", str(e))[:300]
    return agents, invalid


def load(d: Path = None) -> Registry:
    d = Path(d) if d else registry_dir()
    h = hashlib.sha256()
    names = ("rules", "product", "owner", "agent")
    raw_s = {n: _read(d / "schemas" / f"{n}.schema.json") for n in names}
    for n in names:
        h.update(f"{n}.schema.json".encode() + b"\0" + raw_s[n])       # schemas are authority too (review)
    schemas = {n: json.loads(raw_s[n]) for n in names}
    schema_rules, schema_product = schemas["rules"], schemas["product"]
    raw = _read(d / "rules.yaml")
    h.update(b"rules.yaml\0" + raw)
    rules = _yaml(raw)
    try:
        _validate(rules, schema_rules)
    except jsonschema.ValidationError as e:
        # Rules are the authority itself: an invalid rule file stops everything (nothing may run without rules).
        raise RegistryError(f"rules.yaml fails its schema: {e.message}") from None
    ids = [r["id"] for r in rules["rules"]]
    if len(ids) != len(set(ids)):
        raise RegistryError("duplicate rule id")
    products, invalid = {}, {}
    pdir = d / "products"
    for f in sorted(pdir.glob("*.yaml")) if pdir.exists() else []:
        b = _read(f)
        h.update(f.name.encode() + b"\0" + b)
        try:
            entry = _yaml(b)
            _validate(entry, schema_product)
            if entry["id"] in products:
                raise RegistryError(f"duplicate product id {entry['id']}")
            for c in entry["claims"]:
                c["verified"], c["evidence_problems"] = _verify_evidence(d, c["evidence"], h)
            products[entry["id"]] = entry
        except (jsonschema.ValidationError, yaml.YAMLError, RegistryError) as e:
            invalid[f.name] = getattr(e, "message", str(e))[:300]
    owner = _load_owner(d, h, schemas["owner"])
    agents, bad_agents = _load_agents(d, h, schemas["agent"], rules["action_tiers"])
    invalid.update(bad_agents)
    v = f"rules-v{rules['version']}+{h.hexdigest()[:16]}"
    return Registry(rules=rules, products=products, invalid=invalid, version=v, owner=owner, agents=agents,
                    file_version=v, schemas=schemas)


# ---- run-time owner changes (M3-A2) --------------------------------------------------------------------------------
_PATHS = [
    (re.compile(r"^params\.(call_hours|global_daily_send_cap|unanswered_gap_hours|max_unanswered_outreach|"
                r"quiet_days_after_max|default_call_minutes)$"), "param"),
    (re.compile(r"^action_tiers\.([a-z_]+)$"), "tier"),
    (re.compile(r"^products\.([a-z0-9-]+)\.(prices|approved_discounts|status)$"), "product"),
]


class ChangeRefused(RegistryError):
    pass


def _check_param(name, value):
    """A changed parameter must be a real value of the right shape; HELD stays allowed (the owner may withdraw)."""
    from . import policy                                 # late import: policy imports nothing from registry at load
    if value == "HELD":
        return
    if name == "call_hours":
        ok, why = policy.within_call_hours(value, "2026-01-05T12:00:00+00:00", 30)
        if not ok and "malformed" in why:
            raise ChangeRefused("call_hours change is malformed")
    elif name == "default_call_minutes":
        if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 24 * 60:
            raise ChangeRefused(f"{name} must be a whole number of minutes")
    elif isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ChangeRefused(f"{name} must be a whole number >= 0")
    elif name in ("quiet_days_after_max", "unanswered_gap_hours"):
        days = (dt.date.max - dt.date.min).days
        if value > days * (24 if name == "unanswered_gap_hours" else 1):
            raise ChangeRefused(f"{name} exceeds the supported calendar range")


def apply_patch(reg: Registry, patch: list) -> Registry:
    """A NEW Registry with the patch applied; the input is never modified. Raises ChangeRefused if any operation is
    outside the allowed paths or the result fails the schemas (then nothing applies)."""
    if not isinstance(patch, list) or not patch:
        raise ChangeRefused("a change is a non-empty list of operations")
    rules, products = copy.deepcopy(reg.rules), copy.deepcopy(reg.products)
    for op in patch:
        if not isinstance(op, dict) or set(op) != {"op", "path", "value"} or op["op"] != "set" \
                or not isinstance(op["path"], str):
            raise ChangeRefused("each operation is exactly {op: set, path, value}")
        for rx, kind in _PATHS:
            m = rx.match(op["path"])
            if m:
                break
        else:
            raise ChangeRefused(f"path {op['path']!r} cannot be changed at run time")
        if kind == "param":
            _check_param(m.group(1), op["value"])
            rules["params"][m.group(1)] = op["value"]
        elif kind == "tier":
            if m.group(1) not in rules["action_tiers"]:
                raise ChangeRefused(f"unknown action kind {m.group(1)}")
            rules["action_tiers"][m.group(1)] = op["value"]
        else:
            if m.group(1) not in products:
                raise ChangeRefused(f"unknown product {m.group(1)}")
            products[m.group(1)][m.group(2)] = op["value"]
    try:
        _validate(rules, reg.schemas["rules"])
        for pid, entry in products.items():
            clean = {k: v for k, v in entry.items()}
            clean["claims"] = [{k: v for k, v in c.items() if k not in ("verified", "evidence_problems")}
                               for c in entry["claims"]]
            _validate(clean, reg.schemas["product"])
    except jsonschema.ValidationError as e:
        raise ChangeRefused(f"the changed registry fails its schema: {e.message}") from None
    return Registry(rules=rules, products=products, invalid=dict(reg.invalid), version=reg.version, owner=reg.owner,
                    agents=reg.agents, file_version=reg.file_version, changes=list(reg.changes), schemas=reg.schemas)


def _chain(parent_version, change_id, patch):
    return parent_version.split("~")[0] + "~" + hashlib.sha256(
        (parent_version + "\0" + change_id + "\0" + json.dumps(patch, sort_keys=True)).encode()).hexdigest()[:16]


def change_action(run_id, patch, why):
    """What the owner signs for a change (owner.sign/verify): the run, the exact patch and the reason."""
    return ("registry_change", run_id, json.dumps(patch, sort_keys=True), why)


# A process that serves runs from another registry folder (M7 world runs: world_agents) sets this to
# run_id -> Registry, so a caller that names no base still reads THAT run's files, never the default folder
# (audit A1, 26 Dec: pipeline/inquiry read the sandbox registry in a world run; after an owner change the chain broke)
BASE_FOR_RUN = None


def current(conn, run_id, base: Registry = None) -> Registry:
    """The registry every gate reads for this run: the files plus every recorded change of this run, in order."""
    if base is None and run_id is not None and BASE_FOR_RUN is not None:
        base = BASE_FOR_RUN(run_id)
    reg = base if base is not None else load()
    if run_id is None:
        return reg
    for r in conn.execute("SELECT change_id, patch_json, new_version, parent_version FROM registry_changes"
                          " WHERE run_id=? ORDER BY seq", (run_id,)):
        if r["parent_version"] != reg.version:
            # the files changed under recorded changes: refuse to guess how they combine (holds every action)
            raise RegistryError(f"registry change {r['change_id']} was made on {r['parent_version']}, files are now"
                                f" {reg.version}; the owner must re-confirm the change")
        reg = apply_patch(reg, json.loads(r["patch_json"]))
        reg.version, reg.changes = r["new_version"], reg.changes + [r["change_id"]]
    return reg


def record_change(conn, data_dir, run_id, patch, why, who, at_v, proof, source, base: Registry = None) -> dict:
    """Inside the caller's transaction. Verifies the owner's proof for this exact change, applies it to the run's
    current registry and stores its lineage. A rejected patch leaves only a refusal trace."""
    from . import owner as owner_mod
    reg = current(conn, run_id, base)
    try:
        if not isinstance(why, str) or not why.strip() or not isinstance(who, str) or not who.strip():
            raise ChangeRefused("a change needs who and why")
        allowed = {a["who"] for a in reg.owner.get("authority", []) if "rule_change" in a["may_approve"]}
        if who not in allowed:
            raise ChangeRefused(f"{who} may not change the registry")
        nonce = owner_mod.verify(data_dir, change_action(run_id, patch, why), proof)
        new = apply_patch(reg, patch)
    except ChangeRefused as exc:
        exc.refusal = dict(trigger=source, agent="registry", action="registry_change_refused",
                           run_id=run_id, virtual_at=at_v, reason=str(exc), policy_version=reg.version,
                           context={"who": who, "why": why, "patch": patch})
        raise
    owner_mod.consume(conn, nonce, f"registry_change:{run_id}")
    seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM registry_changes WHERE run_id=?", (run_id,)).fetchone()[0]
    cid = f"chg_{secrets.token_hex(8)}"
    nv = _chain(reg.version, cid, patch)
    conn.execute("INSERT INTO registry_changes(change_id, run_id, seq, parent_version, new_version, who, at_v, at_real,"
                 " why, patch_json, source, owner_nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (cid, run_id, seq, reg.version, nv, who, at_v, time.time(), why, json.dumps(patch, sort_keys=True),
                  source, nonce))
    notify(conn, run_id, nv, [op["path"] for op in patch])
    return {"change_id": cid, "seq": seq, "parent_version": reg.version, "new_version": nv}


def lineage(conn, run_id):
    return [dict(r) for r in conn.execute("SELECT change_id, seq, parent_version, new_version, who, at_v, why, source,"
                                          " patch_json FROM registry_changes WHERE run_id=? ORDER BY seq", (run_id,))]


def notify(c, run, version, paths):
    """Index open work by envelope. All approvals bind the entire registry."""
    rows = c.execute(
        "SELECT p.action_id,p.kind,p.source_refs_json,o.proposal_json,a.approval_id FROM proposals p "
        "LEFT JOIN outbox o USING(action_id) LEFT JOIN approval_requests a USING(action_id) "
        "WHERE p.run_id=? AND (a.state IN ('pending','approved') OR o.state IN ('queued','held')) "
        "AND COALESCE(o.state,'') NOT IN ('sent','cancelled','failed')", (run,)).fetchall()
    changed, deps = set(), {}
    for aid, kind, refs, proposal, approval in rows:
        try:
            deps[aid] = set(json.loads(refs))
            product = json.loads(proposal or "{}").get("product_id")
            if approval or not product or any(
                    path.startswith("products."+product+".") or path == "action_tiers."+kind or
                    not path.startswith(("products.", "action_tiers.")) for path in paths):
                changed.add(aid)
        except (TypeError, ValueError, AttributeError):
            changed.update(r[0] for r in rows)
    while True:
        more = {aid for aid, refs in deps.items() if refs & changed} - changed
        if not more:
            break
        changed.update(more)
    c.executemany("INSERT OR IGNORE INTO owner_alerts VALUES(?,?,?,?)",
                  [(run, version, aid, "policy changed: stale approval held, queued work requires recheck")
                   for aid in changed])
