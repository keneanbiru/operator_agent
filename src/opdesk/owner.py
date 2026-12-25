"""Local owner authentication (decision 14: authenticated local owner; no agent self-approval).

The owner key is a random 32-byte secret in <data>/owner/owner.key (mode 600), created by `init_key`. Only owner
tools (the CLI, the scripted owner in tests) read it. Agent code never receives it: graph nodes only READ decisions
that the owner path wrote. A proof is HMAC-SHA256(key, canonical([action..., nonce])) plus the nonce; each nonce is
accepted once (replayed decisions are refused by the caller's UNIQUE nonce column).
"""
import hashlib, hmac, secrets

from . import paths
from .db import canonical


class OwnerAuthError(PermissionError):
    pass


def _key_path(data_dir):
    p = data_dir / "owner" / "owner.key"
    if p.is_symlink():  # includes dangling links, before init resolves the write destination
        raise OwnerAuthError("owner key must not be a symlink")
    return p


def init_key(data_dir) -> None:
    p = _key_path(data_dir)
    if not p.exists():
        paths.write_private(p, secrets.token_hex(32))


def _key(data_dir) -> bytes:
    p = _key_path(data_dir)
    if not p.exists():
        raise OwnerAuthError("no owner key: run `python -m opdesk.cli init-owner` first")
    return bytes.fromhex(paths.read_private(p).strip())


def sign(data_dir, action: tuple, nonce: str = None) -> dict:
    nonce = nonce or secrets.token_hex(16)
    mac = hmac.new(_key(data_dir), canonical([*action, nonce]).encode(), hashlib.sha256).hexdigest()
    return {"nonce": nonce, "mac": mac}


def consume(conn, nonce, purpose) -> None:
    """Inside the caller's transaction: a proof is accepted once, whatever it was for and whatever its effect."""
    import sqlite3, time
    try:
        conn.execute("INSERT INTO owner_nonces(nonce, purpose, at) VALUES (?,?,?)", (nonce, purpose[:200], time.time()))
    except sqlite3.IntegrityError:
        raise OwnerAuthError("this owner proof was already used") from None


def verify(data_dir, action: tuple, proof) -> str:
    if not isinstance(proof, dict) or not isinstance(proof.get("nonce"), str) or not isinstance(proof.get("mac"), str):
        raise OwnerAuthError("owner proof missing")
    good = hmac.new(_key(data_dir), canonical([*action, proof["nonce"]]).encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, proof["mac"]):
        raise OwnerAuthError("owner proof does not match this exact action")
    return proof["nonce"]
