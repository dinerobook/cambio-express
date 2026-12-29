"""``api/Modules/Admin/SCENARIOS.md`` names a test for every case of
"every person once": each must be there, and every test of
``test_people_once.py`` must be in the table."""
from __future__ import annotations

from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/Admin/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 45
    missing = not_there(ROWS)
    assert not missing, "\n".join(missing)


def test_every_test_of_a_case_is_in_the_table() -> None:
    held = {name for row in ROWS for name in named_by(row)}
    ours = names_in(ROOT / "tests/Modules/Admin/test_people_once.py")
    assert ours <= held, sorted(ours - held)
