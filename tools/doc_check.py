"""Check a hand-written root document against the repository (M6-04).

    python -I tools/doc_check.py ARCHITECTURE.md [...]

A document passes when:
  - every repository path it cites (src/, tools/, tests/, evals/, registries/, evidence/, docs/, market/) exists;
  - every test name it cites (test_...) is defined in tests/ or evals/;
  - it stays within its page limit. The brief gives limits in pages; a page is counted here as at most 600 words and
    60 lines (a single-spaced A4 page of text), so that the limit can be checked by code.
Exit code 1 with the reasons when any document fails."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = {"ARCHITECTURE.md": 2, "AUTONOMY.md": 1}
WORDS_PER_PAGE, LINES_PER_PAGE = 600, 60
PATH = re.compile(r"(?<![\w/.-])((?:src|tools|tests|evals|registries|evidence|docs|market)/[\w@./-]*[\w/])")
TEST = re.compile(r"\b(test_\w+)\b(?!\.py)")      # a test name, not a test file name


def defined_tests():
    names = set()
    for base in ("tests", "evals"):
        for f in (ROOT / base).rglob("*.py"):
            names |= set(re.findall(r"^def (test_\w+)", f.read_text(), re.M))
    return names


def check(name, tests=None):
    text = (ROOT / name).read_text()
    tests = defined_tests() if tests is None else tests
    bad = []
    for p in sorted(set(PATH.findall(text))):
        p = p.split("::")[0].rstrip(".")
        target = ROOT / p
        if not (target.exists() or list(target.parent.glob(target.name + "*"))) and "<" not in p:
            bad.append(f"cites a path that does not exist: {p}")
    for t in sorted(set(TEST.findall(text))):
        if t not in tests and not t.endswith("_"):
            bad.append(f"cites a test that does not exist: {t}")
    pages = PAGES.get(name)
    if pages:
        words, lines = len(text.split()), len(text.splitlines())
        if words > pages * WORDS_PER_PAGE or lines > pages * LINES_PER_PAGE:
            bad.append(f"longer than {pages} page(s): {words} words, {lines} lines")
    return bad


if __name__ == "__main__":
    tests = defined_tests()
    failed = False
    for n in sys.argv[1:]:
        bad = check(n, tests)
        print(n, "ok" if not bad else bad)
        failed |= bool(bad)
    sys.exit(1 if failed else 0)
