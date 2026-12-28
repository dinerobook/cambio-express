"""``api/Modules/StoreBook/SCENARIOS.md`` names a test for every case:
each must be there, and every test of the ready-made payment types must
be in the table."""
from __future__ import annotations

import re

from tests.Modules.Catalog.test_scenarios_table import (
    ROOT, missing_tests, rows_of, named_tests,
)

ROWS = rows_of("api/Modules/StoreBook/SCENARIOS.md")


def test_every_row_names_a_test_that_is_there() -> None:
    assert len(ROWS) > 25
    missing = missing_tests(ROWS)
    assert not missing, "\n".join(missing)


def test_every_ready_made_test_is_in_the_table() -> None:
    held = {name for row in ROWS for name in named_tests(row)}
    tests = {
        name for file in ("ready_made", "access")
        for name in re.findall(
            r"^def (test_\w+)",
            (ROOT / f"tests/Modules/StoreBook/test_payment_types_{file}.py")
            .read_text("utf-8"), re.M,
        )
    }
    assert tests <= held, sorted(tests - held)
