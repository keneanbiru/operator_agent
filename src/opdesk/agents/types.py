"""Values exchanged between the role handlers and their executor."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Fact:
    subject: str
    key: str
    value: str
    source: str
    kind: str = "observation"


@dataclass
class Task:
    kind: str
    run_id: str
    now_v: str
    prospect_id: str = None
    person_id: str = None
    event: dict = None
    data: dict = field(default_factory=dict)


@dataclass
class RoleOutput:
    agent_id: str
    handler: str
    task_kind: str
    proposals: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    stage: str = None
    qualification: dict = field(default_factory=dict)
    intent: str = None
    notes: list = field(default_factory=list)
    silent_repeat: bool = False      # I-61: a repeated request after the holding message gets no reply


class RoleViolation(RuntimeError):
    """A role attempted to exceed its registry permissions."""


class AgentUnavailable(RuntimeError):
    """An entry is missing, invalid or has no supported handler."""
