"""``api/Modules/Fuel/SCENARIOS.md`` names a test for every case: each
must be there, and every test of the switch, of the boxes and of the
ready-made grades must be in the table."""
import pytest

from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/Fuel/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 67
    assert not_there(ROWS) == []


@pytest.mark.parametrize("name", [
    "test_fuel_switch.py", "test_fuel_boxes.py", "test_ready_grades.py",
])
def test_every_test_of_the_file_is_in_the_table(name):
    held = {test for row in ROWS for test in named_by(row)}
    tests = names_in(ROOT / "tests/Modules/Fuel" / name)
    assert tests <= held, sorted(tests - held)
