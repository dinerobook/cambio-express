"""The fuel book's faults found reading every line of it (2026-12-23)."""
from datetime import date, timedelta

import pytest

from api.Modules.Fuel.Services import (
    FuelGradeInUse, add_grade, delete_grade, fuel_day, save_day, update_grade,
)
from api.Modules.Fuel.Services.invoices import FuelInvoiceError
from api.Modules.Fuel.Services.payments import (
    FuelPaymentError, create_payment, open_items, set_card_fee,
)
from tests._app import db, db_session
from tests._modules import turn_on_retail
from tests.conftest import login_admin
from tests.Modules.Fuel.test_fuel_book import (
    _fgm, _flag_on, _grades, _h, _line, _stick, _store,
)
from tests.Modules.Fuel.test_fuel_invoices import _invoice
from tests.Modules.Fuel.test_fuel_payments import _cards, _places
from tests.Modules.RetailPL.test_retail_pl import (
    _bank, _day, _fuel_category, _pl, _store as _pl_store,
)

D = date(2026, 11, 10)
ONE = timedelta(days=1)
FUEL = "/api/v2/fuel"


@pytest.fixture
def on(test_store_id):
    turn_on_retail(test_store_id)
    _flag_on(test_store_id)
    return test_store_id


# ── A stick on a day nobody knows the gallons sold of ────────


def test_a_stick_without_the_gallons_sold_is_no_loss():
    with db_session():
        sid = _pl_store("fa-blind", "fuel_book")
        reg, _p, _s = _grades(sid)
        _invoice(sid, reg, gallons=5000, cents=1_000_000, day=D - ONE)
        _stick(sid, D - ONE, reg, 5000)
        _day(sid, D, fuel_amount=150_000)
        _stick(sid, D, reg, 4500)
        line = _line(fuel_day(db.session, sid, D), reg)
        assert line.over_short_gallons is None
        assert line.sold_missing == D
        pl = _pl(sid)
        assert pl.fuel.over_short_cents == 0
        assert [d.day for d in pl.checks.fuel_sold_missing] == [D]
        # Typing them gives the figure back, the store shut (0) too.
        _stick(sid, D, reg, 4500, gallons_sold=490)
        assert _line(fuel_day(db.session, sid, D), reg).over_short_gallons == -10
        pl = _pl(sid)
        assert pl.fuel.over_short_cents == -2_000
        assert pl.checks.fuel_sold_missing == []


def test_a_day_the_registers_report_never_came_is_named():
    with db_session():
        sid = _store("fa-gap")
        reg, _p, _s = _grades(sid)
        _stick(sid, D - ONE, reg, 5000)
        _fgm(sid, D + ONE, {"001": [(500, 150_000)]})
        _stick(sid, D + ONE, reg, 3900)
        line = _line(fuel_day(db.session, sid, D + ONE), reg)
        assert (line.over_short_gallons, line.sold_missing) == (None, D)
        _stick(sid, D, reg, None, gallons_sold=600)
        line = _line(fuel_day(db.session, sid, D + ONE), reg)
        assert (line.over_short_gallons, line.sold_missing) == (0, None)


# ── The Retail P&L's fuel ────────────────────────────────────


@pytest.mark.parametrize("amount", [15_000, None])
def test_a_grade_with_gallons_and_no_amount_costs_once(amount):
    with db_session():
        sid = _pl_store(f"fa-noamt-{amount}", "fuel_book")
        reg, _p, sup = _grades(sid)
        _invoice(sid, reg, gallons=1000, cents=250_000, day=D - ONE)
        _invoice(sid, sup, gallons=1000, cents=280_000, day=D - ONE)
        save_day(db.session, sid, D, lines=[
            {"grade_id": reg, "gallons_sold": 100, "amount_sold_cents": 30_000},
            {"grade_id": sup, "gallons_sold": 50, "amount_sold_cents": amount},
        ], user_id=None)
        _day(sid, D, fuel_amount=45_000)
        fuel = _pl(sid).fuel
    assert fuel.no_cost_sales_cents == 0
    assert (fuel.cost_cents, fuel.profit_cents) == (39_000, 6_000)


def test_a_refund_alone_is_not_the_months_fuel_bill():
    with db_session():
        sid = _pl_store("fa-refund")
        _day(sid, D, fuel_amount=500_000)
        before = _pl(sid).fuel
        _bank(sid, _fuel_category(sid), 5_000)
        after = _pl(sid).fuel
    assert before.no_cost_sales_cents == after.no_cost_sales_cents == 500_000
    assert after.profit_cents == 5_000


# ── Grades, invoices, deliveries ─────────────────────────────


def test_a_grade_the_register_sold_is_not_deleted():
    with db_session():
        sid = _store("fa-grade")
        reg, plus, sup = _grades(sid)
        _fgm(sid, D, {"002": [(100, 35_000)]})
        with pytest.raises(FuelGradeInUse):
            delete_grade(db.session, sid, plus)
        spare = add_grade(db.session, sid, code="009", name="Kerosene", user_id=None)
        delete_grade(db.session, sid, spare.id)


def test_the_same_invoice_is_not_saved_twice():
    with db_session():
        sid = _store("fa-twin")
        reg, _p, _s = _grades(sid)
        inv = _invoice(sid, reg, invoice_no="IN-1")
        with pytest.raises(FuelInvoiceError, match="already saved, dated"):
            _invoice(sid, reg, invoice_no="in-1", day=D + ONE)
        db.session.rollback()
        # Another payee's own number, and no number at all, are new.
        _invoice(sid, reg, invoice_no="IN-1", payee="Other")
        _invoice(sid, reg, invoice_no="", day=D + 2 * ONE)
        _invoice(sid, reg, invoice_no="", day=D + 3 * ONE)
        # Saving the invoice itself again is no twin.
        from api.Modules.Fuel.Services.invoices import update_invoice
        update_invoice(db.session, sid, inv.id, {
            "invoice_date": D, "payee": "Acme Fuel", "invoice_no": "IN-1",
            "lines": [{"grade_id": reg, "net_gallons": 10, "amount_cents": 5}],
        }, user_id=None)


def test_a_delivery_typed_one_day_and_invoiced_the_next_is_pointed_out():
    with db_session():
        sid = _store("fa-again")
        reg, _p, sup = _grades(sid)
        _stick(sid, D, reg, 9000, delivered_gallons=8000)
        _invoice(sid, reg, gallons=7950, cents=2_400_000, day=D + ONE)
        assert _line(fuel_day(db.session, sid, D), reg).delivery_again == D + ONE
        later = fuel_day(db.session, sid, D + ONE)
        assert _line(later, reg).delivery_again == D
        assert _line(later, sup).delivery_again is None
        # Its own day's invoice is that delivery: nothing counts twice.
        _invoice(sid, reg, gallons=8000, cents=2_400_000, day=D, invoice_no="own")
        assert _line(fuel_day(db.session, sid, D), reg).delivery_again is None


# ── Payments ─────────────────────────────────────────────────


def test_a_fee_whose_card_money_is_gone_can_be_taken_off_or_paid():
    from api.Modules.StoreBook.Services.payment_types import save_payment_types
    with db_session():
        sid = _store("fa-fee")
        _places(sid)
        _cards(sid, D, {"3": 50_000})
        set_card_fee(db.session, sid, D, "3", 700, user_id=None)
        db.session.commit()
        save_payment_types(db.session, sid, [
            {"code": "3", "place": "cash", "name": "Credit"},
        ], user_id=None)
        db.session.commit()
        lone = [c for c in open_items(db.session, sid).cards if c.day == D]
        assert [(c.code, c.gross_cents, c.fee_cents) for c in lone] == [("3", 0, 700)]
        with pytest.raises(FuelPaymentError):
            set_card_fee(db.session, sid, D, "3", 800, user_id=None)
        pay = create_payment(db.session, sid, {
            "pay_date": D, "cards": [{"day": D, "code": "3"}],
        }, user_id=None)
        assert pay.amount_cents == 700
        assert open_items(db.session, sid).cards == []
        db.session.delete(pay)
        db.session.flush()
        set_card_fee(db.session, sid, D, "3", 0, user_id=None)
        assert open_items(db.session, sid).cards == []


def test_an_invoice_saved_already_answers_409(client, on):
    token = login_admin(client, on)
    with db_session():
        reg, _p, _s = _grades(on)
        other = _invoice(on, reg, invoice_no="IN-2").id
    body = {
        "invoice_date": str(D), "invoice_no": "IN-1", "payee": "Acme Fuel",
        "lines": [{"grade_id": reg, "net_gallons": 10, "amount_cents": 5}],
    }
    for number, want in (("IN-1", 201), ("in-1", 409)):
        r = client.post(
            f"{FUEL}/invoices", headers=_h(token), json={**body, "invoice_no": number},
        )
        assert r.status_code == want, r.text
    r = client.put(f"{FUEL}/invoices/{other}", headers=_h(token), json=body)
    assert r.status_code == 409 and "already saved" in r.json()["detail"]


def test_a_payment_is_the_amount_the_person_saw(client, on):
    token = login_admin(client, on)
    with db_session():
        reg, _p, _s = _grades(on)
        inv = _invoice(on, reg, gallons=1000, cents=100_000).id
    client.put(f"{FUEL}/invoices/{inv}", headers=_h(token), json={
        "invoice_date": str(D),
        "lines": [{"grade_id": reg, "net_gallons": 1000, "amount_cents": 120_000}],
    })
    body = {"pay_date": str(D), "invoice_ids": [inv], "amount_cents": 100_000}
    stale = client.post(f"{FUEL}/payments", headers=_h(token), json=body)
    assert stale.status_code == 409
    fresh = client.post(
        f"{FUEL}/payments", headers=_h(token), json={**body, "amount_cents": 120_000},
    )
    assert fresh.status_code == 201


# ── Saving a day ─────────────────────────────────────────────


def test_a_line_changes_only_the_numbers_sent_with_it(client, on):
    token = login_admin(client, on)
    with db_session():
        reg, _p, _s = _grades(on)
    url = f"{FUEL}/day/{D}"

    def save(**numbers):
        r = client.patch(url, headers=_h(token), json={
            "lines": [{"grade_id": reg, **numbers}],
        })
        assert r.status_code == 200
        return r.get_json()["lines"][0]

    save(delivered_gallons=7450)
    line = save(closing_gallons=8000)
    assert (line["delivered_gallons"], line["closing_gallons"]) == (7450, 8000)
    assert line["sold_missing_day"] is None
    line = save(delivered_gallons=None)
    assert (line["delivered_gallons"], line["closing_gallons"]) == (None, 8000)


# ── A grade with no tank to come out of (2026-12-24) ─────────


@pytest.mark.parametrize("missing", ["mix", "grade"])
def test_a_sale_that_leaves_no_tank_is_no_loss(missing):
    """Plus sold 200 gallons. Its mix not set, or 002 not set up, read
    as Regular −132 and Super −68 with every stick exactly right."""
    with db_session():
        sid = _pl_store(f"fa-notank-{missing}", "fuel_book")
        reg, plus, sup = _grades(sid)
        parts = [(reg, 66), (sup, 34)]
        for grade in (reg, sup):
            _invoice(sid, grade, gallons=5000, cents=1_000_000, day=D - ONE)
            _stick(sid, D - ONE, grade, 5000)
        _day(sid, D, fuel_amount=170_000)
        _fgm(sid, D, {"001": [(300, 100_000)], "002": [(200, 70_000)]})
        _stick(sid, D, reg, 5000 - 300 - 132)
        _stick(sid, D, sup, 5000 - 68)
        if missing == "mix":
            update_grade(db.session, sid, plus, blend=[], user_id=None)
        else:
            update_grade(db.session, sid, plus, code="009", user_id=None)
        db.session.commit()
        name = "Plus" if missing == "mix" else "002"
        for grade in (reg, sup):
            line = _line(fuel_day(db.session, sid, D), grade)
            assert (line.over_short_gallons, line.sold_no_tank) == (None, name)
            assert not line.large_over_short
        pl = _pl(sid)
        assert pl.fuel.over_short_cents == 0
        assert pl.checks.fuel_not_set_up == [name]
        # Set up: the day comes right by itself.
        update_grade(db.session, sid, plus, code="002", blend=parts, user_id=None)
        db.session.commit()
        for grade in (reg, sup):
            line = _line(fuel_day(db.session, sid, D), grade)
            assert (line.over_short_gallons, line.sold_no_tank) == (0, None)
        assert _pl(sid).checks.fuel_not_set_up == []


def test_the_same_mix_sent_again_is_no_change():
    with db_session():
        sid = _store("fa-samemix")
        reg, plus, sup = _grades(sid)
        said = update_grade(
            db.session, sid, plus, name="Plus 89", blend=[(sup, 34), (reg, 66)],
            user_id=None,
        )
        assert said == "renamed Plus to Plus 89"
