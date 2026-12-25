"""Crash and pause points for recovery and race tests (M1-03/04/05/11, review P0 tests). Active ONLY in UNIT_TEST mode.

point("name"):
  - OPDESK_CRASH_AT=name  -> the process ends at once (os._exit, no cleanup, like kill -9);
  - OPDESK_PAUSE_AT=name  -> the thread writes <data>/paused-<name> and waits (max 60 s) until <data>/release-<name>
    exists, so a test can act (e.g. stop) at exactly that moment and then let the thread continue.
"""
import os, time

from .mode import Mode, current_mode

CRASH_EXIT = 77


def point(name: str) -> None:
    if current_mode() is not Mode.UNIT_TEST:
        return
    if os.environ.get("OPDESK_CRASH_AT") == name:
        os._exit(CRASH_EXIT)
    if os.environ.get("OPDESK_PAUSE_AT") == name:
        from . import paths
        d = paths.data_dir()
        paths.write_private(d / f"paused-{name}", str(os.getpid()))
        end = time.time() + 60
        while not (d / f"release-{name}").exists() and time.time() < end:
            time.sleep(0.02)
