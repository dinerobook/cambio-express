"""``api/Modules/RetailPL/SCENARIOS.md`` names a test for every case:
each must be there."""
from tests._scenarios import ROOT, not_there, rows

ROWS = rows((ROOT / "api/Modules/RetailPL/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 90
    assert not_there(ROWS) == []
