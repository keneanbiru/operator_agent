"""Context Manager interface (plan M1 step 5; completed in M4). Every model call in later milestones gets its input
from ContextManager.build so that budgets, protected records and manifests are applied in one place.

Implemented now: the request/pack types, the manifest (ids + content hashes, never secrets), a hash over the manifest,
and the size measurement. Token counts are labelled: 'estimate:chars/4' until a provider tokenizer or provider-reported
usage is measured in M4 (no invented counts). Protected items are never dropped: if they do not fit, build() raises
ContextOverBudget so the caller splits or holds the task (M4-01).
"""
import hashlib
from dataclasses import dataclass, field

from .db import canonical


class ContextOverBudget(RuntimeError):
    pass


@dataclass
class Item:
    ref: str                 # source id (memory record, message, rule version...)
    text: str
    protected: bool = False  # commitments, opt-outs, approvals, prices, current rules


@dataclass
class ContextRequest:
    role: str
    task: str
    items: list = field(default_factory=list)
    input_cap_tokens: int = 0       # 0 = not configured yet: build refuses (no guessed limit)
    output_reserve_tokens: int = 0


@dataclass
class ContextPack:
    role: str
    text: str
    manifest: list
    manifest_hash: str
    tokens: int
    token_method: str
    dropped: list


def estimate_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def build(req: ContextRequest) -> ContextPack:
    if req.input_cap_tokens <= 0:
        raise ContextOverBudget(f"no measured input cap configured for role {req.role}; refusing to guess one")
    budget = req.input_cap_tokens - req.output_reserve_tokens
    parts, manifest, dropped, used = [f"TASK: {req.task}"], [], [], estimate_tokens(req.task)
    for it in sorted(req.items, key=lambda i: not i.protected):       # protected first, original order otherwise
        cost = estimate_tokens(it.text)
        if used + cost > budget:
            if it.protected:
                raise ContextOverBudget(f"protected item {it.ref} does not fit; split or hold the task")
            dropped.append(it.ref)
            continue
        parts.append(f"[{it.ref}] {it.text}")
        manifest.append({"ref": it.ref, "sha256": hashlib.sha256(it.text.encode()).hexdigest(), "protected": it.protected,
                         "tokens": cost})
        used += cost
    return ContextPack(req.role, "\n".join(parts), manifest, hashlib.sha256(canonical(manifest).encode()).hexdigest(),
                       used, "estimate:chars/4", dropped)
