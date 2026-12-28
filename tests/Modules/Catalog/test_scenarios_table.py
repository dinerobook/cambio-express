"""``api/Modules/Catalog/SCENARIOS.md`` names a test for every scenario:
each must be there, and every scenario test must be in the table."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = (ROOT / "api/Modules/Catalog/SCENARIOS.md").read_text(encoding="utf-8")
ROWS = [
    line for line in TABLE.splitlines()
    if line.startswith("| ") and not line.startswith("| What happens")
]
NAMED = re.compile(r"`([^`]+)`")
PAGE_TEST = re.compile(r"([A-Za-z]+): (.+)")


def _tests_named(row: str) -> list[str]:
    return NAMED.findall(row.rstrip("| ").rsplit("|", 1)[-1])


def _python_tests(folder: Path) -> set[str]:
    return {
        name for path in folder.rglob("test_*.py")
        for name in re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M)
    }


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 100
    ours = _python_tests(ROOT / "tests/Modules")
    pages = {
        path.name.split(".test.")[0]: path.read_text("utf-8")
        for path in (ROOT / "frontend/src").rglob("*.test.ts*")
    }
    missing = []
    for row in ROWS:
        named = _tests_named(row)
        if not named:
            missing.append(f"no test: {row}")
        for name in named:
            page = PAGE_TEST.fullmatch(name)
            there = (
                f'"{page[2]}"' in pages.get(page[1], "") if page
                else name in ours
            )
            if not there:
                missing.append(name)
    assert not missing, "\n".join(missing)


def test_every_scenario_test_is_in_the_table() -> None:
    held = {name for row in ROWS for name in _tests_named(row)}
    path = ROOT / "tests/Modules/Catalog/test_invoice_scenarios.py"
    tests = set(re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M))
    assert tests <= held, sorted(tests - held)
