"""No Python file names the library through `src.`: ruff's TID251 ban (pyproject.toml) sees only
import statements, so it misses the dotted path written as a string. Under pytest that string
still resolves, to a second copy of the module, so `monkeypatch.setattr("<src path>.get_status",
...)` patches a copy the code under test never calls, and the test runs against the live service
while CI stays green. See AGENTS.md, "Library"."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

# The backslash in this file's own copy of the pattern keeps it from matching itself.
SRC_PREFIX = re.compile(r"\bsrc\.babel_validation\b")


def python_files():
    for top in ("src", "tests"):
        for path in sorted((REPO_ROOT / top).rglob("*.py")):
            if "__pycache__" not in path.parts:
                yield path


def test_scan_finds_files():
    # Guards against a moved REPO_ROOT turning this into a check of nothing.
    assert any(p.name == "service_checks.py" for p in python_files())


def test_no_src_prefixed_module_paths():
    offenders = [
        f"{path.relative_to(REPO_ROOT)}:{lineno}: {line.strip()!r}"
        for path in python_files()
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        )
        if SRC_PREFIX.search(line)
    ]
    assert (
        not offenders
    ), "Name the module babel_validation, not with a src. prefix:\n" + "\n".join(
        offenders
    )
