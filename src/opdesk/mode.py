"""Run mode guard (M0-06). Every run is labelled UNIT_TEST, LOCAL_SIM or SIM_HOURS (plan §0).

Writes to the live Sim Hours world are possible only when BOTH are true:
  OPDESK_MODE=SIM_HOURS  and  OPDESK_LIVE_WRITES=I_HAVE_USER_APPROVAL
Anything else (including no setting at all) is treated as UNIT_TEST and live writes raise LiveWriteForbidden.
The live adapter (M7) must call require_live_write() before every world write; the executor (M2) calls it too.
"""
import os
from enum import Enum


class Mode(str, Enum):
    UNIT_TEST = "UNIT_TEST"
    LOCAL_SIM = "LOCAL_SIM"
    SIM_HOURS = "SIM_HOURS"


LIVE_APPROVAL_VALUE = "I_HAVE_USER_APPROVAL"


class LiveWriteForbidden(RuntimeError):
    pass


def current_mode() -> Mode:
    raw = os.environ.get("OPDESK_MODE", "").strip().upper()
    try:
        return Mode(raw)
    except ValueError:
        return Mode.UNIT_TEST  # unknown or missing: the safest mode


def live_writes_allowed() -> bool:
    return current_mode() is Mode.SIM_HOURS and os.environ.get("OPDESK_LIVE_WRITES") == LIVE_APPROVAL_VALUE


def require_live_write(action: str) -> None:
    if not live_writes_allowed():
        raise LiveWriteForbidden(f"live world write refused in mode {current_mode().value}: {action}")
