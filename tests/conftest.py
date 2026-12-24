"""Shared test setup.

Every test runs in UNIT_TEST mode with outbound network blocked: only loopback (127.0.0.1, ::1, localhost)
and Unix sockets may be opened. A test that tries to reach the internet fails with BlockedNetwork.
This is what makes "the test environment cannot write to the live world" true for every suite (M0-06).
"""
import os, socket, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

for var in ("OPDESK_MODE", "OPDESK_LIVE_WRITES"):
    os.environ.pop(var, None)
os.environ["OPDESK_MODE"] = "UNIT_TEST"

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class BlockedNetwork(RuntimeError):
    pass


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_getaddrinfo = socket.getaddrinfo


def _check(address):
    if isinstance(address, (str, bytes)):  # Unix socket path
        return
    host = address[0]
    if host not in LOOPBACK:
        raise BlockedNetwork(f"outbound network blocked in tests: {host}")


def _connect(self, address):
    _check(address)
    return _real_connect(self, address)


def _connect_ex(self, address):
    _check(address)
    return _real_connect_ex(self, address)


def _getaddrinfo(host, *a, **k):
    if host not in LOOPBACK and host is not None:
        raise BlockedNetwork(f"DNS lookup blocked in tests: {host}")
    return _real_getaddrinfo(host, *a, **k)


socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex
socket.getaddrinfo = _getaddrinfo


@pytest.fixture
def root():
    return ROOT
