"""Shared test setup. Two layers keep tests away from the live world (M0-06, M0 correction 3):

1. OS layer (the real mechanism): every suite runs inside tools/netjail.sh, a new network namespace
   (bwrap --unshare-net) with only loopback. This covers the test process AND every subprocess it starts.
   A test that is not marked `install` FAILS if it is not inside the jail (OPDESK_NETJAIL=1 and own namespace).
2. In-process layer (defence in depth only): socket connect/DNS to anything but loopback raises BlockedNetwork.
   It does NOT cover subprocesses; it is not relied on as evidence of isolation.
The `install` test is the only exception: it runs outside the jail and downloads from PyPI (read-only).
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


def in_netjail():
    host = os.environ.get("OPDESK_HOST_NETNS")
    return os.environ.get("OPDESK_NETJAIL") == "1" and host is not None and os.readlink("/proc/self/ns/net") != host


@pytest.fixture(autouse=True)
def _require_netjail(request):
    if request.node.get_closest_marker("install"):
        return
    if not in_netjail():
        pytest.fail("not inside tools/netjail.sh: run tests with tools/run_suite.py (or tools/netjail.sh)")
    if Path(str(request.node.fspath)).parent.name.endswith("_runtime") and os.environ.get("OPDESK_RUNTIME_JAIL") != "1":
        pytest.fail("runtime-jail suite must run inside tools/runtime_jail.sh (run_suite.py --runtime-jail)")


@pytest.fixture
def root():
    return ROOT
