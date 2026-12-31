"""``api/Modules/TimeClock/SCENARIOS.md`` names a test for every case of
the punch page and of the one open shift: each must be there, and every
test of ``test_one_open_shift.py`` must be in the table."""
from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/TimeClock/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 26
    assert not_there(ROWS) == []


def test_every_test_of_the_open_shift_is_in_the_table():
    held = {test for row in ROWS for test in named_by(row)}
    ours = names_in(ROOT / "tests/Modules/TimeClock/test_one_open_shift.py")
    assert ours <= held, sorted(ours - held)
