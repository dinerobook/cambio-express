"""d5a9c3e7b1f4: the days from before Cash purchases followed the vendors'
cash invoices say whose number they hold. No figure changes."""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "d5a9c3e7b1f4_cash_purchases_typed_note.py"
)
BOX = "paid_out_purchases"

BEFORE = (
    "CREATE TABLE retail_pl_figure (id INTEGER PRIMARY KEY, store_id INTEGER, "
    "amount_cents BIGINT)",
    "INSERT INTO retail_pl_figure VALUES (1, 7, 13000)",
    "CREATE TABLE retail_store_daily_entry (id INTEGER PRIMARY KEY, store_id "
    "INTEGER, entry_date DATE, paid_out_purchases_cents BIGINT, typed_zeros "
    "TEXT, locked_at DATETIME)",
    "INSERT INTO retail_store_daily_entry VALUES "
    "(1, 7, '2026-12-01', 5000, NULL, NULL), "              # typed
    "(2, 7, '2026-12-02', 5000, 'cards', '2026-12-03'), "   # typed, locked
    "(3, 7, '2026-12-03', 20000, NULL, NULL), "             # the register's
    "(4, 7, '2026-12-04', 21000, '', NULL), "               # over it
    f"(5, 7, '2026-12-05', 0, '{BOX}', NULL), "             # a typed 0
    "(6, 7, '2026-12-06', 0, NULL, NULL), "                 # empty
    "(7, 7, '2026-12-07', 12000, NULL, NULL), "             # the invoices'
    "(8, 8, '2026-12-07', 12000, NULL, NULL), "             # another store
    f"(9, 7, '2026-12-09', 700, 'cards,{BOX}', NULL)",      # said already
    "CREATE TABLE retail_store_daily_entry_original (id INTEGER PRIMARY KEY, "
    "entry_id INTEGER, field_key VARCHAR, amount_cents BIGINT)",
    "INSERT INTO retail_store_daily_entry_original VALUES "
    f"(1, 3, '{BOX}', 20000), (2, 4, '{BOX}', 20000), (3, 1, 'cards', 5000)",
    "CREATE TABLE retail_purchase_invoice (id INTEGER PRIMARY KEY, store_id "
    "INTEGER, invoice_date DATE, paid_on DATE, paid_from_register BOOLEAN, "
    "subtotal_cents BIGINT, tax_cents BIGINT, other_cents BIGINT)",
    "INSERT INTO retail_purchase_invoice VALUES "
    "(1, 7, '2026-12-01', '2026-12-07', 1, 9000, 1000, 0), "
    "(2, 7, '2026-12-07', NULL, 1, 1500, 0, 500), "
    "(3, 7, '2026-12-07', '2026-12-07', 0, 4000, 0, 0)",
)
NOTES = {
    1: BOX, 2: f"cards,{BOX}", 3: None, 4: BOX, 5: BOX, 6: None, 7: None,
    8: BOX, 9: f"cards,{BOX}",
}


def _module():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def conn():
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        yield connection


def _run(conn, step):
    module = _module()
    with Operations.context(MigrationContext.configure(conn)):
        getattr(module, step)()


def _days(conn):
    rows = conn.execute(sa.text(
        "SELECT id, paid_out_purchases_cents, typed_zeros FROM "
        "retail_store_daily_entry ORDER BY id")).all()
    return {r[0]: r[1] for r in rows}, {r[0]: r[2] or None for r in rows}


def test_a_number_somebody_typed_is_noted_and_nothing_moves(conn):
    for statement in BEFORE:
        conn.execute(sa.text(statement))
    held, _ = _days(conn)
    _run(conn, "upgrade")
    assert _days(conn) == (held, NOTES)
    assert conn.execute(sa.text(
        "SELECT amount_cents, auto_then_cents FROM retail_pl_figure",
    )).all() == [(13_000, None)]
    # Run again it does nothing, also to a day that is behind by now.
    conn.execute(sa.text(
        "UPDATE retail_store_daily_entry_original SET amount_cents = 1"))
    _run(conn, "upgrade")
    assert _days(conn) == (held, NOTES)
    _run(conn, "downgrade")
    assert "auto_then_cents" not in {
        c["name"] for c in sa.inspect(conn).get_columns("retail_pl_figure")}


def test_a_database_without_the_tables_is_left_alone(conn):
    _run(conn, "upgrade")
    _run(conn, "downgrade")
    assert sa.inspect(conn).get_table_names() == []


def test_the_note_is_the_one_the_page_reads():
    from api.Modules.StoreBook.Services.cash_purchases import LINE
    assert LINE == BOX == _module()._BOX
