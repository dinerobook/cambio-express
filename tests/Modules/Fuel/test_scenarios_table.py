"""``api/Modules/Fuel/SCENARIOS.md`` names a test for every case: each
must be there, and every test of the switch must be in the table."""
import re
from pathlib import Path

from tests.Modules.Catalog.test_scenarios_table import (
    ROOT, missing_tests, named_tests, rows_of,
)

ROWS = rows_of("api/Modules/Fuel/SCENARIOS.md")


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 15
    assert missing_tests(ROWS) == []


def test_every_test_of_the_switch_is_in_the_table():
    named = {name for row in ROWS for name in named_tests(row)}
    text = Path(ROOT / "tests/Modules/Fuel/test_fuel_switch.py").read_text("utf-8")
    assert set(re.findall(r"^def (test_\w+)", text, re.M)) <= named
