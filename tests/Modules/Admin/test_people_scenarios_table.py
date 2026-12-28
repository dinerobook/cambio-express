"""``api/Modules/Admin/SCENARIOS.md`` names a test for every case of
"every person once": each must be there, and every test of
``test_people_once.py`` must be in the table."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TABLE = (ROOT / "api/Modules/Admin/SCENARIOS.md").read_text(encoding="utf-8")
ROWS = [
    line for line in TABLE.splitlines()
    if line.startswith("| ") and not line.startswith("| What happens")
]
OURS = set(re.findall(
    r"^def (test_\w+)",
    (ROOT / "tests/Modules/Admin/test_people_once.py").read_text("utf-8"),
    re.M,
))
PAGE_TEST = re.compile(r"([A-Za-z]+): (.+)")


def _tests_named(row: str) -> list[str]:
    return re.findall(r"`([^`]+)`", row.rstrip("| ").rsplit("|", 1)[-1])


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 45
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
                else name in OURS
            )
            if not there:
                missing.append(name)
    assert not missing, "\n".join(missing)


def test_every_test_of_a_case_is_in_the_table() -> None:
    held = {name for row in ROWS for name in _tests_named(row)}
    assert OURS <= held, sorted(OURS - held)
