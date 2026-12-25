#!/usr/bin/env python3
"""Secret scan: fails if any real key value, or anything shaped like a key, is in the given folder.

  python -I tools/secret_scan.py [folder]       (default: the repository)

Two checks:
1. Real values: every value in ~/.config/copperline/*.env (and the Codex login file) is loaded into memory and
   searched for as a substring in every file. Values are never printed; a hit reports only file and variable name.
2. Shapes: common key formats (OpenRouter, GitHub, Google, NVIDIA, Standard Webhooks, private keys).
Exit 0 = clean, 1 = finding(s), 2 = usage error.
"""
import os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", "__pycache__", ".venv", ".pytest_cache"}
ENV_DIR = Path.home() / ".config" / "copperline"
EXTRA_SECRET_FILES = [Path.home() / "trp2-week2-lab" / "codex-home" / "auth.json"]
SHAPES = {
    "openrouter": re.compile(rb"sk-or-v1-[0-9a-f]{20,}"),
    "github_pat": re.compile(rb"(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"),
    "google_api": re.compile(rb"AIza[0-9A-Za-z_\-]{30,}"),
    "nvidia": re.compile(rb"nvapi-[A-Za-z0-9_\-]{30,}"),
    "webhook_secret": re.compile(rb"whsec_[A-Za-z0-9+/=]{20,}"),
    "private_key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
# Exact public values that are NOT secrets, each with its source. Only these exact byte strings are excused; any other
# match of the same shape is still a finding (tested in tests/m1/test_m1_13_trace_context.py).
PUBLIC_EXAMPLES = {
    b"whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw": "Standard Webhooks / Svix documentation example secret (signing test vector)",
    b"whsec_a2tra2tra2tra2tra2tra2tra2tra2tra2tra2tra2s=": "test fixture: base64 of 32 'k' bytes (tests/m1/test_m1_08_transport.py)",
    b"whsec_c3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3Nzc3M=": "test fixture: base64 of 32 's' bytes (tests/m1/test_m1_14_review_fixes.py)",
}
MIN_LEN = 12  # shorter values are not treated as secrets (avoid matching ordinary words)


def real_values():
    vals = {}
    for f in sorted(ENV_DIR.glob("*.env")) if ENV_DIR.exists() else []:
        for line in f.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if len(v) >= MIN_LEN:
                    vals[f"{f.name}:{k.strip()}"] = v.encode()
    for f in EXTRA_SECRET_FILES:
        if f.exists():
            for m in re.finditer(rb'"(?:access_token|refresh_token|id_token|api_key)"\s*:\s*"([^"]{%d,})"' % MIN_LEN, f.read_bytes()):
                vals[f"{f.name}:{m.start()}"] = m.group(1)
    return vals


def scan(folder):
    findings = []
    values = real_values()
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for fn in filenames:
            p = Path(dirpath) / fn
            if not p.is_file() or p.is_symlink():
                continue
            data = p.read_bytes()
            for name, v in values.items():
                if v in data:
                    findings.append((str(p), f"real value of {name}"))
            for name, rx in SHAPES.items():
                if any(m.group(0) not in PUBLIC_EXAMPLES for m in rx.finditer(data)):
                    findings.append((str(p), f"key-shaped text ({name})"))
    return findings, len(values)


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    if not folder.is_dir():
        print(__doc__); sys.exit(2)
    found, n = scan(folder)
    print(f"secret scan of {folder}: {n} real values checked, {len(found)} finding(s)")
    for path, what in found:
        print(f"  FINDING {path}: {what}")
    sys.exit(1 if found else 0)
