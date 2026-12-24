"""Crash points for recovery tests (M1-03/04/05/11). Active ONLY in UNIT_TEST mode with OPDESK_CRASH_AT set.

point("name") ends the process at once (os._exit, no cleanup, like a kill -9) when OPDESK_CRASH_AT equals name.
"""
import os

from .mode import Mode, current_mode

CRASH_EXIT = 77


def point(name: str) -> None:
    if os.environ.get("OPDESK_CRASH_AT") == name and current_mode() is Mode.UNIT_TEST:
        os._exit(CRASH_EXIT)
