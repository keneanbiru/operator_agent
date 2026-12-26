"""One place that makes data safe to store or log (Codex review H10, H5).

- Values under secret-like key names (token, secret, password, authorization, api key, credential, ...) are replaced.
- Text that looks like a known credential (provider keys, whsec_, Bearer ..., GitHub tokens, private key blocks) is
  replaced inside any string, wherever it appears.
Used for: stored event payloads, saved workflow input, job and trace errors, stop reasons, relay logs.
Limit (documented in CLAIMS later): an opaque secret with no telling key name and no known shape cannot be recognised.
"""
import re

SECRET_KEY = re.compile(r"(token|secret|passw|authori[sz]ation|credential|(api|relay|access|private|signing|owner|"
                        r"secret)[_-]?key|^key$)", re.I)
SECRET_TEXT = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|whsec_[A-Za-z0-9+/=]{8,}|Bearer\s+[^\s\"']{8,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{20,}|nvapi-[A-Za-z0-9_-]{20,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$))")
MARK = "(redacted)"


def text(s):
    return SECRET_TEXT.sub(MARK, s) if isinstance(s, str) else s


def value(x, depth=0):
    if depth > 30:
        return MARK
    if isinstance(x, dict):
        return {text(k): (MARK if isinstance(k, str) and SECRET_KEY.search(k) and x[k] not in (None, "") else value(v, depth + 1))
                for k, v in x.items()}       # keys too: a key can itself carry credential-shaped text
    if isinstance(x, list):
        return [value(v, depth + 1) for v in x]
    return text(x)


def has_secret_text(s) -> bool:
    return bool(SECRET_TEXT.search(s or ""))


# G1 (26 Dec): values of the secrets this process holds, so an outgoing text that carries one is refused even when the
# secret has no known shape. Built once from the environment and the Codex login file; never logged or stored.
_KNOWN = None
_WINDOW = 16


def _secret_values():
    import json
    import os
    vals = {v for k, v in os.environ.items() if SECRET_KEY.search(k) and isinstance(v, str) and len(v) >= _WINDOW}
    home = os.environ.get("OPDESK_CODEX_HOME")
    if home:
        try:
            from . import paths          # the runtime's only file reader (fixture area refused)
            with paths.runtime_open(os.path.join(home, "auth.json"), encoding="utf-8") as f:
                stack = [json.load(f)]
        except (OSError, ValueError, PermissionError):
            stack = []
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, str) and len(x) >= 24:
                vals.add(x)
    return {v[i:i + _WINDOW] for v in vals for i in range(len(v) - _WINDOW + 1)}


def leaks(x, depth=0) -> bool:
    """True when any string in x looks like a credential or holds 16+ characters of a secret this process knows."""
    global _KNOWN
    if _KNOWN is None:
        _KNOWN = _secret_values()
    if depth > 30:
        return True
    if isinstance(x, dict):
        return any(leaks(k, depth + 1) or leaks(v, depth + 1) for k, v in x.items())
    if isinstance(x, (list, tuple)):
        return any(leaks(v, depth + 1) for v in x)
    if not isinstance(x, str):
        return False
    if has_secret_text(x):
        return True
    return any(x[i:i + _WINDOW] in _KNOWN for i in range(len(x) - _WINDOW + 1)) if _KNOWN else False


def reset_known():
    """Tests only: rebuild the known-secret set from the current environment."""
    global _KNOWN
    _KNOWN = None


def print_exc():
    """traceback.print_exc() with the text redacted first (third review H10): exception messages can carry
    credential-shaped text from a request."""
    import sys
    import traceback
    print(text(traceback.format_exc()), file=sys.stderr, flush=True)
