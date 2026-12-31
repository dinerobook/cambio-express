"""Fuel invoices (owner, 2026-12-15).

The store types the jobber's invoice: per tank grade, net gallons and
the line's amount (no fee breakdown — the total). The invoices'
gallons are the Fuel book's Delivered for their date, unless a person
typed another number; cost per gallon = amount / gallons.
"""
from __future__ import annotations

from datetime import date, timedelta

from api.Modules.Fuel.Models import FuelInvoice, FuelInvoiceLine
from api.Modules.Fuel.Services import fuel_day
from api.Modules.Fuel.Services.invoices import (
    FuelInvoiceError, create_invoice, update_invoice,
)
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Fuel.test_fuel_book import (
    _fgm, _flag_on, _grades, _h, _line, _stick, _store,
)

D = date(2026, 11, 11)
URL = "/api/v2/fuel/invoices"


def _invoice(store_id, grade_id, gallons=7450, cents=2_123_250, day=D, **kw):
    inv = create_invoice(db.session, store_id, {
        "invoice_date": day, "payee": "Acme Fuel",
        "invoice_no": "IN-100200" if day == D else f"IN-{day}-{grade_id}",
        "bol_no": "B-1", "lines": [{"grade_id": grade_id, "net_gallons": gallons,
                                    "amount_cents": cents}],
        **kw,
    }, user_id=None)
    db.session.commit()
    return inv


def test_an_invoice_is_the_days_delivered():
    """The same day as test_a_delivery_adds_to_the_tank, with the
    7,450 gallons coming from the invoice instead of being typed."""
    with db_session():
        sid = _store("fi-delivered")
        reg, _plus, _sup = _grades(sid)
        _fgm(sid, D, {"001": [(320.125, 108_250)], "002": [(48.52, 18_700)]})
        _stick(sid, D - timedelta(days=1), reg, 1100, 17.5)
        _stick(sid, D, reg, 8285, 77.5)
        _invoice(sid, reg)
        r = _line(fuel_day(db.session, sid, D), reg)
    assert r.delivered_gallons is None          # nobody typed it
    assert r.invoice_gallons == 7450
    assert r.invoice_cost_per_gallon_cents == 285   # 21,232.50 / 7,450
    assert r.books_gallons == 8197.852
    assert r.over_short_gallons == 87.148


def test_a_typed_delivered_is_kept_over_the_invoice():
    with db_session():
        sid = _store("fi-typed")
        reg, _plus, _sup = _grades(sid)
        _stick(sid, D - timedelta(days=1), reg, 1100)
        _invoice(sid, reg)
        _stick(sid, D, reg, 8000, delivered_gallons=7400)
        r = _line(fuel_day(db.session, sid, D), reg)
        assert r.delivered_gallons == 7400
        assert r.books_gallons == 1100 + 7400
        # Typing the invoice's own figure back follows the invoice.
        _stick(sid, D, reg, 8000, delivered_gallons=7450)
        assert _line(fuel_day(db.session, sid, D), reg).delivered_gallons is None


def test_a_later_day_carries_the_invoiced_delivery():
    """A day nobody stuck carries the book through an invoiced day."""
    with db_session():
        sid = _store("fi-carry")
        reg, _plus, _sup = _grades(sid)
        _stick(sid, D - timedelta(days=1), reg, 1000)
        _invoice(sid, reg, gallons=500, cents=150_000)
        r = _line(fuel_day(db.session, sid, D + timedelta(days=1)), reg)
        assert r.opening_estimated and r.opening_gallons == 1500


def test_bad_invoices_are_refused():
    with db_session():
        sid = _store("fi-bad")
        reg, plus, _sup = _grades(sid)
        other = _store("fi-bad-other")
        other_reg, _p, _s = _grades(other)
        for lines in (
            [],                                                     # no grade
            [{"grade_id": plus, "net_gallons": 10}],                # a blend
            [{"grade_id": other_reg, "net_gallons": 10}],           # not ours
            [{"grade_id": reg, "net_gallons": 0}],                  # no gallons
            [{"grade_id": reg, "net_gallons": 5}, {"grade_id": reg, "net_gallons": 5}],
            [{"grade_id": reg, "net_gallons": 5, "amount_cents": -1}],
        ):
            try:
                create_invoice(db.session, sid, {"invoice_date": D, "lines": lines},
                               user_id=None)
            except FuelInvoiceError:
                db.session.rollback()
            else:
                raise AssertionError(f"accepted {lines!r}")


def test_editing_replaces_the_lines():
    with db_session():
        sid = _store("fi-edit")
        reg, _plus, sup = _grades(sid)
        inv = _invoice(sid, reg)
        update_invoice(db.session, sid, inv.id, {
            "invoice_date": D, "payee": "Acme Fuel",
            "lines": [{"grade_id": sup, "net_gallons": 993, "amount_cents": 300_000}],
        }, user_id=None)
        db.session.commit()
        lines = db.session.query(FuelInvoiceLine).filter_by(invoice_id=inv.id).all()
        assert [(int(x.grade_id), x.net_gallons) for x in lines] == [(sup, 993)]


def test_the_routes(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    _flag_on(test_store_id)
    with db_session():
        reg, _plus, sup = _grades(test_store_id)
    h = _h(login_admin(client, test_store_id))
    body = {
        "invoice_date": D.isoformat(), "payee": "Acme Fuel", "invoice_no": "IN-1",
        "bol_no": "B-9", "lines": [
            {"grade_id": reg, "net_gallons": 7450, "amount_cents": 2_123_250},
            {"grade_id": sup, "net_gallons": 993, "amount_cents": 330_000},
        ],
    }
    made = client.post(URL, headers=h, json=body)
    assert made.status_code == 201, made.text
    inv = made.json()["invoice"]
    assert inv["total_cents"] == 2_453_250 and inv["gallons"] == 8443
    assert inv["lines"][0]["grade_name"] == "Regular"
    assert inv["lines"][0]["cost_per_gallon_cents"] == 285

    listed = client.get(f"{URL}?q=ac", headers=h).json()
    assert listed["total"] == 1 and listed["rows"][0]["id"] == inv["id"]
    assert client.get(f"{URL}?q=zz9", headers=h).json()["total"] == 0

    day = client.get(f"/api/v2/fuel/day/{D.isoformat()}", headers=h).json()
    line = next(x for x in day["lines"] if x["grade_id"] == reg)
    assert line["invoice_gallons"] == 7450

    edited = client.put(f"{URL}/{inv['id']}", headers=h, json={**body, "lines": body["lines"][:1]})
    assert edited.status_code == 200 and edited.json()["invoice"]["gallons"] == 7450
    assert client.post(URL, headers=h, json={**body, "lines": []}).status_code == 422
    assert client.post(URL, headers=h, json={**body, "invoice_date": "2026-13-01"}).status_code == 422
    # Editing an invoice does not delete one: that box is off until the
    # platform turns it on for the store.
    assert client.delete(f"{URL}/{inv['id']}", headers=h).status_code == 403
    give_admin_boxes(test_store_id, "fuel_invoices.delete")
    assert client.delete(f"{URL}/{inv['id']}", headers=h).status_code == 200
    assert client.delete(f"{URL}/{inv['id']}", headers=h).status_code == 404
    with db_session():
        actions = {a.action for a in db.session.query(OperatorAuditLog).filter_by(
            target_type="fuel_invoice")}
        assert actions == {"create_fuel_invoice", "update_fuel_invoice", "delete_fuel_invoice"}
        assert db.session.query(FuelInvoice).count() == 0


def test_the_routes_need_the_switch_and_the_box(client, test_store_id):
    set_store_modules(test_store_id, "fuel_book", enabled=False)
    h = _h(login_admin(client, test_store_id))
    assert client.get(URL, headers=h).status_code == 404
    _flag_on(test_store_id)
    _c, jwt_ = make_employee_client(test_store_id, permissions={"fuel_invoices": {"read": True}})
    assert client.get(URL, headers=_h(jwt_)).status_code == 200
    assert client.post(URL, headers=_h(jwt_), json={
        "invoice_date": D.isoformat(), "lines": [{"grade_id": 1, "net_gallons": 1}],
    }).status_code == 403
