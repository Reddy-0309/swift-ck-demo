"""The threat model and the tests cannot drift apart."""

from __future__ import annotations

import re
from pathlib import Path

from tests.security.threats import THREATS, ids

ROOT = Path(__file__).parents[2]


def test_each_threat_has_a_test_that_exists() -> None:
    model = (ROOT.parent / "docs/SECURITY.md").read_text()
    listed = re.findall(r"^\| (T\d+) \|", model, re.MULTILINE)
    assert listed == list(THREATS)
    for test in ids():
        path, _, name = test.partition("::")
        code = (ROOT / path).read_text()
        found = re.search(rf"((?:^@.*\n)*)^def {name}\(", code, re.MULTILINE)
        assert found, test
        assert "skip" not in found[1] and "xfail" not in found[1], test


def test_the_pipeline_scans_what_is_shipped() -> None:
    ci = (ROOT.parent / ".github/workflows/ci.yml").read_text()
    for step in ("gitleaks", "pip-audit", "npm audit", "grype", "test ! -e app/seed"):
        assert step in ci
    assert "continue-on-error" not in ci
