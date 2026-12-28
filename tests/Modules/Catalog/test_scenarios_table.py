"""``api/Modules/Catalog/SCENARIOS.md`` names a test for every scenario:
each must be there, and every scenario test must be in the table."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
NAMED = re.compile(r"`([^`]+)`")
PAGE_TEST = re.compile(r"([A-Za-z]+): (.+)")


def rows_of(path: str) -> list[str]:
    """The table's rows; StoreBook's file uses these helpers too."""
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    head = next(i for i, line in enumerate(lines) if "| What happens" in line)
    return [
        line for line in lines[head + 1:]
        if line.startswith("| ") and "| What happens" not in line
    ]


ROWS = rows_of("api/Modules/Catalog/SCENARIOS.md")


def named_tests(row: str) -> list[str]:
    return NAMED.findall(row.rstrip("| ").rsplit("|", 1)[-1])


def _python_tests(folder: Path) -> set[str]:
    return {
        name for path in folder.rglob("test_*.py")
        for name in re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M)
    }


def missing_tests(rows: list[str]) -> list[str]:
    """What the rows name that is not there, and rows that name none."""
    ours = _python_tests(ROOT / "tests/Modules")
    pages = {
        path.name.split(".test.")[0]: path.read_text("utf-8")
        for path in (ROOT / "frontend/src").rglob("*.test.ts*")
    }
    missing = []
    for row in rows:
        named = named_tests(row)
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
    return missing


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 100
    missing = missing_tests(ROWS)
    assert not missing, "\n".join(missing)


def test_every_scenario_test_is_in_the_table() -> None:
    held = {name for row in ROWS for name in named_tests(row)}
    path = ROOT / "tests/Modules/Catalog/test_invoice_scenarios.py"
    tests = set(re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M))
    assert tests <= held, sorted(tests - held)
