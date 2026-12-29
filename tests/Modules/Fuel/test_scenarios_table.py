"""``api/Modules/Fuel/SCENARIOS.md`` names a test for every case: each
must be there, and every test of the switch and of the boxes must be in
the table."""
import re
from pathlib import Path

import pytest

from tests.Modules.Catalog.test_scenarios_table import (
    ROOT, missing_tests, named_tests, rows_of,
)

ROWS = rows_of("api/Modules/Fuel/SCENARIOS.md")


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 34
    assert missing_tests(ROWS) == []


@pytest.mark.parametrize("name", ["test_fuel_switch.py", "test_fuel_boxes.py"])
def test_every_test_of_the_file_is_in_the_table(name):
    named = {test for row in ROWS for test in named_tests(row)}
    text = Path(ROOT / "tests/Modules/Fuel" / name).read_text("utf-8")
    assert set(re.findall(r"^def (test_\w+)", text, re.M)) <= named
