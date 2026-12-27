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
    "paid_from_register BOOLEAN, created_by INTEGER, created_at DATETIME)",
    "CREATE TABLE retail_purchase_invoice_line (id INTEGER PRIMARY KEY, "
    "store_id INTEGER, invoice_id INTEGER, item_id INTEGER, description "
    "VARCHAR, quantity FLOAT, buy_unit VARCHAR, is_return BOOLEAN, "
    "unit_cost_cents BIGINT, line_total_cents BIGINT, shelf_item_id INTEGER, "
    "shelf_units INTEGER)",
    "CREATE TABLE retail_price_book_item (id INTEGER PRIMARY KEY, "
    "case_size INTEGER, case_cost_cents INTEGER, case_discount_cents INTEGER)",
    "INSERT INTO retail_price_book_item VALUES (11, 24, 2600, 200), (12, NULL, NULL, NULL)",
    "CREATE TABLE retail_item_cost (id INTEGER PRIMARY KEY)",
    "INSERT INTO retail_item_cost VALUES (1)",
    "INSERT INTO tenancy_user VALUES (1, 'sam@x.com', 'Sam'), (2, 'ann@x.com', '')",
    # Adds up; typed total; freight; a credit with a discount; no date.
    "INSERT INTO retail_purchase_invoice VALUES "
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


def _module():
    spec = importlib.util.spec_from_file_location(PATH.stem, PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_old_invoice_is_verified_as_of_its_save(monkeypatch):
    from api.Modules.Catalog.Models import (
        ItemCost, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
    )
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
        conn.execute(sa.text(f"UPDATE {m.ITEM} SET case_size = 240 WHERE id = 11"))
        m.upgrade()             # a second run verifies nothing by itself
        assert conn.execute(sa.text(
            "SELECT typed_case_size, typed_case_cost_cents, typed_case_discount_cents, "
            f"typed_case_at IS NULL FROM {m.ITEM} ORDER BY id"
        )).all() == [(24, 2600, 200, 0), (None, None, None, 0)]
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
            f"shelf_item_id, shelf_units, new_code FROM {m.LINE} ORDER BY id")).all()
        assert [tuple(r) for r in lines] == [
            (1, "", 0, 1000, 11, 1, ""), (2, "", 0, 1000, 12, 10, ""),
            (3, "", 0, 1000, 11, 1, ""), (4, "", 1, 400, 11, 1, ""),
            (3, "Other charges", 0, 250, None, None, ""),
            (4, "Other charges", 1, 50, None, None, ""),
        ]
        # No cost of before is one that was only kept, or goes by another.
        assert conn.execute(sa.text(
            f"SELECT kept_from, kept_items, follows FROM {m.COST}"
        )).one() == (None, None, None)
        # The columns are the models' own.
        for table, model in (
            (m.INVOICE, PurchaseInvoice), (m.LINE, PurchaseInvoiceLine),
            (m.ITEM, PriceBookItem), (m.COST, ItemCost),
        ):
            made = {c["name"]: c for c in sa.inspect(conn).get_columns(table)}
            for column in m._new_columns()[table]:
                ours = model.__table__.columns[column.name]
                assert made[column.name]["nullable"] == ours.nullable, column.name
                assert str(column.type) == str(ours.type), column.name
        m.downgrade()
        assert "verified_at" not in {
            c["name"] for c in sa.inspect(conn).get_columns(m.INVOICE)}


def test_it_imports_no_application_code():
    assert "from api" not in PATH.read_text(encoding="utf-8")
