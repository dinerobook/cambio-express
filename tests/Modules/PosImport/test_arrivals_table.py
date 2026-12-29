"""The table "A transaction that comes in" in
``api/Modules/PosImport/SCENARIOS.md`` names a test for every case: each
must be there, and every test of ``test_arrivals.py`` must be in it."""
from __future__ import annotations

from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows(
    (ROOT / "api/Modules/PosImport/SCENARIOS.md").read_text(encoding="utf-8")
    .split("# A transaction that comes in", 1)[1],
)


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 25
    missing = not_there(ROWS)
    assert not missing, "\n".join(missing)


def test_every_test_is_in_the_table() -> None:
    held = {name for row in ROWS for name in named_by(row)}
    tests = names_in(ROOT / "tests/Modules/PosImport/test_arrivals.py")
    assert tests <= held, sorted(tests - held)
