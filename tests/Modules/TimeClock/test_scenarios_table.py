"""``api/Modules/TimeClock/SCENARIOS.md`` names a test for every case of
the punch page: each must be there."""
from tests._scenarios import ROOT, not_there, rows

ROWS = rows((ROOT / "api/Modules/TimeClock/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there():
    assert len(ROWS) >= 14
    assert not_there(ROWS) == []
