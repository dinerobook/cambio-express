"""A module's ``SCENARIOS.md`` names a test for every row of its tables;
this reads them, so a test can say which names are not there."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMED = re.compile(r"`([^`]+)`")
PAGE_TEST = re.compile(r"([A-Za-z.]+): (.+)")


def rows(table: str) -> list[str]:
    """The rows of the tables in ``table`` that list cases: the ones
    with "What happens" in their head, which is left out."""
    found: list[str] = []
    before, cases = "", False
    for line in table.splitlines():
        if line.startswith("|") and not before.startswith("|"):
            cases = "| What happens" in line
        elif cases and line.startswith("| "):
            found.append(line)
        before = line
    return found


def named_by(row: str) -> list[str]:
    """What a row's last column names: ``test_x``, or ``Page: words`` for
    a test of the SPA."""
    return NAMED.findall(row.rstrip("| ").rsplit("|", 1)[-1])


def names_in(path: Path) -> set[str]:
    return set(re.findall(r"^def (test_\w+)", path.read_text("utf-8"), re.M))


def not_there(table_rows: list[str]) -> list[str]:
    """The tests ``table_rows`` name that do not exist, and the rows
    that name none."""
    ours = {
        name for folder in ("tests/Modules", "tests/smoke")
        for path in (ROOT / folder).rglob("test_*.py")
        for name in names_in(path)
    }
    pages = {
        path.name.split(".test.")[0]: path.read_text("utf-8")
        for path in (ROOT / "frontend/src").rglob("*.test.ts*")
    }
    missing = []
    for row in table_rows:
        named = named_by(row)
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
