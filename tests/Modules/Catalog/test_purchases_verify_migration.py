"""a4f7c2e9d1b6: the invoices there were count as before."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

PATH = (
    Path(__file__).resolve().parents[3] / "alembic" / "versions"
    / "a4f7c2e9d1b6_purchases_verify.py"
)

BEFORE = (
    "CREATE TABLE tenancy_user (id INTEGER, username VARCHAR, full_name VARCHAR)",
    "CREATE TABLE retail_purchase_invoice (id INTEGER PRIMARY KEY, store_id "
    "INTEGER, subtotal_cents BIGINT, tax_cents BIGINT, other_cents BIGINT, "
    "paid_from_register BOOLEAN, created_by INTEGER, created_at DATETIME, "
    "invoice_date DATE DEFAULT '2026-12-01')",
    "CREATE TABLE retail_item_cost (id INTEGER PRIMARY KEY, from_date DATE, "
    "invoice_id INTEGER)",
    # An invoice's own day, the day it was saved, one a person typed.
    "INSERT INTO retail_item_cost VALUES (1, '2026-12-01', 1), "
    "(2, '2026-12-05', 1), (3, '2026-11-30', 2), (4, '2026-12-09', NULL)",
    "CREATE TABLE retail_purchase_invoice_line (id INTEGER PRIMARY KEY, "
    "store_id INTEGER, invoice_id INTEGER, item_id INTEGER, description "
    "VARCHAR, quantity FLOAT, buy_unit VARCHAR, is_return BOOLEAN, "
    "unit_cost_cents BIGINT, line_total_cents BIGINT, shelf_item_id INTEGER, "
    "shelf_units INTEGER)",
    "INSERT INTO tenancy_user VALUES (1, 'sam@x.com', 'Sam'), (2, 'ann@x.com', '')",
    # Adds up; typed total; freight; a credit with a discount; no date.
    "INSERT INTO retail_purchase_invoice (id, store_id, subtotal_cents, "
    "tax_cents, other_cents, paid_from_register, created_by, created_at) VALUES "
    "(1, 7, 1000, 80, 0, 0, 1, '2026-12-01 10:00:00.000000'), "
    "(2, 7, 1500, 0, 0, 1, 2, '2026-12-02 10:00:00.000000'), "
    "(3, 7, 1000, 0, 250, 0, 9, '2026-12-03 10:00:00.000000'), "
    "(4, 7, -400, 0, -50, 0, NULL, '2026-12-04 10:00:00.000000'), "
    "(5, 7, 0, 0, 0, 0, NULL, NULL)",
    "INSERT INTO retail_purchase_invoice_line VALUES "
    "(1, 7, 1, 11, '', 1, 'each', 0, 1000, 1000, NULL, NULL), "
    "(2, 7, 2, 11, '', 1, 'each', 0, 1000, 1000, 12, 10), "
    "(3, 7, 3, 11, '', 1, 'each', 0, 1000, 1000, NULL, NULL), "
    "(4, 7, 4, 11, '', 1, 'each', 1, 400, 400, NULL, NULL)",
)

# What the stock was worked out of: each count and its day, each line and
# the day of its invoice.
STOCK = (
    "CREATE TABLE retail_purchase_invoice (id INTEGER PRIMARY KEY, store_id "
    "INTEGER, invoice_date DATE, subtotal_cents BIGINT, tax_cents BIGINT, "
    "other_cents BIGINT, paid_from_register BOOLEAN, created_at DATETIME)",
    "CREATE TABLE retail_purchase_invoice_line (id INTEGER PRIMARY KEY, "
    "store_id INTEGER, invoice_id INTEGER, item_id INTEGER, description "
    "VARCHAR, quantity FLOAT, buy_unit VARCHAR, units_per_case INTEGER, "
    "is_return BOOLEAN, unit_cost_cents BIGINT, line_total_cents BIGINT, "
    "shelf_item_id INTEGER, shelf_units INTEGER, came_after_count_at DATETIME)",
    "CREATE TABLE retail_item_count (id INTEGER PRIMARY KEY, store_id INTEGER, "
    "item_id INTEGER, quantity FLOAT, counted_at DATETIME, counted_on DATE)",
    "INSERT INTO retail_purchase_invoice VALUES "
    "(1, 7, '2026-12-01', 0, 0, 0, 0, '2026-12-01 10:00:00.000000'), "
    "(2, 7, '2026-12-05', 0, 0, 0, 0, '2026-12-05 10:00:00.000000'), "
    "(3, 7, '2026-12-09', 0, 0, 0, 0, '2026-12-09 10:00:00.000000'), "
    "(4, 8, '2026-12-09', 0, 0, 0, 0, '2026-12-09 10:00:00.000000')",
    "INSERT INTO retail_item_count VALUES "
    # Counted twice: only the newest goes on. Counted at noon on the 5th.
    "(1, 7, 11, 50, '2026-11-01 12:00:00.000000', '2026-11-01'), "
    "(2, 7, 11, 60, '2026-12-05 12:00:00.000000', '2026-12-05'), "
    "(3, 7, 12, 5, '2026-12-01 12:00:00.000000', '2026-12-01'), "
    "(4, 7, 13, 5, '2026-12-20 12:00:00.000000', '2026-12-20')",
    "INSERT INTO retail_purchase_invoice_line VALUES "
    "(1, 7, 1, 11, '', 9, 'each', NULL, 0, 0, 0, 11, 1, NULL), "
    # The day of the count: before it, after it, after an older count.
    "(2, 7, 2, 11, '', 1, 'each', NULL, 0, 0, 0, 11, 1, NULL), "
    "(3, 7, 2, 11, '', 2, 'each', NULL, 0, 0, 0, 11, 1, '2026-12-05 13:00:00.000000'), "
    "(4, 7, 2, 11, '', 4, 'each', NULL, 0, 0, 0, 11, 1, '2026-12-05 11:00:00.000000'), "
    # Later: two cases of 24, one sent back, a carton of 10 of item 12.
    "(5, 7, 3, 11, '', 2, 'case', 24, 0, 0, 0, NULL, NULL, NULL), "
    "(6, 7, 3, 11, '', 1, 'each', 24, 1, 0, 0, 11, 1, NULL), "
    "(7, 7, 3, 99, '', 3, 'each', NULL, 0, 0, 0, 12, 10, NULL), "
    "(8, 7, 3, 13, '', 6, 'each', NULL, 0, 0, 0, 13, 1, NULL), "
    "(9, 7, 3, NULL, 'Fee', 1, 'each', NULL, 0, 0, 0, NULL, NULL, NULL), "
    # Another store's.
    "(10, 8, 4, 11, '', 100, 'each', NULL, 0, 0, 0, 11, 1, NULL)",
)


def _module():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_old_invoice_is_verified_as_of_its_save(monkeypatch):
    from api.Modules.Catalog.Models import PurchaseInvoice, PurchaseInvoiceLine
    m = _module()
    with sa.create_engine("sqlite://").begin() as conn:
        for sql in BEFORE:
            conn.execute(sa.text(sql))
        totals = "SELECT id, subtotal_cents + tax_cents + other_cents FROM " + m.INVOICE
        was = conn.execute(sa.text(totals)).all()
        monkeypatch.setattr(m, "op", Operations(MigrationContext.configure(conn)))
        m.upgrade()
        conn.execute(sa.text(
            f"UPDATE {m.INVOICE} SET verified_at = NULL WHERE id = 1"))
        m.upgrade()             # a second run verifies nothing by itself
        assert conn.execute(sa.text(totals)).all() == was
        rows = conn.execute(sa.text(
            "SELECT id, subtotal_cents, other_cents, total_typed, paid_how, "
            f"created_by_name, first_verified_at, verified_at FROM {m.INVOICE}")).all()
        assert [tuple(r[1:7]) for r in rows] == [
            (1000, 0, 0, "", "Sam", "2026-12-01 10:00:00.000000"),
            (1500, 0, 1, "cash", "ann@x.com", "2026-12-02 10:00:00.000000"),
            (1250, 0, 0, "", "", "2026-12-03 10:00:00.000000"),
            (-450, 0, 0, "", "", "2026-12-04 10:00:00.000000"),
            (0, 0, 0, "", "", None),
        ]
        assert rows[0].verified_at is None
        assert all(r.verified_at for r in rows[1:])
        lines = conn.execute(sa.text(
            "SELECT invoice_id, description, is_return, line_total_cents, "
            f"shelf_item_id, new_code FROM {m.LINE} ORDER BY id")).all()
        assert [tuple(r) for r in lines] == [
            (1, "", 0, 1000, 11, ""), (2, "", 0, 1000, 12, ""),
            (3, "", 0, 1000, 11, ""), (4, "", 1, 400, 11, ""),
            (3, "Other charges", 0, 250, None, ""),
            (4, "Other charges", 1, 50, None, ""),
        ]
        # Said from its own day on, by the invoice; the rest is the store's.
        assert [tuple(r) for r in conn.execute(sa.text(
            f"SELECT id, invoice_id FROM {m.COST} ORDER BY id"))] == [
                (1, 1), (2, None), (3, 2), (4, None)]
        # Its index too, once.
        assert [
            i["column_names"] for i in sa.inspect(conn).get_indexes(m.INVOICE)
            if i["name"] == m.BY_DATE
        ] == [["store_id", "invoice_date", "id"]]
        assert m.BY_DATE in {i.name for i in PurchaseInvoice.__table__.indexes}
        # The columns are the models' own.
        for table, model in (
            (m.INVOICE, PurchaseInvoice), (m.LINE, PurchaseInvoiceLine),
        ):
            made = {c["name"]: c for c in sa.inspect(conn).get_columns(table)}
            for column in m._new_columns()[table]:
                ours = model.__table__.columns[column.name]
                assert made[column.name]["nullable"] == ours.nullable, column.name
                assert str(column.type) == str(ours.type), column.name
        m.downgrade()
        assert "verified_at" not in {
            c["name"] for c in sa.inspect(conn).get_columns(m.INVOICE)}


def test_what_came_since_a_count_is_written_on_it(monkeypatch):
    """No shelf moves: on hand is what it was before."""
    from api.Modules.Catalog.Models import ItemCount
    m = _module()
    with sa.create_engine("sqlite://").begin() as conn:
        for sql in STOCK:
            conn.execute(sa.text(sql))
        monkeypatch.setattr(m, "op", Operations(MigrationContext.configure(conn)))
        monkeypatch.setattr(m, "USER", "nobody")
        rows = f"SELECT id, received FROM {m.COUNT} ORDER BY id"
        m.upgrade()
        assert [tuple(r) for r in conn.execute(sa.text(rows))] == [
            (1, 0), (2, 2 + 48 - 1), (3, 30), (4, 0)]
        conn.execute(sa.text(f"UPDATE {m.COUNT} SET received = 7 WHERE id = 2"))
        m.upgrade()             # a second run writes over nothing
        assert conn.execute(sa.text(
            f"SELECT received FROM {m.COUNT} WHERE id = 2")).scalar() == 7
        [made] = [c for c in sa.inspect(conn).get_columns(m.COUNT)
                  if c["name"] == "received"]
        ours = ItemCount.__table__.columns["received"]
        assert (made["nullable"], str(made["type"])) == (ours.nullable, str(ours.type))
        m.downgrade()
        assert "received" not in {
            c["name"] for c in sa.inspect(conn).get_columns(m.COUNT)}


def test_it_imports_no_application_code():
    assert "from api" not in PATH.read_text(encoding="utf-8")
