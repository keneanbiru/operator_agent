"""M0 correction 3: the network isolation mechanism, verified (not assumed from removed API keys).

Mechanism: tools/netjail.sh = bwrap --unshare-net. These tests prove, from INSIDE a normal test run, that the
test process and its subprocesses are in a separate network namespace with only loopback. The in-process socket
patch in conftest is shown NOT to cover subprocesses, so it is not the evidence."""
import errno, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ("import socket,errno,sys\n"
         "s=socket.socket(); s.settimeout(3)\n"
         "try:\n    s.connect(('192.0.2.1', 443)); print('CONNECTED')\n"
         "except OSError as e:\n    print(errno.errorcode.get(e.errno, e.errno))\n")


def test_running_inside_own_network_namespace():
    assert os.environ.get("OPDESK_NETJAIL") == "1"
    host = os.environ["OPDESK_HOST_NETNS"]          # recorded by tools/run_suite.py BEFORE entering the jail
    assert os.readlink("/proc/self/ns/net") != host


def test_only_loopback_interface_and_no_routes():
    ifaces = [l.split(":")[0].strip() for l in Path("/proc/net/dev").read_text().splitlines()[2:]]
    assert ifaces == ["lo"]
    assert Path("/proc/net/route").read_text().strip().splitlines()[1:] == []


def test_subprocess_without_inprocess_patch_cannot_connect():
    """A fresh interpreter (no conftest patch) gets ENETUNREACH at once: the OS layer is what blocks it.
    192.0.2.1 is TEST-NET-1 (RFC 5737), never routed."""
    r = subprocess.run([sys.executable, "-I", "-c", PROBE], capture_output=True, text=True, timeout=20)
    assert r.stdout.strip() == "ENETUNREACH", r.stdout + r.stderr


def test_subprocess_dns_fails():
    r = subprocess.run([sys.executable, "-I", "-c",
                        "import socket\ntry:\n socket.getaddrinfo('simhours.10academy.org',443);print('RESOLVED')\n"
                        "except OSError as e:\n print('FAILED')"], capture_output=True, text=True, timeout=20)
    assert r.stdout.strip() == "FAILED"


def test_curl_subprocess_cannot_reach_sim_hours():
    r = subprocess.run(["curl", "-s", "-m", "5", "-o", "/dev/null", "-w", "%{http_code}",
                        "https://simhours.10academy.org/"], capture_output=True, text=True, timeout=30)
    assert r.returncode != 0 and r.stdout.strip() in ("000", "")


def test_week2_baseline_logs_show_jail():
    """The legacy Week 2 tests also ran in the jail: each log starts with the namespace id and interface list."""
    logs = sorted((ROOT / "evidence" / "m0" / "week2-baseline-netjail").glob("week2-*.log"))
    assert len(logs) == 5
    for p in logs:
        first = p.read_text().splitlines()[0]
        assert first.startswith("netns=net:[") and first.endswith("ifaces=lo,"), (p.name, first)
