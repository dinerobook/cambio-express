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
    tests = {
        name for file in (
            "Catalog/test_invoice_scenarios", "Catalog/test_invoice_prices",
            "Catalog/test_store_use",
            "Catalog/test_bank_rows", "Catalog/test_bank_rows_random",
            "RetailPL/test_store_use",
        )
        for name in names_in(ROOT / f"tests/Modules/{file}.py")
    }
    assert tests <= held, sorted(tests - held)
