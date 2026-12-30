"""The vendor's discount and the retail price on an invoice line (owner,
2026-12-29), the vendor's own number for an item, and the first count on
Add item. Every case and what is right: ``api/Modules/Catalog/
SCENARIOS.md``.
"""
import importlib.util
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests._app import db, db_session
from tests.conftest import make_employee_client
from api.Core.Clock import utc_now
from tests.Modules.Catalog.test_verify import (  # noqa: F401
    API, _add, _as_sent, _call, _count, _department, _item, _line, _new,
    _new_line, _on_hand, _put, day, h, vendor,
)

CASE = {"buy_unit": "case", "units_per_case": 24}


def _cased(item, quantity=1, cost=45.6, discount=2.4, **more):
    return _line(item, quantity, cost, discount=discount, **{**CASE, **more})


def _case_of(client, h, item):
    now = _item(client, h, item)
    return now["case_size"], now["case_cost"], now["case_discount"], now["cost"]


def _price(client, h, item):
    return _item(client, h, item)["price"]


def _checks(client, h):
    """What Prices to check has: the costs that went up, the prices the
    register does not have."""
    got = _call(client, h, "get", "/price-checks")
    return [r["name"] for r in got["costs_up"]], [r["name"] for r in got["at_register"]]


def _group(client, h, *items, price=2.0, name="20 oz soda"):
    group = _call(client, h, "post", "/price-groups", 201, name=name)["price_group"]
    _call(client, h, "post", f"/price-groups/{group['id']}/items",
          add=[i["id"] for i in items], price=price)
    return group


def _employee(store_id, suffix="buyer", **more):
    client, token = make_employee_client(store_id, username_suffix=suffix, permissions={
        "purchases": {"read": True, "create": True, "update": True},
        "purchases_verify": {"update": True}, **more,
    })
    return client, {"Authorization": f"Bearer {token}"}


# ── The vendor's discount ──────────────────────────────────


def test_a_discount_is_its_own_and_comes_off_the_total(client, h, vendor, day):
    cola = _add(client, h, "1", cost=1.6)
    bill = _new(client, h, vendor, day(), _cased(cola, 2), verify=True)
    [line] = bill["lines"]
    assert (line["unit_cost"], line["discount"], line["line_total"]) == (45.6, 2.4, 86.4)
    assert bill["total"] == 86.4
    assert _case_of(client, h, cola) == (24, 45.6, 2.4, 1.8)
    # The next invoice starts with both.
    assert (line["item_case_cost"], line["item_case_discount"]) == (45.6, 2.4)


def test_a_discount_on_one_says_nothing_of_the_case(client, h, vendor, day):
    cola = _add(client, h, "1", case_size=24, case_cost=26, case_discount=2)
    bill = _new(client, h, vendor, day(),
                _line(cola, 5, 1.5, discount=0.25), verify=True)
    assert bill["total"] == 6.25
    assert _case_of(client, h, cola) == (24, 26, 2, 1.25)


def test_a_discount_on_half_a_case(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _cased(cola, 0.5), verify=True)
    assert bill["total"] == 21.6
    assert _case_of(client, h, cola) == (24, 45.6, 2.4, 1.8)


def test_the_papers_total_stands_beside_a_discount(client, h, vendor, day):
    cola = _add(client, h, "1")
    # Three cases for 100.00: 33.33 each, and 2.00 were off each.
    bill = _new(client, h, vendor, day(),
                _cased(cola, 3, 35.33, 2, line_total=100), verify=True)
    assert (bill["total"], bill["lines"][0]["line_total"]) == (100, 100)
    assert _case_of(client, h, cola) == (24, 35.33, 2, 1.39)


@pytest.mark.parametrize("cost, discount, code", [(5, 5.01, 422), (5, 5, 201), (0, 1, 422)])
def test_a_discount_is_never_more_than_the_cost(
    client, h, vendor, day, cost, discount, code,
):
    cola = _add(client, h, "1")
    resp = client.post(f"{API}/invoices", headers=h, json={
        "vendor_id": vendor, "invoice_number": "1", "invoice_date": day(),
        "lines": [_line(cola, 1, cost, discount=discount)],
    })
    assert resp.status_code == code
    if code == 422:
        assert "The discount is more than the cost." in resp.text


def test_all_of_it_off_is_free_goods(client, h, vendor, day):
    cola = _add(client, h, "1", cost=1.6)
    bill = _new(client, h, vendor, day(), _cased(cola, 1, 24, 24), verify=True)
    assert (bill["total"], _item(client, h, cola)["cost"]) == (0, 1.6)


def test_a_discount_comes_back_as_it_was(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _cased(cola, 2), verify=True)
    again = _put(client, h, bill, **_as_sent(bill))
    assert again["verified_at"] == bill["verified_at"]
    assert again["lines"][0]["discount"] == 2.4


def test_a_discount_corrected_after_verify(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _cased(cola, 2), verify=True)
    # 45.60 less 2.40, or 46.00 less 2.80: the same money, another paper.
    changed = _put(client, h, bill, lines=[_cased(cola, 2, 46, 2.8)])
    assert (changed["total"], changed["verified_at"]) == (86.4, None)
    _put(client, h, bill, lines=[_cased(cola, 2, 46, 6)], verify=True)
    # The discount alone, under the total somebody typed from the paper.
    changed = _put(client, h, bill, lines=[_cased(cola, 2, 46, 5, line_total=80)])
    assert (changed["total"], changed["verified_at"]) == (80, None)
    assert _case_of(client, h, cola) == (24, 45.6, 2.4, 1.8)


def test_an_older_line_has_no_discount(client, h, vendor, day):
    """The page before 2026-12-29 sends no such field."""
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(cola, 2, 1.5), verify=True)
    assert (bill["lines"][0]["discount"], bill["total"]) == (0, 3)
    assert _put(client, h, bill, **_as_sent(bill))["verified_at"]


def test_the_discount_column(monkeypatch):
    path = (Path(__file__).resolve().parents[3] / "alembic" / "versions"
            / "b8d2f6a4c1e9_invoice_line_discount.py")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    line = "retail_purchase_invoice_line"
    with sa.create_engine("sqlite://").begin() as conn:
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(conn)))
        module.upgrade()            # no such table yet: nothing to do
        conn.execute(sa.text(
            f"CREATE TABLE {line} (id INTEGER PRIMARY KEY, unit_cost_cents BIGINT)"))
        conn.execute(sa.text(f"INSERT INTO {line} VALUES (1, 2040)"))
        module.upgrade()
        module.upgrade()
        read = f"SELECT unit_cost_cents, discount_cents FROM {line}"
        assert [tuple(r) for r in conn.execute(sa.text(read))] == [(2040, 0)]
        module.downgrade()
        assert [c["name"] for c in sa.inspect(conn).get_columns(line)] == [
            "id", "unit_cost_cents"]


def test_a_new_items_discount_is_the_items(client, h, vendor, day):
    bill = _new(client, h, vendor, day(), _new_line(
        "070000000012", "Spark", 2.49, unit_cost=24, discount=6,
        buy_unit="case", units_per_case=12), verify=True)
    item = {"id": bill["lines"][0]["item_id"]}
    assert _case_of(client, h, item) == (12, 24, 6, 1.5)
    assert _price(client, h, item) == 2.49


def test_sent_back_with_a_discount(client, h, vendor, day):
    cola = _add(client, h, "1", cost=1.6)
    bill = _new(client, h, vendor, day(),
                _cased(cola, 1, is_return=True), verify=True)
    assert (bill["total"], _item(client, h, cola)["cost"]) == (-43.2, 1.6)


# ── The retail price ───────────────────────────────────────


def test_a_price_nobody_touched_stays(client, h, vendor, day):
    cola = _add(client, h, "1", cost=1.6)
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.8), verify=True)
    assert bill["lines"][0]["new_price"] is None
    assert _price(client, h, cola) == 2
    assert _checks(client, h) == (["Item 1"], [])


def test_a_price_typed_on_the_invoice_is_the_items_at_verify(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.Audit.Models import OperatorAuditLog
    from api.Modules.Catalog.Models import PriceBookItem
    cola = _add(client, h, "1", cost=1.6)
    with db_session():
        item = db.session.get(PriceBookItem, cola["id"])
        item.register_price_cents, item.register_price_at = 200, utc_now()
        db.session.commit()
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.8, new_price=2.29))
    line = bill["lines"][0]
    assert (line["new_price"], line["item_price"]) == (2.29, 2)
    assert _price(client, h, cola) == 2             # saved, not verified
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert (saved["prices_changed"], saved["prices_to_check"]) == (1, 0)
    assert saved["prices_at_register"] == 1
    line = saved["invoice"]["lines"][0]
    assert (line["new_price"], line["item_price"]) == (None, 2.29)
    now = _item(client, h, cola)
    assert (now["price"], now["cost"], now["price_to_check"]) == (2.29, 1.8, False)
    # Decided; and to be typed at the register, which sold it at 2.00.
    assert _checks(client, h) == ([], ["Item 1"])
    top = _call(client, h, "get", f"/items/{cola['id']}/changes")["rows"][0]
    assert (top["price"], top["source"]) == (2.29, "invoice")
    assert top["user_name"] == saved["invoice"]["verified_by"] != ""
    with db_session():
        said = db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, action="verify_purchase_invoice",
        ).order_by(OperatorAuditLog.id.desc()).first().summary
    assert said.endswith(", 1 new price")


def test_the_price_of_a_group_is_every_items(client, h, vendor, day):
    cola, lime, water = (_add(client, h, code, cost=1.6) for code in "123")
    _group(client, h, cola, lime)
    saved = _call(client, h, "post", "/invoices", 201, vendor_id=vendor,
                  invoice_number="1", invoice_date=day(), verify=True,
                  lines=[_line(cola, 1, 1.8, new_price=2.29)])
    line = saved["invoice"]["lines"][0]
    assert line["item_price_group_name"] == "20 oz soda"
    # The register never sold one: on no list of what to change there.
    assert (saved["prices_changed"], saved["prices_at_register"]) == (2, 0)
    assert _checks(client, h) == ([], [])
    assert [_price(client, h, i) for i in (cola, lime, water)] == [2.29, 2.29, 2]


def test_a_group_price_the_register_gave_one_of_them_meanwhile(client, h, vendor, day):
    """Typed for the group, not verified yet, and the cola sells at it."""
    from api.Modules.Catalog.Models import PriceBookItem
    cola, lime = (_add(client, h, code, cost=1.6) for code in "12")
    _group(client, h, cola, lime)
    line = _line(cola, 1, 1.8, new_price=2.29)
    bill = _new(client, h, vendor, day(), line)
    with db_session():
        db.session.get(PriceBookItem, cola["id"]).price_cents = 229
        db.session.commit()
    assert [_price(client, h, i) for i in (cola, lime)] == [2.29, 2]
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", lines=[line], verify=True)
    assert saved["prices_changed"] == 1
    assert [_price(client, h, i) for i in (cola, lime)] == [2.29, 2.29]
    assert _checks(client, h) == ([], [])


@pytest.mark.parametrize("grouped", [False, True])
def test_two_lines_of_one_item_have_one_price(client, h, vendor, day, grouped):
    """The page keeps them the same; the last one sent is taken."""
    cola = _add(client, h, "1")
    other = _add(client, h, "2") if grouped else cola
    if grouped:
        _group(client, h, cola, other)
    saved = _call(client, h, "post", "/invoices", 201, vendor_id=vendor,
                  invoice_number="1", invoice_date=day(), verify=True, lines=[
                      _line(cola, 1, 1.5, new_price=2.19),
                      _line(other, 2, 1.5, new_price=2.29)])
    assert saved["prices_changed"] == (2 if grouped else 1)
    assert {_price(client, h, i) for i in (cola, other)} == {2.29}


@pytest.mark.parametrize("sent", [0, None])
def test_a_price_of_nothing_is_no_new_price(client, h, vendor, day, sent):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(),
                _line(cola, 1, 1.5, new_price=sent), verify=True)
    assert (bill["lines"][0]["new_price"], _price(client, h, cola)) == (None, 2)
    # A new item still needs one.
    waits = _new(client, h, vendor, day(), _new_line("99999", "Gum", sent))
    assert waits["new_items"] == 1
    _put(client, h, waits, 409, verify=True)


def test_an_item_the_cashier_prices_takes_none(client, h, vendor, day):
    ham = _add(client, h, "1", price=0, price_required=True)
    bill = _new(client, h, vendor, day(), _line(ham, 1, 1.5, new_price=3))
    assert (bill["lines"][0]["new_price"], bill["lines"][0]["item_price"]) == (None, None)
    # So does one that became such an item while its price waited.
    cola = _add(client, h, "2")
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.5, new_price=3))
    _call(client, h, "put", f"/items/{cola['id']}", price_required=True)
    _put(client, h, bill, verify=True)
    assert _price(client, h, cola) == 2


def test_goods_sent_back_say_no_price(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(),
                _line(cola, 1, 1.5, new_price=3, is_return=True), verify=True)
    assert (bill["lines"][0]["new_price"], _price(client, h, cola)) == (None, 2)


def test_a_cartons_price_is_its_own(client, h, vendor, day):
    can = _add(client, h, "1", price=9, cost=8)
    roll = _add(client, h, "2", price=80, pack_of_item_id=can["id"], pack_units=10)
    _new(client, h, vendor, day(), _line(roll, 1, 85, new_price=99.99), verify=True)
    assert (_price(client, h, roll), _price(client, h, can)) == (99.99, 9)
    assert (_item(client, h, roll)["cost"], _item(client, h, can)["cost"]) == (85, 8.5)
    # Decided beside what the carton costs, not one can.
    assert _item(client, h, roll)["price_to_check"] is False


def test_a_carton_and_its_single_on_one_invoice(client, h, vendor, day):
    """One cost over both, 130.00 for 20 cans; the page is told what the
    carton holds, so the price is typed beside that cost."""
    can = _add(client, h, "1", cost=7, price=9)
    roll = _add(client, h, "2", cost=70, price=62,
                pack_of_item_id=can["id"], pack_units=10)
    bill = _new(client, h, vendor, day(),
                _line(roll, 1, 60, new_price=69.99), _line(can, 10, 7))
    assert {(n["item_id"], n["item_pack_of_item_id"], n["item_pack_units"])
            for n in bill["lines"]} == {
        (roll["id"], can["id"], 10), (can["id"], None, None)}
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert saved["prices_to_check"] == 0
    assert [_item(client, h, i)["cost"] for i in (roll, can)] == [65, 6.5]
    # It was decided at 65.00: from there on a rise is asked about.
    _new(client, h, vendor, day(), _line(roll, 1, 66), verify=True)
    assert _item(client, h, roll)["price_to_check"] is True


def test_a_price_waits_for_verify(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.5, new_price=2.29))
    kept = _put(client, h, bill, **_as_sent(bill, notes="tomorrow"))
    assert kept["lines"][0]["new_price"] == 2.29
    # Taken back before that day: the price stays as it is.
    sent = _as_sent(kept)
    sent["lines"][0]["new_price"] = None
    _put(client, h, bill, **sent, verify=True)
    assert _price(client, h, cola) == 2


def test_a_price_changed_elsewhere_meanwhile(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.5, new_price=2.29))
    _call(client, h, "put", f"/items/{cola['id']}", price=2.5)
    read = _call(client, h, "get", f"/invoices/{bill['id']}")["invoice"]["lines"][0]
    assert (read["new_price"], read["item_price"]) == (2.29, 2.5)
    _put(client, h, bill, verify=True)
    assert _price(client, h, cola) == 2.29


def test_a_price_is_said_once(client, h, vendor, day):
    cola, lime = _add(client, h, "1"), _add(client, h, "2")
    line = _line(cola, 1, 1.5, new_price=2.29)
    bill = _new(client, h, vendor, day(), line, verify=True)
    _call(client, h, "put", f"/items/{cola['id']}", price=2.5)
    # The very same lines again, a corrected quantity, one more item.
    _put(client, h, bill, lines=[line], verify=True)
    again = _put(client, h, bill, lines=[{**line, "quantity": 3}], verify=True)
    assert again["lines"][0]["new_price"] is None
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True, lines=[
        {**line, "quantity": 3}, _line(lime, 1, 1.5, new_price=1.99)])
    assert saved["prices_changed"] == 1
    assert (_price(client, h, cola), _price(client, h, lime)) == (2.5, 1.99)


def test_a_price_on_an_older_invoice(client, h, vendor, day):
    cola = _add(client, h, "1")
    _new(client, h, vendor, day(1), _line(cola, 1, 1.8), verify=True)
    _new(client, h, vendor, day(5), _line(cola, 1, 1.2, new_price=2.29), verify=True)
    now = _item(client, h, cola)
    # Typed beside $1.20, and it costs $1.80 today: 21%, not 48%.
    assert (now["cost"], now["price"], now["price_to_check"]) == (1.8, 2.29, True)


@pytest.mark.parametrize("older, price, asks", [
    (1.2, 1.5, True),   # sold at a loss today
    (1.79, 2.29, False),  # as good as today's cost
    (2.1, 2.29, False),  # it cost more then
])
def test_an_older_invoice_says_a_price_beside_its_own_cost(
    client, h, vendor, day, older, price, asks,
):
    cola = _add(client, h, "1", cost=1.8, price=2.5)
    _new(client, h, vendor, day(1), _line(cola, 1, 1.8), verify=True)
    late = _new(client, h, vendor, day(5), _line(cola, 1, older, new_price=price))
    saved = _call(client, h, "put", f"/invoices/{late['id']}", verify=True)
    # The message after Verify says it, though no cost changed.
    assert (saved["items_cost_updated"], saved["prices_to_check"]) == (0, int(asks))
    now = _item(client, h, cola)
    assert (now["cost"], now["price"]) == (1.8, price)
    assert now["price_to_check"] is asks
    assert _checks(client, h)[0] == ([cola["name"]] if asks else [])
    # Decided at the lower of the two: another rise is asked about.
    _new(client, h, vendor, day(), _line(cola, 1, 2.1), verify=True)
    assert _item(client, h, cola)["price_to_check"] is True


@pytest.mark.parametrize("price, goal, asks", [
    (1.59, None, True),   # the lime is sold at a loss
    (1.75, None, False),  # it makes less, which is what was asked for
    (1.75, 20, True),     # under its goal
    (2.49, 40, False),    # dearer: nobody has to look
])
def test_a_group_price_asks_for_the_item_nobody_saw(
    client, h, vendor, day, price, goal, asks,
):
    """The price is typed beside the cola's cost; the lime, on no line,
    takes it too and costs more."""
    cola = _add(client, h, "1", cost=1.2)
    lime = _add(client, h, "2", cost=1.7, margin_goal=goal)
    _group(client, h, cola, lime)
    before = _item(client, h, lime)["price_to_check"]
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.2, new_price=price))
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert (saved["prices_changed"], saved["prices_to_check"]) == (2, int(asks or before))
    assert _price(client, h, lime) == price
    assert _item(client, h, cola)["price_to_check"] is False
    assert _item(client, h, lime)["price_to_check"] is (asks or before)
    assert _checks(client, h)[0] == ([lime["name"]] if asks or before else [])
    if goal is None and not asks:
        # Decided with it: what it makes from here on is watched.
        _new(client, h, vendor, day(), _line(lime, 1, 1.74), verify=True)
        assert _item(client, h, lime)["price_to_check"] is True


@pytest.mark.parametrize("price, asks", [
    (1.45, True),    # cheaper still: it makes 17%, and had 33%
    (1.75, True),    # dearer, and still less than it had
    (1.80, False),   # what it had
    (2.49, False),
])
@pytest.mark.parametrize("free", [False, True])
def test_an_item_that_waits_for_a_look_waits_until_it_makes_as_much_again(
    client, h, vendor, day, price, asks, free,
):
    """The lime costs 1.20 since the last invoice and waits. A price typed
    for the cola, or for the lime beside a free case that says no cost, is
    no look at what the lime costs."""
    cola, lime = _add(client, h, "1", cost=1, price=1.5), \
        _add(client, h, "2", cost=1, price=1.5)
    _group(client, h, cola, lime, price=1.5)
    _new(client, h, vendor, day(3), _line(lime, 1, 1.2), verify=True)
    assert _checks(client, h)[0] == [lime["name"]]
    line = _line(lime, 1, 0, new_price=price) if free \
        else _line(cola, 1, 0.95, new_price=price)
    bill = _new(client, h, vendor, day(), line)
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert saved["prices_to_check"] == int(asks)
    assert _checks(client, h)[0] == ([lime["name"]] if asks else [])
    if asks:
        # And says what it did cost, not a figure nobody ever paid.
        [row] = _call(client, h, "get", "/price-checks")["costs_up"]
        assert (row["cost"], row["cost_was"]) == (1.2, 1)
        assert row["margin_was"] == pytest.approx(100 / 3, abs=.5)
    else:
        # Decided at what it costs now: the next rise is asked about.
        _new(client, h, vendor, day(), _line(lime, 1, 1.25), verify=True)
        assert _item(client, h, lime)["price_to_check"] is True


@pytest.mark.parametrize("prices, asks", [
    ((1.25, 1.50), True),    # back at the 20% it was waiting with
    ((1.35, 1.60), True),
    ((1.75, 1.60), True),
    ((1.75, 1.80), False),   # the third it made
    ((1.25, 1.99), False),
    ((1.25, 1.60, 1.75), True),
    ((1.75, 1.25, 1.81), False),
])
def test_an_item_waits_the_same_after_prices_one_after_the_other(
    client, h, vendor, day, prices, asks,
):
    """The lime made a third of its price, costs 1.20 for 1.00 and waits;
    each price is typed on an invoice that has only the cola."""
    cola, lime = _add(client, h, "1", cost=1, price=1.5), \
        _add(client, h, "2", cost=1, price=1.5)
    _group(client, h, cola, lime, price=1.5)
    _new(client, h, vendor, day(3), _line(lime, 1, 1.2), verify=True)
    for price in prices:
        _new(client, h, vendor, day(), _line(cola, 1, 0.95, new_price=price), verify=True)
    got = _call(client, h, "get", "/price-checks")["costs_up"]
    assert [(r["name"], r["price"], r["cost"], r["cost_was"]) for r in got] == (
        [(lime["name"], prices[-1], 1.2, 1)] if asks else [])


def test_a_group_price_for_an_item_that_never_had_one(client, h, vendor, day):
    cola = _add(client, h, "1", cost=1, price=0)
    bill = _new(client, h, vendor, day(), _line(cola, 1, 0, new_price=0.9))
    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert (saved["prices_changed"], saved["prices_to_check"]) == (1, 1)
    assert _checks(client, h)[0] == [cola["name"]]


def test_a_free_case_beside_a_paid_one_prices_by_both(client, h, vendor, day):
    """One costs $1.00 over the two lines, and the price typed on either
    is decided beside that."""
    cola = _add(client, h, "1", cost=1)
    _new(client, h, vendor, day(), _line(cola, 1, 2, new_price=1.49),
         _line(cola, 1, 2, discount=2, new_price=1.49), verify=True)
    now = _item(client, h, cola)
    assert (now["cost"], now["price"], now["price_to_check"]) == (1, 1.49, False)


def test_a_refused_verify_changes_no_price(client, h, vendor, day):
    cola = _add(client, h, "1")
    line = _line(cola, 1, 24, new_price=2.29, buy_unit="case")
    bill = _new(client, h, vendor, day(), line)
    _put(client, h, bill, 409, verify=True)             # how many in a case?
    _count(client, h, cola, 5)
    asked = _put(client, h, bill, 409, verify=True,
                 lines=[{**line, "units_per_case": 12}])
    assert asked["code"] == "counted_same_day"
    assert _price(client, h, cola) == 2


def test_who_may_not_change_prices_changes_none(client, h, vendor, day, test_store_id):
    cola = _add(client, h, "1")
    buyer, eh = _employee(test_store_id)
    reader, rh = _employee(test_store_id, "reader", catalog={"read": True})
    for who, theirs in ((buyer, eh), (reader, rh)):
        bill = _new(who, theirs, vendor, day(),
                    _line(cola, 1, 1.5, new_price=9), verify=True)
        assert bill["lines"][0]["new_price"] is None
        assert _price(client, h, cola) == 2
    # One typed by who may stays, whatever the other sends, and counts
    # when the other one verifies.
    bill = _new(client, h, vendor, day(), _line(cola, 1, 1.5, new_price=2.29))
    for sent in (None, 9):
        kept = _put(buyer, eh, bill, lines=[_line(cola, 2, 1.5, new_price=sent)])
        assert kept["lines"][0]["new_price"] == 2.29
    _put(buyer, eh, bill, verify=True)
    assert _price(client, h, cola) == 2.29
    # The one box it takes.
    may, mh = _employee(test_store_id, "may", catalog={"read": True, "update": True})
    _new(may, mh, vendor, day(), _line(cola, 1, 1.5, new_price=2.49), verify=True)
    assert _price(client, h, cola) == 2.49


def test_a_new_item_is_priced_by_who_verifies(client, h, vendor, day, test_store_id):
    buyer, eh = _employee(test_store_id)
    bill = _new(buyer, eh, vendor, day(), _new_line("99999", "Gum", 1.29), verify=True)
    assert _price(client, h, {"id": bill["lines"][0]["item_id"]}) == 1.29


def test_a_deleted_item_comes_back_at_the_price_typed(client, h, vendor, day):
    cola, lime = _add(client, h, "1"), _add(client, h, "2")
    bill = _new(client, h, vendor, day(),
                _line(cola, 1, 1.5, new_price=2.29), _line(lime, 1, 1.5))
    for item in (cola, lime):
        _call(client, h, "delete", f"/items/{item['id']}")
    read = _call(client, h, "get", f"/invoices/{bill['id']}")["invoice"]
    assert [(x["new_code"], x["new_price"]) for x in read["lines"]] == [
        ("1", 2.29), ("2", 2)]
    done = _put(client, h, bill, verify=True)
    assert [_price(client, h, {"id": x["item_id"]}) for x in done["lines"]] == [2.29, 2]


def test_a_deleted_item_that_also_goes_back_has_one_price(client, h, vendor, day):
    cola = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(cola, 2, 1.5, new_price=2.29),
                _line(cola, 1, 1.5, is_return=True))
    _call(client, h, "delete", f"/items/{cola['id']}")
    read = _call(client, h, "get", f"/invoices/{bill['id']}")["invoice"]
    assert [(x["is_return"], x["new_price"]) for x in read["lines"]] == [
        (False, 2.29), (True, 2.29)]


def test_a_new_code_that_became_an_item_keeps_that_price(client, h, vendor, day):
    line = _new_line("99999", "Gum", 1.29)
    one = _new(client, h, vendor, day(), line)
    two = _new(client, h, vendor, day(), line)
    gum = _add(client, h, "99999", price=1.5)
    read = _call(client, h, "get", f"/invoices/{one['id']}")["invoice"]["lines"][0]
    assert (read["item_id"], read["new_price"], read["item_price"]) == (
        gum["id"], None, 1.5)
    _put(client, h, one, verify=True)
    # Or from a page that still has it as a new item.
    _put(client, h, two, lines=[line], verify=True)
    assert _price(client, h, gum) == 1.5


def test_a_deleted_invoice_and_its_prices(client, h, vendor, day):
    cola = _add(client, h, "1")
    line = _line(cola, 1, 1.5, new_price=2.29)
    _call(client, h, "delete", f"/invoices/{_new(client, h, vendor, day(), line)['id']}")
    assert _price(client, h, cola) == 2
    bill = _new(client, h, vendor, day(), line, verify=True)
    _call(client, h, "delete", f"/invoices/{bill['id']}")
    assert _price(client, h, cola) == 2.29


# ── The vendor's own number ────────────────────────────────


@pytest.mark.parametrize("typed", ["00115583", "115583", "1155", "0011"])
def test_an_item_is_found_by_the_vendors_number(client, h, typed):
    cola = _add(client, h, "012345678905", item_number="00115583")
    _add(client, h, "036000291452", item_number="99")
    _count(client, h, cola, 3)
    for path in ("/items", "/stock"):
        found = _call(client, h, "get", f"{path}?q={typed}")
        assert found["total"] == 1, path
    assert _call(client, h, "get", "/items?q=%25")["total"] == 0


def test_a_typed_vendors_number_is_its_item(client, h):
    cola = _add(client, h, "012345678905", item_number="AB-115")
    find = lambda code: _call(  # noqa: E731
        client, h, "get", f"/products/lookup?by_hand=true&code={code}")["item"]
    assert find("ab-115")["id"] == cola["id"]
    # A UPC comes first; two items of one number are not guessed between.
    lime = _add(client, h, "4821", item_number="7")
    water = _add(client, h, "7", item_number="4821")
    assert (find("4821")["id"], find("7")["id"]) == (lime["id"], water["id"])
    _add(client, h, "9", item_number="AB-115")
    assert find("ab-115") is None
    _call(client, h, "delete", f"/items/{cola['id']}")
    assert find("ab-115")["pos_code"] == "9"


def test_on_an_invoice_the_number_is_its_vendors(client, h, vendor):
    """Two vendors use the same short numbers for other goods."""
    snacks = _call(client, h, "post", "/vendors", 201, name="Snacks Co")["vendor"]["id"]
    chips = _add(client, h, "1", item_number="7712", vendor_id=snacks)
    find = lambda more="": _call(  # noqa: E731
        client, h, "get", f"/products/lookup?by_hand=true&code=7712{more}")["item"]
    assert find()["id"] == find(f"&vendor_id={snacks}")["id"] == chips["id"]
    assert find(f"&vendor_id={vendor}") is None
    # An item that says no vendor may be anybody's; the vendor's own is first.
    loose = _add(client, h, "2", item_number="7712")
    assert find(f"&vendor_id={vendor}")["id"] == loose["id"]
    assert find(f"&vendor_id={snacks}")["id"] == chips["id"]
    assert find() is None
    cola = _add(client, h, "3", item_number="7712", vendor_id=vendor)
    assert find(f"&vendor_id={vendor}")["id"] == cola["id"]


def test_a_number_that_is_a_product_or_was_sold_is_a_upc(
    client, h, day, test_store_id,
):
    from api.Modules.Catalog.Models import Product
    from api.Modules.PosImport.Models import PosItemDaySale
    _add(client, h, "1", item_number="55210")
    _add(client, h, "2", item_number="55220")
    with db_session():
        db.session.add_all([
            Product(gtin="55210", name="Gum", source="manual"),
            PosItemDaySale(
                store_id=test_store_id, business_date=date.fromisoformat(day()),
                pos_code="55220", description="MINTS", merchandise_code="1",
                quantity=1, amount_cents=99),
        ])
        db.session.commit()
    for code in ("55210", "55220"):
        found = _call(client, h, "get", f"/products/lookup?by_hand=true&code={code}")
        assert found["item"] is None
        assert (found["product"] or found["register_item"])["name"] in ("Gum", "MINTS")


def test_a_scan_is_never_a_vendors_number(client, h, vendor, day):
    _add(client, h, "1", item_number="036000291452")
    assert _call(client, h, "get", "/products/lookup?code=036000291452")["item"] is None
    # Nor is a new code on an invoice.
    bill = _new(client, h, vendor, day(), _new_line("036000291452", "Tissues", 3))
    assert bill["lines"][0]["item_id"] is None


# ── The first count, on Add item ───────────────────────────


def test_an_item_is_added_with_its_first_count(client, h, vendor, day):
    cola, none, left = (
        _add(client, h, "1", in_stock=36), _add(client, h, "2", in_stock=0),
        _add(client, h, "3"))
    assert (_on_hand(client, h, cola), _on_hand(client, h, none)) == (36, 0)
    stock = _call(client, h, "get", f"/items/{left['id']}/stock")
    assert stock["stock"] is None
    # From there on it is any other count.
    _new(client, h, vendor, day(), _line(cola, 24, 1.5), verify=True,
         came_after_count=True)
    assert _on_hand(client, h, cola) == 60
    _call(client, h, "put", f"/items/{cola['id']}", 422, in_stock=5)


def test_a_first_count_needs_the_timezone(client, h, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).timezone = ""
        db.session.commit()
    said = _call(client, h, "post", "/items", 409, pos_code="1", name="Cola", in_stock=5)
    assert "timezone" in said
    assert _call(client, h, "get", "/items")["total"] == 0
    _add(client, h, "1")


def test_a_carton_is_not_counted_when_it_is_added(client, h):
    can = _add(client, h, "1")
    said = _call(client, h, "post", "/items", 409, pos_code="2", name="Roll",
                 pack_of_item_id=can["id"], pack_units=10, in_stock=5)
    assert said == "It holds another item: count that one instead."
    assert _call(client, h, "get", "/items")["total"] == 1


def test_an_invoice_opens_as_fast_with_many_price_groups(client, h, vendor, day):
    from sqlalchemy import event

    def questions(groups):
        """How many times the database is asked for one of this many."""
        items = [_add(client, h, f"{groups}0{n}") for n in range(groups)]
        for n, item in enumerate(items):
            _group(client, h, item, name=f"{groups} group {n}")
        bill = _new(client, h, vendor, day(), *[_line(i) for i in items])
        asked = []
        note = lambda _c, _cur, sql, *_: asked.append(sql)  # noqa: E731
        with db_session():
            engine = db.session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        try:
            _call(client, h, "get", f"/invoices/{bill['id']}")
        finally:
            event.remove(engine, "before_cursor_execute", note)
        return len(asked)

    assert questions(6) == questions(2)
