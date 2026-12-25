"""Deterministic, registry-authorized operating roles."""

from .types import AgentUnavailable, Fact, RoleOutput, RoleViolation, Task
from .executor import Executor

__all__ = (
    "AgentUnavailable",
    "Executor",
    "Fact",
    "RoleOutput",
    "RoleViolation",
    "Task",
)
