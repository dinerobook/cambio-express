"""The Daily book's Expenses tab (owner, 2026-12-30): an expense is typed
there and reaches the Retail P&L by itself.

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event

from api.Core.Clock import utc_now
from api.Modules.RetailPL.Models import RetailPLEntry
from api.Modules.StoreBook.Services import set_cents
from tests._app import db, db_session
from tests._expenses import NAMES, Page, lines, new_shop, why
from tests.conftest import make_employee_client
from tests.Modules.RetailPL.test_retail_pl import (
    _bank, _change, _day, _fuel_invoice, _grades,
)

STOREBOOK = "/api/v2/storebook"
DEC = "from=2026-12-01&to=2026-12-31"


@pytest.fixture
def shop(client) -> Page:
    return Page(client, new_shop())


def _audited(store_id, action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [
            row.summary for row in db.session.query(OperatorAuditLog)
            .filter_by(store_id=store_id, action=action)
            .order_by(OperatorAuditLog.id)
        ]


# ── Adding, changing and deleting ────────────────────────────


def test_an_expense_is_on_the_tab_and_on_the_pl(shop):
    """The rent on the 5th: in the month's list and on the P&L, and the
    day's own sheet is what it was."""
    with db_session():
        _day(shop.store_id, date(2026, 11, 5), taxable_sales=500_000,
             closing_cash=490_000)
    day = f"{STOREBOOK}/2026-11-05"
    before = shop.client.get(day, headers=shop.headers).json()
    rent = shop.name("Rent")
    assert shop.add(rent, 120_000, note=" for  November ").status_code == 201

    (row,) = shop.rows()
    assert (row["name"], row["section"], row["day"]) == ("Rent", "expense", "2026-11-05")
    assert (row["amount_cents"], row["paid_by"], row["note"]) == (
        120_000, "check", "for November")
    assert shop.rows("2026-12") == []
    pl = shop.pl()
    assert lines(pl, "expenses") == {("typed", "Rent"): 120_000}
    assert pl["cash_over_short_cents"] == -10_000
    assert pl["net_profit_cents"] == 500_000 - 120_000 - 10_000
    assert shop.client.get(day, headers=shop.headers).json() == before
    assert _audited(shop.store_id, "expense_save") == [
        "Added: Rent, 2026-11-05, $1,200.00, check",
    ]


def test_other_income_is_a_list_of_its_own(shop):
    atm = shop.name("ATM commission", "income")
    assert shop.add(atm, 8_000, section="income", paid_by="bank").status_code == 201
    (row,) = shop.rows()
    assert row["section"] == "income"
    pl = shop.pl()
    assert lines(pl, "other_income") == {("typed", "ATM commission"): 8_000}
    assert pl["expenses"] == [] and pl["net_profit_cents"] == 8_000


@pytest.mark.parametrize("said, words", [
    ({"slug": ""}, "Pick what the money was for."),
    ({"slug": "", "section": "income"}, "Pick where the money came from."),
    ({"slug": "rec_999999"}, "Pick what the money was for."),
    ({"slug": "pl_money_order_rent"}, "Pick what the money was for."),
    ({"paid_by": None}, "Pick how it was paid."),
    ({"paid_by": "register"}, None),
    ({"amount_cents": 0}, "Type an amount above zero."),
    ({"amount_cents": -5}, "Type an amount above zero."),
    ({"amount_cents": 10**13}, "That amount is too large."),
    ({"amount_cents": "abc"}, None),
    ({"amount_cents": "NaN"}, None),
    ({"day": "2026-13-01"}, None),
    ({"section": "both"}, None),
    ({"note": "x" * 201}, None),
])
def test_what_an_expense_needs(shop, said, words):
    rent = shop.name("Rent")
    answer = shop.add(**{"slug": rent, **{
        ("cents" if k == "amount_cents" else k): v for k, v in said.items()
    }})
    assert answer.status_code == 422, answer.text
    if words is not None:
        assert answer.json()["detail"] == words
    assert shop.rows() == []


def test_a_name_belongs_to_one_list(shop):
    rent, atm = shop.name("Rent"), shop.name("ATM commission", "income")
    assert shop.add(rent, section="income").status_code == 422
    assert shop.add(atm).status_code == 422
    # The built-in kinds too.
    assert shop.add("lottery").status_code == 422
    assert shop.add("goods", section="income").status_code == 422
    # And what is there does not change sides.
    assert shop.add(rent).status_code == 201
    (row,) = shop.rows()
    assert shop.change(row, section="income", slug=atm).status_code == 200
    (row,) = shop.rows()
    assert (row["section"], row["name"]) == ("income", "ATM commission")
    assert shop.pl()["net_profit_cents"] == 120_000


def test_a_change_moves_the_money(shop):
    rent, light = shop.name("Rent"), shop.name("Electricity")
    shop.add(rent)
    (row,) = shop.rows()
    assert shop.change(row, amount_cents=90_000, note="half").status_code == 200
    assert lines(shop.pl(), "expenses") == {("typed", "Rent"): 90_000}
    (row,) = shop.rows()
    assert shop.change(
        row, day="2026-12-02", slug=light, paid_by="card",
    ).status_code == 200
    assert shop.pl()["expenses"] == [] and shop.rows() == []
    assert lines(shop.pl(DEC), "expenses") == {("typed", "Electricity"): 90_000}
    (row,) = shop.rows("2026-12")
    assert (row["note"], row["paid_by"]) == ("half", "card")
    assert _audited(shop.store_id, "expense_save")[-1] == (
        "Changed: Electricity, 2026-12-02, $900.00, card")


def _old_amount(sid, slug, cents=20_000, day=date(2026, 11, 7)):
    """One typed on the Retail P&L before 2026-12-30."""
    with db_session():
        row = RetailPLEntry(store_id=sid, day=day, slug=slug, amount_cents=cents)
        db.session.add(row)
        db.session.commit()
        return row.id


def test_an_old_amount_saves_without_how_it_was_paid(shop):
    _old_amount(shop.store_id, shop.name("Rent"))
    (row,) = shop.rows()
    assert row["paid_by"] is None
    assert shop.change(row, note="old lease").status_code == 200
    (row,) = shop.rows()
    assert (row["paid_by"], row["note"]) == (None, "old lease")
    # Once said it is said.
    assert shop.change(row, paid_by="bank").status_code == 200
    (row,) = shop.rows()
    assert shop.change(row, paid_by=None).status_code == 422


def test_a_deleted_name_stays_on_its_amounts(shop):
    rent = shop.name("Rent")
    shop.add(rent)
    assert shop.may_delete().delete_name(rent).status_code == 200
    (row,) = shop.rows()
    assert row["name"] == "Rent"
    assert shop.change(row, amount_cents=110_000).status_code == 200
    assert lines(shop.pl(), "expenses") == {("typed", "Rent"): 110_000}
    # Nobody picks it for something new.
    assert shop.add(rent).status_code == 422


def test_a_deleted_expense_is_off_the_pl(shop):
    shop.add(shop.name("Rent"))
    (row,) = shop.rows()
    assert shop.delete(row["id"]).status_code == 403
    assert shop.may_delete().delete(row["id"]).status_code == 200
    assert shop.rows() == [] and shop.pl()["expenses"] == []
    assert shop.delete(row["id"]).status_code == 404
    assert _audited(shop.store_id, "expense_delete") == [
        "Deleted: Rent, 2026-11-05, $1,200.00, check",
    ]


def test_the_second_save_is_told(shop):
    shop.add(shop.name("Rent"))
    (seen,) = shop.rows()                       # both opened this one
    assert shop.change(seen, amount_cents=130_000).status_code == 200
    second = shop.change(seen, note="paid late")
    assert second.status_code == 409
    assert "changed meanwhile" in second.json()["detail"]
    (row,) = shop.rows()
    assert (row["amount_cents"], row["note"]) == (130_000, "")
    # Opened again, it saves.
    assert shop.change(row, note="paid late").status_code == 200


def test_a_deleted_one_cannot_be_changed(shop):
    shop.add(shop.name("Rent"))
    (row,) = shop.rows()
    shop.may_delete().delete(row["id"])
    assert shop.change(row).status_code == 404
    assert shop.rows() == []


def test_two_of_the_same_are_two(shop):
    light = shop.name("Electricity")
    for _ in range(2):
        assert shop.add(light, 5_000).status_code == 201
    assert len(shop.rows()) == 2
    assert lines(shop.pl(), "expenses") == {("typed", "Electricity"): 10_000}


@pytest.mark.parametrize("days", [300, -2_500])
def test_a_date_ahead_or_long_ago_is_taken(shop, days):
    day = (utc_now().date() + timedelta(days=days)).isoformat()
    assert shop.add(shop.name("Rent"), day=day).status_code == 201
    assert [r["day"] for r in shop.rows(day[:7])] == [day]


def test_a_day_no_calendar_goes_before_breaks_no_page(shop):
    """One saved before the year was asked about."""
    rent = shop.name("Rent")
    with db_session():
        for day in (date(1, 1, 2), date(9999, 12, 30)):
            db.session.add(RetailPLEntry(
                store_id=shop.store_id, day=day, slug=rent, amount_cents=500))
        db.session.commit()
        _bank(shop.store_id, rent, -500, date(2026, 11, 3))
    assert shop.add(rent, 500, day="2026-11-05").status_code == 201
    pl = shop.pl()
    assert lines(pl, "expenses") == {("typed", "Rent"): 500}
    assert why(pl) == {("Rent", "typed"): 500}


def test_two_people_deleting_one(shop, monkeypatch):
    """The other one's Delete lands while this one waits."""
    from api.Modules.RetailPL.Services import entries
    shop.may_delete()
    assert shop.add("goods", 500).status_code == 201
    (row,) = shop.rows()
    real = entries.lock_store

    def other_first(session, store_id):
        monkeypatch.setattr(entries, "lock_store", real)
        entries.delete_entry(session, store_id, row["id"])

    monkeypatch.setattr(entries, "lock_store", other_first)
    answer = shop.delete(row["id"])
    assert answer.status_code == 404
    assert "Refresh the page" in answer.json()["detail"]


@pytest.mark.parametrize("other", ["changes it", "deletes its name"])
def test_a_save_that_waited_sees_what_the_other_did(shop, monkeypatch, other):
    """Theirs lands while this one waits for the store."""
    from api.Modules.RetailPL.Services import entries, expense_categories
    rent, light = shop.name("Rent"), shop.name("Electricity")
    shop.add(rent)
    (row,) = shop.rows()
    real = entries.lock_store

    def other_first(session, store_id):
        monkeypatch.setattr(entries, "lock_store", real)
        if other == "changes it":
            theirs = session.get(RetailPLEntry, row["id"])
            theirs.amount_cents, theirs.updated_at = 999, datetime(2027, 1, 1)
        else:
            expense_categories.delete(session, store_id, int(light[4:]))
        session.commit()

    monkeypatch.setattr(entries, "lock_store", other_first)
    answer = shop.change(row, slug=light)
    if other == "changes it":
        assert answer.status_code == 409
        assert shop.rows()[0]["amount_cents"] == 999
    else:
        assert answer.status_code == 422
        assert shop.rows() == [row]


@pytest.mark.parametrize("day", ["2126-12-05", "0026-12-05", "1999-12-31"])
def test_a_wrong_year_is_refused(shop, day):
    rent = shop.name("Rent")
    refused = shop.add(rent, day=day)
    assert refused.status_code == 422
    assert refused.json()["detail"] == {
        "field": "day", "message": "This date cannot be right. Check the year.",
    }
    assert shop.add(rent).status_code == 201
    (row,) = shop.rows()
    assert shop.change(row, day=day).status_code == 422
    assert shop.rows() == [row]


def test_a_locked_day_takes_an_expense(shop):
    """It is not on the day's sheet, so a lock has nothing to say."""
    with db_session():
        _day(shop.store_id, date(2026, 11, 5), taxable_sales=500_000)
    day = f"{STOREBOOK}/2026-11-05"
    assert shop.client.post(
        f"{day}/lock", headers=shop.headers, json={"locked": True},
    ).status_code == 200
    before = shop.client.get(day, headers=shop.headers).json()
    assert shop.add(shop.name("Rent")).status_code == 201
    assert shop.pl()["net_profit_cents"] == 380_000
    assert shop.client.get(day, headers=shop.headers).json() == before


def test_another_stores_expense_is_not_there(client, shop):
    other = Page(client, new_shop()).may_delete()
    shop.add(shop.name("Rent"))
    (row,) = shop.rows()
    assert other.rows() == [] and other.names() == []
    assert other.change(row).status_code == 404
    assert other.delete(row["id"]).status_code == 404
    slug = shop.names()[0]["slug"]
    assert other.add(slug).status_code == 422
    assert other.rename(slug, "Mine").status_code == 404
    assert other.delete_name(slug).status_code == 404
    (still,) = shop.rows()
    assert still == row


@pytest.mark.parametrize("month", ["2026", "2026-13", "2026-1", "0000-01", "x"])
def test_a_month_that_is_none_is_refused(shop, month):
    assert shop.client.get(
        f"/api/v2/expenses?month={month}", headers=shop.headers,
    ).status_code == 422


# ── The built-in kinds ───────────────────────────────────────


def test_goods_bought_are_cost_of_goods(shop):
    with db_session():
        _day(shop.store_id, taxable_sales=100_000)
    assert shop.add("goods", 60_000).status_code == 201
    pl = shop.pl()
    assert lines(pl, "cost") == {("typed", "goods"): 60_000}
    assert (pl["store_profit_cents"], pl["expenses"]) == (40_000, [])
    assert not pl["checks"]["no_goods_cost"]


def test_fuel_the_invoices_hold_is_refused(client, shop):
    with db_session():
        reg, _plus, _super = _grades(shop.store_id)
        _fuel_invoice(shop.store_id, reg, 1000, 200_000, date(2026, 11, 2))
    refused = shop.add("fuel", 200_000)
    assert refused.status_code == 422
    assert "Fuel → Invoices" in refused.json()["detail"]
    # No invoice that month or lately: a bill is a bill.
    assert shop.add("fuel", 200_000, day="2026-08-05").status_code == 201
    assert shop.change(
        shop.rows("2026-08")[0], day="2026-11-05").status_code == 422

    # A fuel cost a person changed is what they said.
    other = Page(client, new_shop())
    with db_session():
        _day(other.store_id, fuel_amount=100_000)
        _change(other.store_id, "fuel_cost", 70_000)
    refused = other.add("fuel", 80_000)
    assert refused.status_code == 422
    assert "Change the fuel cost" in refused.json()["detail"]
    assert other.pl()["fuel_profit_cents"] == 30_000


def test_a_commission_a_line_holds_is_refused(shop):
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        line = add_line(
            db.session, shop.store_id, name="Lottery commission",
            column="sales", category="revenue", user_id=None,
        )
        db.session.commit()
        entry = _day(shop.store_id)
        set_cents(entry, f"line:{line.id}", 5_000)
        db.session.commit()
    said = {"section": "income", "paid_by": "bank"}
    refused = shop.add("lottery", 5_000, **said)
    assert refused.status_code == 422
    assert "Daily book line has the lottery" in refused.json()["detail"]
    assert shop.add("lottery", 5_000, day="2026-10-05", **said).status_code == 201
    assert shop.pl()["other_income_cents"] == 5_000


def test_bank_charges_can_be_typed(shop):
    assert shop.add("bank_charges", 1_500, paid_by="bank").status_code == 201
    pl = shop.pl()
    assert lines(pl, "expenses") == {("typed", "bank_charges"): 1_500}
    assert pl["net_profit_cents"] == -1_500


# ── Beside the bank ──────────────────────────────────────────


@pytest.mark.parametrize("old", [False, True])
def test_typed_and_bank_count_once(shop, old):
    rent = shop.name("Rent")
    if old:
        _old_amount(shop.store_id, rent, 120_000, date(2026, 11, 5))
    else:
        shop.add(rent, 120_000)
    with db_session():
        _bank(shop.store_id, rent, -120_000, date(2026, 11, 11))
    pl = shop.pl()
    assert lines(pl, "expenses") == {("typed", "Rent"): 120_000}
    assert why(pl) == {("Rent", "typed"): 120_000}


def test_other_cash_is_never_the_bank_row(shop):
    rent = shop.name("Rent")
    shop.add(rent, 120_000, paid_by="cash")
    with db_session():
        _bank(shop.store_id, rent, -120_000, date(2026, 11, 5))
    pl = shop.pl()
    assert lines(pl, "expenses") == {
        ("typed", "Rent"): 120_000, ("bank", "Rent"): 120_000,
    }
    assert why(pl) == {}


def test_a_changed_figure_and_a_typed_amount(shop):
    """The bank's rent was changed to 1,300.00; then 50.00 of rent in
    cash is typed: the person's figure is the bank line's alone."""
    rent = shop.name("Rent")
    with db_session():
        _bank(shop.store_id, rent, -120_000)
        _change(shop.store_id, rent, 130_000)
    shop.add(rent, 5_000, paid_by="cash")
    pl = shop.pl()
    assert lines(pl, "expenses") == {
        ("typed", "Rent"): 5_000, ("bank", "Rent"): 130_000,
    }
    (line,) = [x for x in pl["expenses"] if x["source"] == "bank"]
    assert line["auto_cents"] == 120_000


# ── The list ─────────────────────────────────────────────────


def _reads(page: Page) -> int:
    """How many questions the tab asks the database."""
    from api.Core.Database.session import _get_engine
    seen: list[str] = []

    def count(_conn, _cur, statement, *_rest):
        if "retail_" in statement:
            seen.append(statement)

    engine = _get_engine()
    event.listen(engine, "before_cursor_execute", count)
    try:
        page.month()
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return len(seen)


def test_a_big_month_is_one_read(shop):
    slugs = [shop.name(f"Name {n}") for n in range(12)]
    shop.add(slugs[0])
    few = _reads(shop)
    with db_session():
        db.session.add_all([
            RetailPLEntry(
                store_id=shop.store_id, day=date(2026, 11, 1 + n % 30),
                slug=slugs[n % 12], amount_cents=100 + n, paid_by="check",
                note=f"bill {n}",
            )
            for n in range(400)
        ])
        db.session.commit()
    assert _reads(shop) == few <= 3
    rows = shop.rows()
    assert len(rows) == 401
    assert [r["day"] for r in rows] == sorted((r["day"] for r in rows), reverse=True)


# ── A name made in the popup ─────────────────────────────────


def test_a_name_made_where_it_is_typed(shop):
    assert shop.add(new_name=" Payroll ", cents=40_000).status_code == 201
    # The same word again is that name, whatever its capitals.
    assert shop.add(new_name="payroll", cents=10_000).status_code == 201
    assert [n["name"] for n in shop.names()] == ["Payroll"]
    assert lines(shop.pl(), "expenses") == {("typed", "Payroll"): 50_000}
    # A built-in kind's word is that kind.
    assert shop.add(new_name="Bank charges", cents=900).status_code == 201
    assert len(shop.names()) == 1
    assert _audited(shop.store_id, "expense_category_create") == [
        "Added to Expenses: Payroll",
    ]


@pytest.mark.parametrize("said", [
    {"cents": 0}, {"paid_by": None}, {"new_name": "x" * 61},
])
def test_a_refused_amount_makes_no_name(shop, said):
    assert shop.add(**{"new_name": "Payroll", **said}).status_code == 422
    assert shop.names() == [] and shop.rows() == []


def test_naming_one_needs_its_box(client, shop):
    c, token = make_employee_client(shop.store_id, permissions={
        "expenses": {"create": True, "read": True},
    })
    person = Page(c, shop.store_id, token)
    refused = person.add(new_name="Payroll")
    assert refused.status_code == 403
    assert "expense_categories.update" in refused.json()["detail"]
    assert shop.names() == [] and shop.rows() == []
    assert c.get(NAMES, headers=person.headers).status_code == 403
    # One the store has already is picked, and needs no box.
    assert person.add(shop.name("Rent")).status_code == 201
