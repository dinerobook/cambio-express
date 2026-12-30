"""The Retail P&L's routes: who may read and change it, what is refused,
and that nothing reaches another store."""
from __future__ import annotations

import pytest

from api.Modules.RetailPL.Models import RetailPLEntry, RetailPLFigure
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client
from tests.Modules.RetailPL.test_retail_pl import D, RENT, _day, _store, _typed

URL = "/api/v2/retail-pl"
NOV = "from=2026-11-01&to=2026-11-30"
BODY = {"day": "2026-11-10", "slug": RENT, "amount_cents": 20_000, "note": " a  b "}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _audited(action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return db.session.query(OperatorAuditLog).filter_by(action=action).count()


def test_a_typed_amount_from_adding_to_deleting(client, admin, test_store_id):
    with db_session():
        _day(test_store_id, taxable_sales=100_000, closing_cash=100_000)
    assert client.post(f"{URL}/entries", headers=admin, json=BODY).status_code == 201
    listed = client.get(f"{URL}/entries?{NOV}", headers=admin).json()
    row = listed["rows"][0]
    assert (row["slug"], row["amount_cents"], row["note"]) == (RENT, 20_000, "a b")
    slugs = [o["slug"] for o in listed["options"]]
    assert slugs[:3] == ["goods", "fuel", "lottery"] and RENT in slugs
    assert len(slugs) == len(set(slugs))

    changed = client.put(
        f"{URL}/entries/{row['id']}", headers=admin,
        json={**BODY, "amount_cents": 30_000},
    )
    assert changed.status_code == 200
    pl = client.get(f"{URL}?{NOV}", headers=admin).json()
    assert pl["net_profit_cents"] == 70_000 and pl["cash_counted"]

    # The line a person typed is not an automatic one to change.
    figure = {"month": "2026-11-15", "key": "taxable_sales", "amount_cents": 90_000}
    assert client.put(f"{URL}/figures", headers=admin, json=figure).status_code == 200
    line = client.get(f"{URL}?{NOV}", headers=admin).json()["sales"][0]
    assert (line["amount_cents"], line["auto_cents"]) == (90_000, 100_000)
    back = {**figure, "amount_cents": None}
    assert client.put(f"{URL}/figures", headers=admin, json=back).status_code == 200
    assert client.put(
        f"{URL}/figures", headers=admin, json={**figure, "key": "nothing"},
    ).status_code == 404

    url = f"{URL}/entries/{row['id']}"
    assert client.delete(url, headers=admin).status_code == 403
    give_admin_boxes(test_store_id, "retail_pl.delete")
    assert client.delete(url, headers=admin).status_code == 200
    assert client.get(f"{URL}/entries?{NOV}", headers=admin).json()["rows"] == []
    assert _audited("retail_pl_entry_save") == 2
    assert _audited("retail_pl_entry_delete") == 1
    assert _audited("retail_pl_figure") == 2


def test_the_page_is_told_of_a_day_that_could_not_follow(client, admin, test_store_id):
    """An invoice paid from the register on a locked day, saved and paid
    as the Purchases page does."""
    with db_session():
        _day(test_store_id, taxable_sales=100_000)
    call = {"headers": admin}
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
    pl = client.get(f"{URL}?{NOV}", **call).json()
    assert (pl["cost_cents"], pl["net_profit_cents"]) == (4_000, 96_000)
    assert pl["checks"]["cash_days_differ"] == [{
        "day": "2026-11-10", "name": "", "gallons": 0, "amount_cents": 4_000,
    }]


def test_a_name_the_store_does_not_have_is_made_once(client, admin):
    """A new store has no Rent and no Payroll: typing one makes it."""
    from api.Modules.Monthly.Models import MonthlyPLCategory
    for name in ("Payroll", " payroll "):
        assert client.post(f"{URL}/entries", headers=admin, json={
            **BODY, "slug": "new_expense", "new_name": name,
        }).status_code == 201
    with db_session():
        made = db.session.query(MonthlyPLCategory).filter_by(name="Payroll").all()
        assert [c.section for c in made] == ["expense"]
    pl = client.get(f"{URL}?{NOV}", headers=admin).json()
    assert [(x["name"], x["amount_cents"]) for x in pl["expenses"]] == [
        ("Payroll", 40_000),
    ]
    assert _audited("monthly_category_create") == 1


@pytest.mark.parametrize("change", [
    {"new_name": "  "}, {"new_name": "Payroll", "amount_cents": 0},
    {"new_name": "x" * 61},
])
def test_a_refused_amount_makes_no_new_name(client, admin, change):
    from api.Modules.Monthly.Models import MonthlyPLCategory
    assert client.post(f"{URL}/entries", headers=admin, json={
        **BODY, "slug": "new_income", **change,
    }).status_code == 422
    with db_session():
        assert db.session.query(MonthlyPLCategory).count() == 0


def test_a_bank_category_is_left_out_and_counted_again(client, admin):
    for slug in (RENT, "lottery"):
        for counted in (False, True):
            assert client.put(
                f"{URL}/bank-lines/{slug}", headers=admin, json={"counted": counted},
            ).status_code == 200
    assert client.put(
        f"{URL}/bank-lines/nope", headers=admin, json={"counted": False},
    ).status_code == 404
    assert _audited("retail_pl_bank_line") == 4


@pytest.mark.parametrize("change", [
    {"amount_cents": 0}, {"amount_cents": -5}, {"amount_cents": 10**13}, {"slug": "nope"},
    {"day": "2026-13-01"}, {"note": "x" * 201}, {"amount_cents": "NaN"},
])
def test_a_bad_amount_is_refused(client, admin, change):
    assert client.post(
        f"{URL}/entries", headers=admin, json={**BODY, **change},
    ).status_code == 422


def test_dates_are_at_most_a_year(client, admin):
    assert client.get(
        f"{URL}?from=2025-01-01&to=2026-12-31", headers=admin,
    ).status_code == 422
    assert client.get(URL, headers=admin).status_code == 200


def test_another_stores_amount_is_not_found(client, admin, test_store_id):
    give_admin_boxes(test_store_id, "retail_pl.delete")
    with db_session():
        other = _store("pl-other-store")
        entry_id = _typed(other, RENT, 5_000, D).id
    for call in (
        client.put(f"{URL}/entries/{entry_id}", headers=admin, json=BODY),
        client.delete(f"{URL}/entries/{entry_id}", headers=admin),
    ):
        assert call.status_code == 404
    with db_session():
        assert db.session.get(RetailPLEntry, entry_id).amount_cents == 5_000


@pytest.mark.parametrize("may_read, may_change", [
    (False, False), (True, False), (True, True),
])
def test_the_pl_box_decides(test_store_id, may_read, may_change):
    c, jwt = make_employee_client(test_store_id, permissions={
        "monthly": {"read": may_read, "update": may_change},
    })
    h = _h(jwt)
    assert c.get(URL, headers=h).status_code == (200 if may_read else 403)
    assert c.get(f"{URL}/entries", headers=h).status_code == (200 if may_read else 403)
    wrote = c.post(f"{URL}/entries", headers=h, json=BODY)
    assert wrote.status_code == (201 if may_change else 403)
    for path, body in (
        ("figures", {"month": "2026-11-01", "key": RENT, "amount_cents": None}),
        (f"bank-lines/{RENT}", {"counted": True}),
    ):
        put = c.put(f"{URL}/{path}", headers=h, json=body)
        assert put.status_code == (200 if may_change else 403)


def test_a_purged_store_leaves_nothing_behind():
    from api.Modules.Billing.Services.retention import STORE_OWNED_MODELS
    for model in ("RetailPLEntry", "RetailPLBankLine", "RetailPLFigure"):
        assert model in STORE_OWNED_MODELS


def test_the_migration_makes_the_models_tables():
    """Each table of the module as the revision makes it: the same
    columns and the same must-have ones."""
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from api.Modules.RetailPL.Models import RetailPLBankLine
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
                # later revisions: e4b9c7a1d3f6, d5a9c3e7b1f4
                if c.name not in ("for_days", "auto_then_cents")
            }
        assert "paid_from_register" in {
            c["name"] for c in seen.get_columns("retail_purchase_invoice")
        }
        module.downgrade()
        assert sa.inspect(conn).get_table_names() == ["retail_purchase_invoice"]
