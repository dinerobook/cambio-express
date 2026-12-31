"""The Transactions page's Items view: every line sold
(``GET /posimport/transaction-lines``).

Synthetic fixtures only — never real Gilbarco journal data. The rules
under test:

* only tickets that count are listed (sales and refunds, never a void
  ticket, a no-sale or a superseded prepay deposit), and a voided line
  is never summed — it has its own "voided" view;
* Passport's ActualSalesPrice is the line's amount, so the unit sold at
  is amount / quantity and "below regular" compares against
  regular × quantity;
* cost and margin come from the store's price book, and only where it
  holds a cost.
"""
from datetime import date, datetime

import pytest

from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import (
    PosMerchandiseMap, PosTransaction, PosTransactionLine,
)
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

DAY = date(2025, 12, 8)
URL = "/api/v2/posimport/transaction-lines"


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, store_id):
    return _headers(login_admin(client, store_id))


def _ticket(store_id, *, no, kind="sale", hour=12, superseded=False, lines=()):
    txn = PosTransaction(
        store_id=store_id, business_date=DAY, source_file=f"PJR-{no}.xml",
        kind=kind, register_id="1", cashier_id="91", till_id="7",
        transaction_no=no, event_sequence_id="1",
        started_at=datetime(2025, 12, 8, hour, 0, 0),
        ended_at=datetime(2025, 12, 8, hour, 0, 5),
        # Never shown: the event's own end time is (owner, 2026-11-20).
        receipt_at=datetime(2025, 12, 8, hour, 59, 59),
        superseded=superseded,
    )
    db.session.add(txn)
    db.session.flush()
    for seq, spec in enumerate(lines, 1):
        db.session.add(PosTransactionLine(
            transaction_id=txn.id, store_id=store_id, business_date=DAY,
            line_seq=seq, status=spec.get("status", "normal"),
            pos_code=spec.get("pos_code", ""),
            description=spec["description"],
            merchandise_code=spec.get("merch", "10"),
            quantity=spec.get("qty", 1.0),
            amount_cents=spec.get("amount", 0),
            actual_price_cents=spec.get("amount", 0),
            regular_price_cents=spec.get("regular", 0),
            is_fuel=spec.get("fuel", False),
            gallons=spec.get("gallons", 0.0),
        ))
    db.session.flush()
    return txn.id


@pytest.fixture()
def day(client, test_store_id):
    with db_session():
        dept = Department(store_id=test_store_id, name="Beverages")
        db.session.add(dept)
        db.session.flush()
        db.session.add(PosMerchandiseMap(
            store_id=test_store_id, merchandise_code="10", department_id=dept.id,
        ))
        db.session.add(PriceBookItem(
            store_id=test_store_id, pos_code="611269001303", name="Red Bull",
            price_cents=399, cost_cents=250,
        ))
        _ticket(test_store_id, no="100", hour=9, lines=[
            # Two for $6 against $3.99 each: sold below regular.
            {"pos_code": "611269001303", "description": "RED BULL", "qty": 2,
             "amount": 600, "regular": 399},
            # Two tacos at shelf price: ActualSalesPrice is the line's $6.98.
            {"pos_code": "28", "description": "BREAKFAST TACOS", "qty": 2,
             "amount": 698, "regular": 349, "merch": "28"},
        ])
        _ticket(test_store_id, no="101", hour=10, lines=[
            {"description": "NOVELTY", "amount": 600, "merch": "40"},
            {"pos_code": "111", "description": "VOIDED CHIPS", "status": "cancel",
             "amount": 0, "regular": 199},
        ])
        _ticket(test_store_id, no="102", hour=11, lines=[
            {"description": "UNLEAD PLS", "fuel": True, "amount": 3000,
             "qty": 10.0, "gallons": 10.0, "merch": "1"},
        ])
        # Never listed: a whole voided ticket, a superseded deposit.
        _ticket(test_store_id, no="103", kind="void", hour=12, lines=[
            {"pos_code": "222", "description": "VOID TICKET ITEM", "amount": 999},
        ])
        _ticket(test_store_id, no="104", hour=13, superseded=True, lines=[
            {"description": "PREPAY DEPOSIT", "fuel": True, "amount": 2000},
        ])
        db.session.commit()


def _get(client, headers, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(
        f"{URL}?start={DAY.isoformat()}&end={DAY.isoformat()}"
        + (f"&{query}" if query else ""),
        headers=headers,
    )


def test_lists_only_lines_that_sold_on_tickets_that_count(client, test_store_id, day):
    resp = _get(client, _admin(client, test_store_id))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [r["description"] for r in body["rows"]] == [
        "UNLEAD PLS", "NOVELTY", "BREAKFAST TACOS", "RED BULL",
    ]
    assert body["total"] == 4
    # $6.00 + $6.98 + $6.00 + $30.00 — never the void ticket, the
    # superseded deposit or the voided chips.
    assert body["total_amount"] == pytest.approx(48.98)
    # 2 + 2 + 1 units; the 10 gallons of fuel apart.
    assert body["total_quantity"] == pytest.approx(5.0)
    assert body["total_gallons"] == pytest.approx(10.0)


def test_unit_price_is_amount_over_quantity(client, test_store_id, day):
    rows = {r["description"]: r for r in _get(client, _admin(client, test_store_id)).json()["rows"]}
    tacos = rows["BREAKFAST TACOS"]
    assert (tacos["unit_price"], tacos["regular_price"], tacos["below_regular"]) == (3.49, 3.49, False)
    bull = rows["RED BULL"]
    assert (bull["unit_price"], bull["regular_price"], bull["below_regular"]) == (3.0, 3.99, True)
    assert rows["RED BULL"]["department_name"] == "Beverages"
    assert rows["BREAKFAST TACOS"]["department_name"] == ""


def test_below_regular_view(client, test_store_id, day):
    body = _get(client, _admin(client, test_store_id), show="below_regular").json()
    assert [r["description"] for r in body["rows"]] == ["RED BULL"]


def test_department_key_view_leaves_scanned_items_and_fuel_out(
    client, test_store_id, day,
):
    body = _get(client, _admin(client, test_store_id), show="department_key").json()
    assert [r["description"] for r in body["rows"]] == ["NOVELTY"]


def test_voided_view_lists_cancelled_lines_at_their_price(client, test_store_id, day):
    body = _get(client, _admin(client, test_store_id), show="voided").json()
    assert [r["description"] for r in body["rows"]] == ["VOIDED CHIPS"]
    row = body["rows"][0]
    assert (row["status"], row["amount"], row["unit_price"]) == ("cancel", 1.99, 1.99)
    assert row["cost"] is None
    # Passport writes 0 as a voided item's amount: the total is what it
    # rang at.
    assert body["total_amount"] == pytest.approx(1.99)


def test_cost_and_margin_come_from_the_price_book(client, test_store_id, day):
    body = _get(client, _admin(client, test_store_id)).json()
    rows = {r["description"]: r for r in body["rows"]}
    # $2.50 cost × 2 against $6.00: $1.00 profit, 16.67 %.
    assert rows["RED BULL"]["cost"] == pytest.approx(5.0)
    assert rows["RED BULL"]["margin_pct"] == pytest.approx(16.67)
    assert rows["BREAKFAST TACOS"]["cost"] is None
    assert rows["BREAKFAST TACOS"]["margin_pct"] is None
    assert body["total_cost"] == pytest.approx(5.0)
    assert body["costed_amount"] == pytest.approx(6.0)


def test_department_filter_and_its_choices(client, test_store_id, day):
    h = _admin(client, test_store_id)
    body = _get(client, h, department="10").json()
    assert {r["description"] for r in body["rows"]} == {"RED BULL"}
    # Every number rung in the range, mapped or not: the named ones
    # first, then the unmapped by number (the page shows "Dept 28").
    assert body["departments"] == [
        {"code": "10", "name": "Beverages"},
        {"code": "1", "name": ""},
        {"code": "28", "name": ""},
        {"code": "40", "name": ""},
    ]
    # An unmapped number filters like a mapped one.
    body = _get(client, h, department="28").json()
    assert [r["description"] for r in body["rows"]] == ["BREAKFAST TACOS"]


def test_a_department_switched_off_long_ago_is_not_in_the_filter(
    client, test_store_id, day,
):
    """While a department could be switched off (before 2026-12-10) it
    kept its register number: it is deleted, and the number is not set
    up. Not offered at all once nothing was rung under it."""
    with db_session():
        for name, code in (("Old snacks", "28"), ("Old candy", "99")):
            dept = Department(store_id=test_store_id, name=name, is_active=False)
            db.session.add(dept)
            db.session.flush()
            db.session.add(PosMerchandiseMap(
                store_id=test_store_id, merchandise_code=code, department_id=dept.id,
            ))
        db.session.commit()
    body = _get(client, _admin(client, test_store_id)).json()
    assert body["departments"] == [
        {"code": "10", "name": "Beverages"},
        {"code": "1", "name": ""},
        {"code": "28", "name": ""},
        {"code": "40", "name": ""},
    ]


def test_department_choices_stay_inside_the_range(client, test_store_id, day):
    """A number rung only on another day is not offered."""
    with db_session():
        txn_id = _ticket(test_store_id, no="105", lines=[
            {"description": "OTHER DAY", "amount": 100, "merch": "77"},
        ])
        db.session.query(PosTransactionLine).filter_by(
            transaction_id=txn_id,
        ).update({"reporting_date": date(2025, 12, 1)})
        db.session.commit()
    codes = [d["code"] for d in _get(client, _admin(client, test_store_id)).json()["departments"]]
    assert "77" not in codes


# ── A return nets out (Passport keeps its quantity PLUS) ────────────


@pytest.fixture()
def with_return(client, test_store_id):
    """Sell 2 Red Bulls at $5 (cost $3), then return one: the minus
    line keeps quantity 1, only its amount is minus."""
    with db_session():
        db.session.add(PriceBookItem(
            store_id=test_store_id, pos_code="611269001303", name="Red Bull",
            price_cents=500, cost_cents=300,
        ))
        _ticket(test_store_id, no="200", hour=9, lines=[
            {"pos_code": "611269001303", "description": "RED BULL", "qty": 2,
             "amount": 1000, "regular": 500},
        ])
        _ticket(test_store_id, no="201", kind="refund", hour=10, lines=[
            {"pos_code": "611269001303", "description": "RED BULL", "qty": 1,
             "amount": -500, "regular": 500},
        ])
        db.session.commit()


def test_a_returned_item_is_taken_off_units_and_cost(client, test_store_id, with_return):
    body = _get(client, _admin(client, test_store_id)).json()
    # 2 sold − 1 back = 1 unit, $5.00; cost $6.00 − $3.00 = $3.00.
    assert body["total_quantity"] == pytest.approx(1.0)
    assert body["total_amount"] == pytest.approx(5.0)
    assert body["total_cost"] == pytest.approx(3.0)
    assert body["costed_amount"] == pytest.approx(5.0)
    # ($5 − $3) / $5 = 40 %, the same as one sold at the shelf price.
    margin = (body["costed_amount"] - body["total_cost"]) / body["costed_amount"]
    assert margin == pytest.approx(0.40)


def test_a_returned_line_reads_minus_with_a_sales_margin(client, test_store_id, with_return):
    rows = _get(client, _admin(client, test_store_id)).json()["rows"]
    back = next(r for r in rows if r["amount"] < 0)
    assert back["quantity"] == pytest.approx(-1.0)
    assert back["unit_price"] == pytest.approx(5.0)
    assert back["cost"] == pytest.approx(-3.0)
    assert back["margin_pct"] == pytest.approx(40.0)
    assert back["below_regular"] is False
    sold = next(r for r in rows if r["amount"] > 0)
    assert (sold["quantity"], sold["cost"], sold["margin_pct"]) == (2.0, 6.0, 40.0)


def test_search_matches_description_or_scan_code(client, test_store_id, day):
    h = _admin(client, test_store_id)
    assert [r["description"] for r in _get(client, h, q="taco").json()["rows"]] == ["BREAKFAST TACOS"]
    assert [r["description"] for r in _get(client, h, q="6112690").json()["rows"]] == ["RED BULL"]


def test_sort_by_amount(client, test_store_id, day):
    rows = _get(client, _admin(client, test_store_id), sort="amount", dir="asc").json()["rows"]
    assert [r["amount"] for r in rows] == [6.0, 6.0, 6.98, 30.0]


@pytest.mark.parametrize("params", [
    {"show": "lottery"},
    {"start": "2025-12-09"},
    {"start": "2025-01-01"},
    {"dir": "sideways"},
])
def test_bad_queries_are_refused(client, test_store_id, params):
    query = {"start": DAY.isoformat(), "end": DAY.isoformat(), **params}
    resp = client.get(
        URL + "?" + "&".join(f"{k}={v}" for k, v in query.items()),
        headers=_admin(client, test_store_id),
    )
    assert resp.status_code == 422


def test_another_stores_lines_never_show(client, test_store_id, day):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="other-lines", email="o@x.test",
                      plan="pro", is_active=True)
        db.session.add(other)
        db.session.flush()
        _ticket(other.id, no="900", lines=[
            {"pos_code": "999", "description": "NOT YOURS", "amount": 100},
        ])
        db.session.commit()
    rows = _get(client, _admin(client, test_store_id)).json()["rows"]
    assert "NOT YOURS" not in {r["description"] for r in rows}


def test_a_cashier_with_read_access_sees_the_items(client, test_store_id, day):
    emp_client, token = make_employee_client(test_store_id)
    assert _get(emp_client, _headers(token)).status_code == 200


def test_without_day_close_read_the_items_are_refused(client, test_store_id, day):
    emp_client, token = make_employee_client(test_store_id, permissions={
        "day_close": {"create": False, "read": False, "update": False, "delete": False},
    })
    assert _get(emp_client, _headers(token)).status_code == 403


def test_anonymous_is_rejected(client):
    assert _get(client, {}).status_code == 401


def test_a_past_sale_keeps_the_cost_of_its_day(client, test_store_id):
    """Bought at $2 from 1 December and at $3 from the 9th: a sale of
    the 8th is costed at $2, whatever the item costs now."""
    from api.Modules.Catalog.Models import ItemCost
    with db_session():
        item = PriceBookItem(
            store_id=test_store_id, pos_code="611269001303", name="Red Bull",
            price_cents=500, cost_cents=300,
        )
        db.session.add(item)
        db.session.flush()
        for day, cents in ((1, 200), (9, 300)):
            db.session.add(ItemCost(
                store_id=test_store_id, item_id=item.id,
                from_date=date(2025, 12, day), cost_cents=cents,
            ))
        item_id = item.id
        _ticket(test_store_id, no="300", hour=9, lines=[
            {"pos_code": "611269001303", "description": "RED BULL", "qty": 2,
             "amount": 1000, "regular": 500},
        ])
        db.session.commit()
    url = f"{URL}?start={DAY}&end={DAY}"
    h = _admin(client, test_store_id)
    body = client.get(url, headers=h).json()
    assert (body["total"], body["total_cost"], body["rows"][0]["cost"]) == (1, 4.0, 4.0)
    # A sale before the first cost we know takes that one; two costs of
    # one day are one row, the last.
    with db_session():
        db.session.query(ItemCost).filter_by(cost_cents=200).delete()
        db.session.add(ItemCost(
            store_id=test_store_id, item_id=item_id,
            from_date=date(2025, 12, 9), cost_cents=350,
        ))
        db.session.commit()
    body = client.get(url, headers=h).json()
    assert (body["total"], body["total_cost"]) == (1, 6.0)
