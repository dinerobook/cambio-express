"""Retail audit, 2026-12-17: the Fuel book's holes, each pinned.

* a grade on an invoice holds figures: it cannot be deleted (the
  invoice line has no cascade) and cannot turn into a blend (its
  deliveries would drop out of the books);
* the register's grade number can be corrected after figures exist;
* one payment settles an item once, even if the request names it twice;
* a card day paid, then re-booked with more money (a late file), opens
  only the difference — and gives money back if the day lost money;
* a card fee is never more than the card money it comes off, and only
  on a day with card money;
* an invoice row says whether a payment settled it.
"""
from __future__ import annotations

import pytest

from api.Modules.Fuel.Services import (
    FuelError, FuelGradeInUse, add_grade, delete_grade, update_grade,
)
from api.Modules.Fuel.Services.payments import (
    FuelPaymentError, create_payment, open_items, paid_invoice_ids,
    set_card_fee,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.Fuel.test_fuel_book import _flag_on, _h, _store
from tests.Modules.Fuel.test_fuel_invoices import _invoice
from tests.Modules.Fuel.test_fuel_payments import D, _ready


def _diesel(sid):
    g = add_grade(db.session, sid, code="004", name="Diesel", user_id=None)
    db.session.commit()
    return g


def test_a_grade_on_an_invoice_stays_and_keeps_its_tank():
    with db_session():
        sid = _store("fa-inuse")
        diesel = _diesel(sid)
        _invoice(sid, diesel.id)
        with pytest.raises(FuelGradeInUse):
            delete_grade(db.session, sid, diesel.id)
        db.session.rollback()
        with pytest.raises(FuelError, match="keeps its tank"):
            update_grade(db.session, sid, diesel.id, kind="blend", user_id=None)
        db.session.rollback()


def test_a_grade_number_typo_is_fixed_in_place():
    with db_session():
        sid = _store("fa-code")
        diesel = _diesel(sid)
        _invoice(sid, diesel.id)
        changed = update_grade(db.session, sid, diesel.id, code="040", user_id=None)
        db.session.commit()
        assert "004 to 040" in changed
        assert db.session.get(type(diesel), diesel.id).code == "040"
        # Two grades never share a number.
        add_grade(db.session, sid, code="001", name="Regular", user_id=None)
        db.session.commit()
        with pytest.raises(FuelError, match="already set up"):
            update_grade(db.session, sid, diesel.id, code="001", user_id=None)
        db.session.rollback()


def test_a_payment_settles_each_item_once():
    with db_session():
        sid, reg = _ready("fa-twice")
        inv = _invoice(sid, reg)
        with pytest.raises(FuelPaymentError, match="not open"):
            create_payment(db.session, sid, {
                "pay_date": D, "invoice_ids": [inv.id, inv.id],
            }, user_id=None)
        db.session.rollback()
        with pytest.raises(FuelPaymentError, match="not open"):
            create_payment(db.session, sid, {
                "pay_date": D,
                "cards": [{"day": D, "code": "3"}, {"day": D, "code": "3"}],
            }, user_id=None)
        db.session.rollback()


def test_a_paid_card_day_opens_only_what_a_late_file_added():
    with db_session():
        sid, _reg = _ready("fa-late")
        set_card_fee(db.session, sid, D, "3", 699, user_id=None)
        create_payment(db.session, sid, {
            "pay_date": D, "cards": [{"day": D, "code": "3"}],
        }, user_id=None)
        db.session.commit()
        assert all(r.code != "3" for r in open_items(db.session, sid).cards)

        # A late file re-books the day: Credit took $200.00 more.
        from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
        first = db.session.query(Msm).filter_by(
            store_id=sid, summary_sub_code_modifier="3",
        ).one()
        first.summary_amount_cents += 20_000
        db.session.commit()
        late = [r for r in open_items(db.session, sid).cards if r.code == "3"]
        assert len(late) == 1
        assert (late[0].gross_cents, late[0].fee_cents, late[0].net_cents) == (20_000, 0, 20_000)
        # Paying the difference settles the day again.
        create_payment(db.session, sid, {
            "pay_date": D, "cards": [{"day": D, "code": "3"}],
        }, user_id=None)
        db.session.commit()
        assert all(r.code != "3" for r in open_items(db.session, sid).cards)


def test_a_paid_card_day_that_lost_its_money_gives_it_back():
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    with db_session():
        sid, _reg = _ready("fa-gone")
        create_payment(db.session, sid, {
            "pay_date": D, "cards": [{"day": D, "code": "4"}],
        }, user_id=None)
        db.session.commit()
        # The day's Debit is re-read as nothing at all.
        db.session.query(Msm).filter(
            Msm.store_id == sid, Msm.summary_sub_code_modifier == "4",
        ).delete()
        db.session.commit()
        back = [r for r in open_items(db.session, sid).cards if r.code == "4"]
        assert [(r.net_cents, r.name) for r in back] == [(-85_740, "Debit")]


def test_a_card_fee_is_never_more_than_its_card_money():
    with db_session():
        sid, _reg = _ready("fa-fee")
        with pytest.raises(FuelPaymentError, match="more than the card money"):
            set_card_fee(db.session, sid, D, "3", 48_700, user_id=None)
        db.session.rollback()
        with pytest.raises(FuelPaymentError, match="no card money"):
            set_card_fee(db.session, sid, date_after(D), "3", 100, user_id=None)
        db.session.rollback()
        set_card_fee(db.session, sid, D, "3", 48_699, user_id=None)
        db.session.commit()


def date_after(d):
    from datetime import timedelta
    return d + timedelta(days=1)


def test_an_invoice_row_says_it_is_paid(client, test_store_id):
    _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    with db_session():
        from tests.Modules.Fuel.test_fuel_payments import _places
        diesel = _diesel(test_store_id)
        _places(test_store_id)
        paid = _invoice(test_store_id, diesel.id)
        unpaid = _invoice(test_store_id, diesel.id, invoice_no="2")
        create_payment(db.session, test_store_id, {
            "pay_date": D, "invoice_ids": [paid.id],
        }, user_id=None)
        db.session.commit()
        assert paid_invoice_ids(db.session, test_store_id) == {paid.id}
        paid_id, unpaid_id = paid.id, unpaid.id
    rows = client.get("/api/v2/fuel/invoices", headers=_h(tok)).get_json()["rows"]
    by_id = {r["id"]: r["paid"] for r in rows}
    assert by_id == {paid_id: True, unpaid_id: False}


def test_cost_per_gallon_rounds_half_up_like_the_popup():
    from api.Modules.Fuel.Services.invoices import cost_per_gallon_cents
    # $21,000.00 for 8,000 gal = 262.5 cents: $2.63, as the popup shows.
    assert cost_per_gallon_cents(2_100_000, 8000) == 263
    assert cost_per_gallon_cents(2_120_970, 7442) == 285
    assert cost_per_gallon_cents(100, 0) is None


def test_the_grades_page_reads_the_registers_numbers_once(monkeypatch):
    from api.Modules.Fuel import Services as fuel
    with db_session():
        sid = _store("fa-once")
        for n in range(4):
            add_grade(db.session, sid, code=f"01{n}", name=f"G{n}", user_id=None)
        db.session.commit()
        calls = []
        real = fuel.register_codes
        monkeypatch.setattr(
            fuel, "register_codes", lambda *a: calls.append(1) or real(*a),
        )
        fuel.grades_overview(db.session, sid)
    assert len(calls) == 1
