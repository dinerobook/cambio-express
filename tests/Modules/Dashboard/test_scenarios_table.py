"""``api/Modules/Dashboard/SCENARIOS.md`` names a test for every case:
each must be there, and every test of the one Dashboard must be in the
table."""
from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/Dashboard/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 25
    assert not_there(ROWS) == []


def test_every_test_of_the_one_dashboard_is_in_the_table():
    held = {test for row in ROWS for test in named_by(row)}
    tests = names_in(ROOT / "tests/Modules/Dashboard/test_one_dashboard.py")
    assert tests <= held, sorted(tests - held)
