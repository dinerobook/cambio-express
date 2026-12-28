"""``api/Modules/Catalog/SCENARIOS.md`` names a test for every scenario:
each must be there, and every scenario test must be in the table."""
from __future__ import annotations

from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/Catalog/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 100
    missing = not_there(ROWS)
    assert not missing, "\n".join(missing)


def test_every_scenario_test_is_in_the_table() -> None:
    held = {name for row in ROWS for name in named_by(row)}
    tests = names_in(ROOT / "tests/Modules/Catalog/test_invoice_scenarios.py")
    assert tests <= held, sorted(tests - held)
