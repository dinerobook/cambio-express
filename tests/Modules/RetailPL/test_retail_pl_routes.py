"""The Retail P&L's routes: reading it, changing a figure that filled
itself, what is refused, and that nothing reaches another store. Who may
is ``test_expense_boxes.py``; what is typed, ``test_expenses.py``."""
from __future__ import annotations

import pytest

from api.Modules.RetailPL.Models import (
    RetailPLBankLine, RetailPLEntry, RetailPLFigure,
)
from tests._app import db, db_session
from tests._expenses import NOV, Page, new_shop
from tests.Modules.RetailPL.test_retail_pl import _day

URL = "/api/v2/retail-pl"


@pytest.fixture
def shop(client):
    return Page(client, new_shop())


def _put(shop, path, **body):
    return shop.client.put(f"{URL}/{path}", headers=shop.headers, json=body)


def _audited(action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return db.session.query(OperatorAuditLog).filter_by(action=action).count()


def test_a_figure_is_changed_and_goes_back(shop):
    with db_session():
        _day(shop.store_id, taxable_sales=100_000, closing_cash=100_000)
    rent = shop.name("Rent")
    shop.add(rent, 30_000)
    pl = shop.pl()
    assert pl["net_profit_cents"] == 70_000 and pl["cash_counted"]
    figure = {"month": "2026-11-15", "key": "taxable_sales", "amount_cents": 90_000}
    assert _put(shop, "figures", **figure).status_code == 200
    line = shop.pl()["sales"][0]
    assert (line["amount_cents"], line["auto_cents"]) == (90_000, 100_000)
    back = {**figure, "amount_cents": None}
    assert _put(shop, "figures", **back).status_code == 200
    assert shop.pl()["sales"][0]["auto_cents"] is None
    # What a person typed is changed where it was typed.
    for key in ("nothing", rent):
        assert _put(shop, "figures", **{**figure, "key": key}).status_code == 404
    assert _audited("retail_pl_figure") == 2


def test_nothing_is_typed_on_the_pl_any_more(shop):
    """Its old routes are gone (owner, 2026-12-30: never in the P&L)."""
    body = {"day": "2026-11-10", "slug": "goods", "amount_cents": 100}
    call = {"headers": shop.headers}
    for answer in (
        shop.client.get(f"{URL}/entries?{NOV}", **call),
        shop.client.post(f"{URL}/entries", json=body, **call),
        shop.client.put(f"{URL}/entries/1", json=body, **call),
        shop.client.delete(f"{URL}/entries/1", **call),
    ):
        assert answer.status_code in (404, 405)


def test_the_page_is_told_of_a_day_that_could_not_follow(shop):
    """An invoice paid from the register on a locked day, saved and paid
    as the Purchases page does."""
    with db_session():
        _day(shop.store_id, taxable_sales=100_000)
    client, call = shop.client, {"headers": shop.headers}
    assert client.post(
        "/api/v2/storebook/2026-11-10/lock", json={"locked": True}, **call,
    ).status_code == 200
    vendor = client.post(
        "/api/v2/catalog/vendors", json={"name": "Frio"}, **call).json()["vendor"]
    assert client.post("/api/v2/catalog/invoices", json={
        "vendor_id": vendor["id"], "invoice_number": "7",
        "invoice_date": "2026-11-09", "status": "paid", "paid_how": "cash",
        "paid_from_register": True, "paid_on": "2026-11-10",
        "lines": [{"description": "Ice", "quantity": 1, "unit_cost": 40}],
    }, **call).status_code == 201
    pl = shop.pl()
    assert (pl["cost_cents"], pl["net_profit_cents"]) == (4_000, 96_000)
    assert pl["checks"]["cash_days_differ"] == [{
        "day": "2026-11-10", "name": "", "gallons": 0, "amount_cents": 4_000,
    }]


def test_a_bank_category_is_left_out_and_counted_again(shop):
    for slug in (shop.name("Rent"), "lottery"):
        for counted in (False, True):
            assert _put(
                shop, f"bank-lines/{slug}", counted=counted).status_code == 200
    # A money services name, another store's, and no name at all.
    theirs = Page(shop.client, new_shop()).name("Theirs")
    for slug in ("pl_other_taxes", theirs, "nope"):
        assert _put(shop, f"bank-lines/{slug}", counted=False).status_code == 404
    assert _audited("retail_pl_bank_line") == 4


def test_dates_are_at_most_a_year(shop):
    assert shop.client.get(
        f"{URL}?from=2025-01-01&to=2026-12-31", headers=shop.headers,
    ).status_code == 422
    assert shop.client.get(URL, headers=shop.headers).status_code == 200


def test_a_purged_store_leaves_nothing_behind():
    from api.Modules.Billing.Services.retention import STORE_OWNED_MODELS
    for model in ("RetailPLEntry", "RetailPLBankLine", "RetailPLFigure",
                  "RetailExpenseCategory"):
        assert model in STORE_OWNED_MODELS


def test_the_migration_makes_the_models_tables():
    """Each table of the module as the revision makes it: the same
    columns and the same must-have ones."""
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = next(
        (Path(__file__).resolve().parents[3] / "alembic" / "versions")
        .glob("c4e7b2d9a6f3*.py"),
    )
    spec = importlib.util.spec_from_file_location("retail_pl_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE retail_purchase_invoice (id INTEGER)"))
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        module.upgrade()                    # running it again is harmless
        seen = sa.inspect(conn)
        for model in (RetailPLEntry, RetailPLBankLine, RetailPLFigure):
            made = {
                c["name"]: c["nullable"]
                for c in seen.get_columns(model.__tablename__)
            }
            assert made == {
                c.name: c.nullable for c in model.__table__.columns
                # later revisions: e4b9c7a1d3f6, d5a9c3e7b1f4, c7e1a5d9b3f6
                if c.name not in ("for_days", "auto_then_cents", "paid_by")
            }
        assert "paid_from_register" in {
            c["name"] for c in seen.get_columns("retail_purchase_invoice")
        }
        module.downgrade()
        assert sa.inspect(conn).get_table_names() == ["retail_purchase_invoice"]
