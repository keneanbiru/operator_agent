"""Registry loader (M2; M3 adds owner and agent registries). Files under registries/ are the ONE source of truth for
rules and products. Every entry is checked against its JSON schema; an entry that fails is never read by anything
(Appendix A: "An entry that fails its schema is never read by an agent").

The policy version is derived from the exact bytes of every file read, so any change to a rule or a price produces a
new version, and every decision records the version it used."""
import hashlib, json, os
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


def load(d: Path = None) -> Registry:
    d = Path(d) if d else registry_dir()
    h = hashlib.sha256()
    sr, sp = _read(d / "schemas" / "rules.schema.json"), _read(d / "schemas" / "product.schema.json")
    h.update(b"rules.schema.json\0" + sr + b"product.schema.json\0" + sp)     # schemas are authority too (review)
    schema_rules, schema_product = json.loads(sr), json.loads(sp)
    raw = _read(d / "rules.yaml")
    h.update(b"rules.yaml\0" + raw)
    rules = yaml.safe_load(raw)
    try:
        jsonschema.validate(rules, schema_rules)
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
            entry = yaml.safe_load(b)
            jsonschema.validate(entry, schema_product)
            if entry["id"] in products:
                raise RegistryError(f"duplicate product id {entry['id']}")
            for c in entry["claims"]:
                c["verified"], c["evidence_problems"] = _verify_evidence(d, c["evidence"], h)
            products[entry["id"]] = entry
        except (jsonschema.ValidationError, yaml.YAMLError, RegistryError) as e:
            invalid[f.name] = getattr(e, "message", str(e))[:300]
    return Registry(rules=rules, products=products, invalid=invalid,
                    version=f"rules-v{rules['version']}+{h.hexdigest()[:16]}")
