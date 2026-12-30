"""``api/Modules/StoreBook/SCENARIOS.md`` names a test for every case:
each must be there, and every test of the ready-made payment types and
of the custom fields and of Cash purchases must be in a table."""
from __future__ import annotations

from tests._scenarios import ROOT, named_by, names_in, not_there, rows

ROWS = rows((ROOT / "api/Modules/StoreBook/SCENARIOS.md").read_text(encoding="utf-8"))


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 70
    missing = not_there(ROWS)
    assert not missing, "\n".join(missing)


def test_every_test_of_a_case_is_in_a_table() -> None:
    held = {name for row in ROWS for name in named_by(row)}
    tests = {
        name for file in (
            "payment_types_ready_made", "payment_types_access", "cash_purchases", "custom_fields",
        )
        for name in names_in(ROOT / f"tests/Modules/StoreBook/test_{file}.py")
    }
    assert tests <= held, sorted(tests - held)
