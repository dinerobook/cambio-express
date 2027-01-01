"""Fuel payments (owner, 2026-12-15).

The jobber holds every card the store takes, inside and at the pump
("saare cards"): the payment numbers the store placed as a card or pay
at the pump. Due = unpaid invoices − unpaid card rows' net + fees of
their own. A card row's fee is optional (empty = 0); a fee may stand on
its own. A payment settles invoices (+), card rows (−) and fees.
"""
from __future__ import annotations

from datetime import date, time, timedelta

from api.Modules.Fuel.Services.payments import (
    FuelPaymentError, add_own_fee, create_payment, delete_payment,
    open_items, set_card_fee,
)
from api.Modules.StoreBook.Services.payment_types import save_payment_types
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Fuel.test_fuel_book import _flag_on, _grades, _h, _store
from tests.Modules.Fuel.test_fuel_invoices import _invoice

D = date(2026, 11, 11)


def _cards(store_id, day, amounts):
    """The register's day report for ``day`` (an 11:59 PM store: it
    began the day before) took ``amounts`` {payment number: cents}."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement
    start = day - timedelta(days=1)
    for seq, (code, cents) in enumerate(amounts.items(), 1):
        db.session.add(PosMiscSummaryMovement(
            store_id=store_id, source_file=f"msm-{day}.xml", report_sequence_number=1,
            primary_report_period=2, secondary_report_period=0, business_date=start,
            begin_date=start, begin_time=time(23, 59), end_date=day, end_time=time(23, 58),
            detail_seq=seq, summary_code="sales", summary_sub_code="MOP",
            summary_sub_code_modifier=code, summary_amount_cents=cents,
        ))
    db.session.commit()


def _places(store_id):
    """1 cash; 3 Credit and 4 Debit inside; 202 / 203 at the pump."""
    save_payment_types(db.session, store_id, [
        {"code": "1", "place": "cash", "name": ""},
        {"code": "3", "place": "card", "name": "Credit"},
        {"code": "4", "place": "card", "name": "Debit"},
        {"code": "202", "place": "pump", "name": "Out side credit"},
        {"code": "203", "place": "pump", "name": "Out side debit"},
    ], user_id=None)
    db.session.commit()


def _ready(slug):
    sid = _store(slug)
    reg, _plus, _sup = _grades(sid)
    _places(sid)
    _cards(sid, D, {"1": 100_000, "3": 48_500, "4": 85_500, "202": 97_000, "203": 31_800})
    return sid, reg


def test_the_jobber_holds_every_card_inside_and_at_the_pump():
    with db_session():
        sid, reg = _ready("fp-cards")
        _invoice(sid, reg)                      # 21,232.50
        o = open_items(db.session, sid)
        rows = {(r.code, r.name): r.gross_cents for r in o.cards}
        # Cash (1) is the drawer's, never the jobber's.
        assert rows == {
            ("3", "Credit"): 48_500, ("4", "Debit"): 85_500,
            ("202", "Out side credit"): 97_000, ("203", "Out side debit"): 31_800,
        }
        assert o.invoices_cents == 2_123_250
        assert o.cards_cents == 48_500 + 85_500 + 97_000 + 31_800
        assert o.due_cents == 2_123_250 - o.cards_cents


def test_ready_made_card_numbers_are_the_jobbers():
    """A store that never opened Payment types: every store starts with
    the six usual numbers (StoreBook SCENARIOS). One without the
    register's day close has no page to change them on, so none is
    taken for a card there."""
    from api.Modules.Billing.Models import StoreFeatureOverride
    from api.Modules.StoreBook.Services.payment_types import (
        delete_payment_type,
    )
    sent = {"1": 100_000, "3": 48_500, "4": 85_500, "8": 700,
            "202": 97_000, "203": 31_800}
    with db_session():
        sid, other = _store("fp-ready"), _store("fp-ready-changed")
        no_feed = _store("fp-ready-no-feed")
        _cards(no_feed, D, sent)
        assert open_items(db.session, no_feed).cards == []
        for store_id in (sid, other):
            db.session.add(StoreFeatureOverride(
                store_id=store_id, flag_key="register_day_book", enabled=True))
        db.session.commit()
        _cards(sid, D, sent)
        assert {(r.code, r.name, r.gross_cents)
                for r in open_items(db.session, sid).cards} == {
            ("3", "Credit card", 48_500), ("4", "Debit card", 85_500),
            ("202", "Pump credit", 97_000), ("203", "Pump debit", 31_800),
        }
        # Made cash, or deleted: not the jobber's.
        save_payment_types(db.session, other, [
            {"code": "3", "place": "cash", "name": "Check"}], user_id=None)
        delete_payment_type(db.session, other, "203")
        db.session.commit()
        _cards(other, D, sent)
        assert {r.code for r in open_items(db.session, other).cards} == {"4", "202"}


def test_a_fee_takes_off_the_card_money_and_a_fee_of_its_own_adds():
    with db_session():
        sid, _reg = _ready("fp-fees")
        set_card_fee(db.session, sid, D, "3", 1_200, user_id=None)
        add_own_fee(db.session, sid, D, 3_200, "Monthly fee", user_id=None)
        db.session.commit()
        o = open_items(db.session, sid)
        credit = next(r for r in o.cards if r.code == "3")
        assert (credit.gross_cents, credit.fee_cents, credit.net_cents) == (48_500, 1_200, 47_300)
        assert o.fees_cents == 3_200
        assert o.due_cents == -o.cards_cents + 3_200
        # 0 takes the fee off.
        set_card_fee(db.session, sid, D, "3", 0, user_id=None)
        db.session.commit()
        assert next(r for r in open_items(db.session, sid).cards if r.code == "3").fee_cents == 0
        # Cash is not card money.
        try:
            set_card_fee(db.session, sid, D, "1", 100, user_id=None)
        except FuelPaymentError:
            db.session.rollback()
        else:
            raise AssertionError("a fee on cash was taken")


def test_a_payment_settles_what_it_ticks_and_undoing_it_opens_them():
    with db_session():
        sid, reg = _ready("fp-pay")
        inv = _invoice(sid, reg)
        fee = add_own_fee(db.session, sid, D, 3_200, "", user_id=None)
        db.session.commit()
        payment = create_payment(db.session, sid, {
            "pay_date": D, "payee": "Acme Fuel", "ref_no": "1001", "bank": "Example Bank",
            "invoice_ids": [inv.id], "cards": [{"day": D, "code": "202"}], "fee_ids": [fee.id],
        }, user_id=None)
        db.session.commit()
        assert payment.amount_cents == 2_123_250 - 97_000 + 3_200
        o = open_items(db.session, sid)
        assert o.invoices == [] and o.fees == []
        assert "202" not in {r.code for r in o.cards}
        # A settled card row's fee cannot change; a paid item cannot be paid twice.
        for bad in (
            lambda: set_card_fee(db.session, sid, D, "202", 50, user_id=None),
            lambda: create_payment(db.session, sid, {"pay_date": D, "invoice_ids": [inv.id]},
                                   user_id=None),
            lambda: create_payment(db.session, sid, {"pay_date": D}, user_id=None),
        ):
            try:
                bad()
            except FuelPaymentError:
                db.session.rollback()
            else:
                raise AssertionError("accepted")
        delete_payment(db.session, sid, payment.id)
        db.session.commit()
        o = open_items(db.session, sid)
        assert len(o.invoices) == 1 and len(o.fees) == 1 and "202" in {r.code for r in o.cards}


def test_the_routes(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _flag_on(test_store_id)
    with db_session():
        reg, _p, _s = _grades(test_store_id)
        _places(test_store_id)
        _cards(test_store_id, D, {"3": 48_500, "202": 97_000})
        inv = _invoice(test_store_id, reg)
        inv_id = inv.id
    h = _h(login_admin(client, test_store_id))
    body = client.get("/api/v2/fuel/payments/open", headers=h).json()
    assert body["due_cents"] == 2_123_250 - 48_500 - 97_000
    assert [c["name"] for c in body["cards"]] == ["Credit", "Out side credit"]

    r = client.put("/api/v2/fuel/payments/card-fee", headers=h,
                   json={"day": D.isoformat(), "code": "3", "fee_cents": 100})
    assert r.status_code == 200 and r.json()["cards_cents"] == 48_400 + 97_000
    r = client.post("/api/v2/fuel/payments/fees", headers=h,
                    json={"day": D.isoformat(), "fee_cents": 3_200, "note": "Monthly"})
    assert r.status_code == 201
    fee_id = r.json()["fees"][0]["id"]

    made = client.post("/api/v2/fuel/payments", headers=h, json={
        "pay_date": D.isoformat(), "payee": "Acme Fuel", "ref_no": "1001",
        "invoice_ids": [inv_id], "cards": [{"day": D.isoformat(), "code": "3"}],
        "fee_ids": [fee_id],
    })
    assert made.status_code == 201, made.text
    pay = made.json()["payment"]
    assert pay["amount_cents"] == 2_123_250 - 48_400 + 3_200
    assert (pay["invoice_count"], pay["card_count"], pay["fee_count"]) == (1, 1, 1)
    listed = client.get("/api/v2/fuel/payments", headers=h).json()
    assert listed["total"] == 1
    for q, total in (("acme", 1), ("1001", 1), ("zzz", 0)):   # the search box
        assert client.get(
            f"/api/v2/fuel/payments?q={q}", headers=h,
        ).json()["total"] == total
    # An own fee is deleted with the same box as an invoice; the undo of
    # a payment stays with Edit.
    fee_url = f"/api/v2/fuel/payments/fees/{fee_id}"
    assert client.delete(fee_url, headers=h).status_code == 403
    give_admin_boxes(test_store_id, "fuel_invoices.delete")
    assert client.delete(fee_url, headers=h).status_code == 422    # paid
    # A paid invoice cannot be changed or deleted.
    assert client.delete(f"/api/v2/fuel/invoices/{inv_id}", headers=h).status_code == 409
    assert client.post("/api/v2/fuel/payments", headers=h, json={
        "pay_date": D.isoformat(), "invoice_ids": [inv_id],
    }).status_code == 422
    assert client.delete(f"/api/v2/fuel/payments/{pay['id']}", headers=h).status_code == 200
    assert client.get("/api/v2/fuel/payments/open", headers=h).json()["invoices"][0]["id"] == inv_id
    with db_session():
        actions = {a.action for a in db.session.query(OperatorAuditLog).filter(
            OperatorAuditLog.target_type.in_(("fuel_payment", "fuel_card_fee")))}
    assert actions == {"set_fuel_card_fee", "add_fuel_fee", "create_fuel_payment",
                       "delete_fuel_payment"}


def test_reading_needs_the_switch_and_writing_the_box(client, test_store_id):
    set_store_modules(test_store_id, "fuel_book", enabled=False)
    h = _h(login_admin(client, test_store_id))
    assert client.get("/api/v2/fuel/payments/open", headers=h).status_code == 404
    _flag_on(test_store_id)
    _c, jwt_ = make_employee_client(test_store_id, permissions={"fuel_invoices": {"read": True}})
    assert client.get("/api/v2/fuel/payments/open", headers=_h(jwt_)).status_code == 200
    assert client.post("/api/v2/fuel/payments/fees", headers=_h(jwt_), json={
        "day": D.isoformat(), "fee_cents": 1,
    }).status_code == 403
