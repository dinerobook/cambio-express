"""A purchase invoice counts once it is verified (owner, 2026-12-26).

* Until then its goods are not in stock, its costs are not the items',
  and it is owed all the same; a verified one that is changed is to be
  verified again, unless it is verified in the same save;
* a scanned code the store has no item for waits on the invoice and
  becomes an item when it is verified;
* one check pays several invoices of a vendor.
"""
from datetime import datetime, timedelta
from itertools import permutations
from types import SimpleNamespace

import pytest

from api.Core.Clock import store_local_today, utc_now
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client

API = "/api/v2/catalog"


@pytest.fixture
def h(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    give_admin_boxes(test_store_id, "catalog.delete", "purchases.delete")
    with db_session():
        db.session.get(Store, test_store_id).timezone = "America/Chicago"
        db.session.commit()
    return {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}


@pytest.fixture
def day(test_store_id):
    """The store's date, some days ago."""
    with db_session():
        today = store_local_today(db.session, test_store_id)
    return lambda back=0: (today - timedelta(days=back)).isoformat()


@pytest.fixture
def vendor(client, h):
    return _call(client, h, "post", "/vendors", 201, name="Frio")["vendor"]["id"]


def _call(client, h, method, path, code=200, /, **body):
    kwargs = {"json": body} if method in ("post", "put") else {}
    resp = getattr(client, method)(f"{API}{path}", headers=h, **kwargs)
    assert resp.status_code == code, resp.text
    return resp.json() if code < 400 else resp.json()["detail"]


def _add(client, h, code, **fields):
    return _call(client, h, "post", "/items", 201, pos_code=code,
                 **{"name": f"Item {code}", "price": 2, "cost": 1, **fields})["item"]


_number = iter(range(1, 10_000))


def _new(client, h, vendor, on, *lines, code=201, **fields):
    """Another paper each time, also of the same day and total."""
    saved = _call(
        client, h, "post", "/invoices", code, **{
            "vendor_id": vendor, "invoice_number": str(next(_number)),
            "invoice_date": on, "lines": list(lines), "another_paper": True,
            **fields,
        },
    )
    return saved["invoice"] if code == 201 else saved


def _put(client, h, invoice, code=200, /, **fields):
    saved = _call(client, h, "put", f"/invoices/{invoice['id']}", code, **fields)
    return saved["invoice"] if code == 200 else saved


def _line(item, quantity=1, cost=1.5, **more):
    return {"item_id": item["id"], "quantity": quantity, "unit_cost": cost, **more}


def _new_line(code, name="", price=None, department=None, **more):
    return {"new_code": code, "description": name, "new_price": price,
            "new_department_id": department, "quantity": 1, "unit_cost": 1.0, **more}


def _as_sent(invoice, **changes):
    """The whole form, as the page sends it back."""
    kept = ("description", "new_code", "new_department_id", "new_price",
            "buy_unit", "units_per_case", "boxed", "is_return", "quantity",
            "unit_cost", "line_total", "item_id")
    return {
        **{k: invoice[k] for k in (
            "vendor_id", "invoice_number", "invoice_date", "due_date", "tax",
            "paper_total", "status", "paid_on", "check_number", "notes",
            "paid_from_register",
        )},
        "paid_how": invoice["paid_how"] or None,
        "lines": [{k: line[k] for k in kept} for line in invoice["lines"]],
        **changes,
    }


def _item(client, h, item):
    return _call(client, h, "get", f"/items/{item['id']}")["item"]


def _on_hand(client, h, item):
    return _call(client, h, "get", f"/items/{item['id']}/stock")["stock"]["on_hand"]


def _count(client, h, item, quantity):
    return _call(client, h, "post", f"/items/{item['id']}/count", quantity=quantity)


def _department(store_id, name="Soda"):
    from api.Modules.DayClose.Models import Department
    with db_session():
        row = Department(store_id=store_id, name=name)
        db.session.add(row)
        db.session.commit()
        return row.id


# ── Counts once verified ───────────────────────────────────


def test_nothing_counts_before_verify_and_everything_at_once_after(
    client, h, vendor, day,
):
    item = _add(client, h, "1")
    _count(client, h, item, 10)
    bill = _new(client, h, vendor, day(), _line(item, 24, 1.9), came_after_count=True)
    assert (bill["verified_at"], bill["verified_by"], bill["was_verified"]) == (
        None, "", False)
    assert bill["entered_by"]
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (10, 1)
    assert _call(client, h, "get", "/price-checks")["costs_up"] == []
    # It is owed, and the item's page shows it, marked.
    assert _call(client, h, "get", "/invoices/owed")["total"] == 45.6
    [bought] = _call(client, h, "get", f"/items/{item['id']}/purchases")["rows"]
    assert bought["to_verify"] is True

    saved = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True,
                  came_after_count=True)
    assert saved["verified_now"] and saved["items_cost_updated"] == 1
    assert saved["prices_to_check"] == 1
    assert saved["invoice"]["verified_at"] and saved["invoice"]["verified_by"]
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (34, 1.9)
    [bought] = _call(client, h, "get", f"/items/{item['id']}/purchases")["rows"]
    assert bought["to_verify"] is False
    # A second press changes nothing, not even who verified it.
    again = _call(client, h, "put", f"/invoices/{bill['id']}", verify=True)
    assert not again["verified_now"] and again["items_cost_updated"] == 0
    assert again["invoice"]["verified_at"] == saved["invoice"]["verified_at"]
    assert _on_hand(client, h, item) == 34


def test_undo_takes_all_of_it_back(client, h, vendor, day):
    item = _add(client, h, "1")
    _count(client, h, item, 10)
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.9), verify=True,
                came_after_count=True)
    back = _put(client, h, bill, verify=False)
    assert (back["verified_at"], back["was_verified"]) == (None, False)
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (10, 1)
    # As if it never was: a cost typed meanwhile is older than the next
    # Verify, and the question about the count is asked again.
    _call(client, h, "put", f"/items/{item['id']}", cost=1.2)
    assert _put(client, h, bill, 409, verify=True)["code"] == "counted_same_day"
    _put(client, h, bill, verify=True, came_after_count=False)
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (10, 1.9)


def _case(client, h, item):
    got = _item(client, h, item)
    return got["case_size"], got["case_cost"], got["cost"]


def test_undo_takes_a_wrong_case_back_too(client, h, vendor, day):
    typed = _add(client, h, "1", case_size=24, case_cost=24)
    never = _add(client, h, "2")
    wrong = {"buy_unit": "case", "units_per_case": 240}
    bill = _new(client, h, vendor, day(), _line(typed, 1, 30, **wrong),
                _line(never, 1, 30, **wrong), verify=True)
    assert _case(client, h, typed) == (240, 30, 0.13)
    _put(client, h, bill, verify=False)
    # The next invoice fills in what was typed, or asks again.
    assert _case(client, h, typed) == (24, 24, 1)
    assert _case(client, h, never) == (None, None, 1)
    # A form saved whole does not make the invoice's number a typed one.
    _put(client, h, bill, verify=True)
    _call(client, h, "put", f"/items/{typed['id']}", name="Cola", case_size=240)
    _call(client, h, "delete", f"/invoices/{bill['id']}")
    assert _case(client, h, typed) == (24, 24, 1)


def test_an_invoice_by_the_piece_leaves_the_case_alone(client, h, vendor, day):
    item = _add(client, h, "1", case_size=24, case_cost=26, case_discount=2)
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.1), verify=True)
    assert _case(client, h, item) == (24, 26, 1.1)
    _put(client, h, bill, verify=True, lines=[_line(item, 6, 1.2)])
    assert _case(client, h, item) == (24, 26, 1.2)
    _put(client, h, bill, verify=False)
    now = _item(client, h, item)
    assert (now["case_size"], now["case_cost"], now["case_discount"]) == (24, 26, 2)


def test_a_case_is_corrected_though_the_cost_was_typed_since(client, h, vendor, day):
    item = _add(client, h, "1")
    case = {"buy_unit": "case"}
    bill = _new(client, h, vendor, day(), _line(item, 1, 24, units_per_case=24, **case),
                verify=True)
    _call(client, h, "put", f"/items/{item['id']}", cost=1.1)
    _put(client, h, bill, verify=True,
         lines=[_line(item, 1, 12, units_per_case=12, **case)])
    assert _case(client, h, item) == (12, 12, 1.1)


def test_a_case_is_as_the_newest_other_invoice_says(client, h, vendor, day):
    item = _add(client, h, "1", case_size=6)
    case = {"buy_unit": "case"}
    _new(client, h, vendor, day(5), _line(item, 1, 24, units_per_case=24, **case),
         verify=True)
    wrong = _new(client, h, vendor, day(3),
                 _line(item, 1, 24, units_per_case=240, **case), verify=True)
    # Bought by the piece since: says nothing about the case.
    _new(client, h, vendor, day(1), _line(item, 5, 1.1), verify=True)
    assert _case(client, h, item)[0] == 240
    # Corrected to the piece, it says nothing about it either.
    _put(client, h, wrong, verify=True, lines=[_line(item, 12, 1)])
    assert _case(client, h, item)[0] == 24
    # A number typed since stays, whatever goes.
    _call(client, h, "put", f"/items/{item['id']}", case_size=12)
    _call(client, h, "delete", f"/invoices/{wrong['id']}")
    assert _case(client, h, item)[0] == 12


def test_a_line_changed_so_that_the_total_stays_is_another_paper(
    client, h, vendor, day,
):
    """Seven for 10.00 and seven for 10.01 are 1.43 each both ways: only
    the totals of the lines say that something was corrected."""
    one, two = _add(client, h, "1"), _add(client, h, "2")
    lines = lambda first, second: [  # noqa: E731
        _line(one, 7, 1.43, line_total=first), _line(two, 7, 1.43, line_total=second)]
    bill = _new(client, h, vendor, day(), *lines(10, 10.01), verify=True)
    assert _put(client, h, bill, lines=lines(10, 10.01))["verified_at"]
    assert _put(client, h, bill, lines=lines(10.01, 10))["verified_at"] is None


def test_a_charge_that_is_for_something_else_is_another_paper(client, h, vendor, day):
    item = _add(client, h, "1")
    lines = lambda words: [  # noqa: E731
        _line(item), {"description": words, "quantity": 1, "unit_cost": 4}]
    bill = _new(client, h, vendor, day(), *lines("Deposit"), verify=True)
    assert _put(client, h, bill, lines=lines("Deposit"))["verified_at"]
    assert _put(client, h, bill, lines=lines("Delivery"))["verified_at"] is None


def test_undo_leaves_a_price_under_its_cost_on_the_list(client, h, vendor, day):
    item = _add(client, h, "1", price=2, cost=0)
    _new(client, h, vendor, day(3), _line(item, 1, 2.5), verify=True)
    checks = lambda: [r["item_id"] for r in _call(  # noqa: E731
        client, h, "get", "/price-checks")["costs_up"]]
    assert checks() == [item["id"]]
    bill = _new(client, h, vendor, day(), _line(item, 1, 1.5), verify=True)
    assert checks() == []
    _put(client, h, bill, verify=False)
    assert checks() == [item["id"]]


def test_a_changed_invoice_is_to_be_verified_again(client, h, vendor, day):
    item = _add(client, h, "1")
    bill = _new(client, h, vendor, day(3), _line(item, 5, 1.9), verify=True)
    # The page sends everything back: nothing changed, it stays verified.
    # So do the payment, the due date and the notes.
    same = _put(client, h, bill, **_as_sent(
        bill, status="paid", paid_on=day(), paid_how="check", check_number="88",
        due_date=day(), notes="left at the door",
    ))
    assert same["verified_at"] == bill["verified_at"]
    changed = _put(client, h, bill, **_as_sent(
        same, lines=[_line(item, 6, 1.9)],
    ))
    assert (changed["verified_at"], changed["was_verified"]) == (None, True)
    assert _item(client, h, item)["cost"] == 1
    for change in (
        {"invoice_number": "other"}, {"invoice_date": day(4)}, {"tax": 1},
        {"paper_total": 99}, {"lines": []},
        {"vendor_id": _call(client, h, "post", "/vendors", 201,
                            name="Zeta")["vendor"]["id"]},
    ):
        verified = _put(client, h, bill, verify=True, lines=[_line(item, 5, 1.9)])
        assert verified["verified_at"], change
        assert _put(client, h, bill, **change)["verified_at"] is None, change


def test_the_order_of_the_lines_is_the_same_paper(client, h, vendor, day):
    a, b = _add(client, h, "1"), _add(client, h, "2")
    bill = _new(client, h, vendor, day(), _line(a), _line(b), verify=True)
    # Renamed since: the invoice is still what the paper says.
    _call(client, h, "put", f"/items/{a['id']}", name="Cola 20 oz")
    turned = _as_sent(bill)
    turned["lines"].reverse()
    assert _put(client, h, bill, **turned)["verified_at"] == bill["verified_at"]


def test_changed_and_verified_in_one_save(client, h, vendor, day):
    """A cost typed since the first Verify is still newer than the
    invoice, however often that one is corrected."""
    item = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.9), verify=True)
    _call(client, h, "put", f"/items/{item['id']}", cost=1.4)
    saved = _put(client, h, bill, lines=[_line(item, 5, 1.8)], verify=True)
    assert saved["verified_at"] > bill["verified_at"]
    assert _item(client, h, item)["cost"] == 1.4
    # In two steps too: changed now, verified again later.
    _put(client, h, bill, lines=[_line(item, 5, 1.7)])
    _put(client, h, bill, verify=True)
    assert _item(client, h, item)["cost"] == 1.4
    # Undone after a correction, it still counted since the first time.
    _put(client, h, bill, lines=[_line(item, 5, 1.6)], verify=True)
    _put(client, h, bill, verify=False)
    _put(client, h, bill, verify=True)
    assert _item(client, h, item)["cost"] == 1.4


def test_a_cost_typed_between_save_and_verify_is_older(client, h, vendor, day):
    item = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.9))
    _call(client, h, "put", f"/items/{item['id']}", cost=1.4)
    _put(client, h, bill, verify=True)
    assert _item(client, h, item)["cost"] == 1.9


def test_deleted_before_or_after_verify(client, h, vendor, day):
    item = _add(client, h, "1")
    _count(client, h, item, 10)
    first = _new(client, h, vendor, day(1), _line(item, 5, 1.9))
    _call(client, h, "delete", f"/invoices/{first['id']}")
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (10, 1)
    second = _new(client, h, vendor, day(), _line(item, 5, 1.9), verify=True,
                  came_after_count=True)
    assert _on_hand(client, h, item) == 15
    _call(client, h, "delete", f"/invoices/{second['id']}")
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (10, 1)


def test_verify_asks_how_many_are_in_a_case_and_save_does_not(
    client, h, vendor, day,
):
    item = _add(client, h, "1")
    bill = _new(client, h, vendor, day(), _line(item, 2, 20, buy_unit="case"))
    assert _put(client, h, bill, 409, verify=True) == (
        'Type how many are in a case of "Item 1".')
    line = _line(item, 2, 20, buy_unit="case", units_per_case=20)
    _put(client, h, bill, lines=[line], verify=True)
    assert _item(client, h, item)["cost"] == 1.0


# ── The shelf and the count ────────────────────────────────


def test_counted_between_save_and_verify(client, h, vendor, day):
    """Counted after the date of the invoice: the goods were on the
    shelf by then. Counted on its date: the person says."""
    item = _add(client, h, "1")
    old = _new(client, h, vendor, day(2), _line(item, 24))
    today = _new(client, h, vendor, day(), _line(item, 6))
    _count(client, h, item, 30)
    _put(client, h, old, verify=True)
    assert _on_hand(client, h, item) == 30
    question = _put(client, h, today, 409, verify=True)
    assert (question["code"], question["item"]) == ("counted_same_day", "Item 1")
    assert _put(client, h, today, verify=True, came_after_count=True)["verified_at"]
    assert _on_hand(client, h, item) == 36
    # Said once: a correction does not ask again, a new date does.
    _put(client, h, today, verify=True, lines=[_line(item, 7)])
    assert _on_hand(client, h, item) == 37
    # Also when it is changed first and verified later.
    _put(client, h, today, lines=[_line(item, 8)])
    assert _on_hand(client, h, item) == 30
    _put(client, h, today, verify=True)
    assert _on_hand(client, h, item) == 38
    _put(client, h, today, invoice_date=day(1))
    _put(client, h, today, invoice_date=day())
    assert _put(client, h, today, 409, verify=True)["code"] == "counted_same_day"


def test_an_item_added_to_a_changed_invoice_is_asked_about(client, h, vendor, day):
    a, b = _add(client, h, "1"), _add(client, h, "2")
    _count(client, h, a, 10)
    _count(client, h, b, 10)
    bill = _new(client, h, vendor, day(), _line(a, 5), verify=True,
                came_after_count=True)
    _put(client, h, bill, lines=[_line(a, 5), _line(b, 5)])
    question = _put(client, h, bill, 409, verify=True)
    assert (question["item"], question["more"]) == ("Item 2", 0)
    _put(client, h, bill, verify=True, came_after_count=False)
    assert (_on_hand(client, h, a), _on_hand(client, h, b)) == (15, 10)


def test_an_item_that_became_a_carton_before_verify(client, h, vendor, day):
    """Its goods go on the shelf of its single, as it is set up when the
    invoice is verified; goods of an invoice verified before stay."""
    single, carton = _add(client, h, "1"), _add(client, h, "10")
    _count(client, h, single, 10)
    _new(client, h, vendor, day(), _line(carton, 1, 9), verify=True)
    waits = _new(client, h, vendor, day(), _line(carton, 2, 9))
    _call(client, h, "put", f"/items/{carton['id']}",
          pack_of_item_id=single["id"], pack_units=10)
    assert _on_hand(client, h, single) == 10
    _put(client, h, waits, verify=True, came_after_count=True)
    assert _on_hand(client, h, single) == 30


# ── Items nobody sold yet ──────────────────────────────────


def test_a_new_code_becomes_an_item_when_the_invoice_is_verified(
    client, h, vendor, day, test_store_id,
):
    soda = _department(test_store_id)
    code = "049000006346"
    bill = _new(client, h, vendor, day(), _new_line(code, buy_unit="case"))
    assert bill["new_items"] == 1
    assert bill["lines"][0]["new_code"] == code
    assert _call(client, h, "get", f"/products/lookup?code={code}")["item"] is None
    assert _put(client, h, bill, 409, verify=True) == "Finish 1 new item first."
    # A name and a price, but this store has departments.
    line = _new_line(code, "Cola 20 oz", 2.29, buy_unit="case",
                     units_per_case=24, quantity=2, unit_cost=24)
    half = _put(client, h, bill, lines=[line])
    assert (half["new_items"], half["lines"][0]["new_price"]) == (1, 2.29)
    done = _put(client, h, bill, lines=[{**line, "new_department_id": soda}])
    assert done["new_items"] == 0
    saved = _put(client, h, bill, verify=True)
    [row] = saved["lines"]
    assert (row["item_name"], row["new_code"], row["description"]) == (
        "Cola 20 oz", "", "")
    item = _call(client, h, "get", f"/items/{row['item_id']}")["item"]
    assert (item["pos_code"], item["price"], item["cost"], item["department_id"]) == (
        code, 2.29, 1.0, soda)
    # Its case and its vendor came with the invoice; its price was
    # decided beside its cost.
    assert (item["case_size"], item["case_cost"], item["vendor_id"]) == (24, 24, vendor)
    assert item["price_to_check"] is False
    # Undo leaves the item: somebody may be selling it by now.
    _put(client, h, bill, verify=False)
    assert _item(client, h, item)["cost"] == 0


def test_a_deleted_item_an_invoice_brings_back_has_no_old_figure(
    client, h, vendor, day,
):
    item = _add(client, h, "1", cost=1.5, price=2, case_size=24, case_cost=36)
    _call(client, h, "delete", f"/items/{item['id']}")
    bill = _new(client, h, vendor, day(1), _new_line("1", "Cola", 3, unit_cost=2),
                verify=True)
    assert bill["lines"][0]["item_id"] == item["id"]
    assert _case(client, h, item) == (None, None, 2)
    _put(client, h, bill, verify=False)
    now = _item(client, h, item)
    # Not the 1.50 from before it was deleted.
    assert (now["cost"], now["price"], now["price_to_check"]) == (0, 3, False)
    _put(client, h, bill, verify=True)
    assert _item(client, h, item)["cost"] == 2


@pytest.mark.parametrize("typed_since, paid, costs", [
    (False, 2, 2), (False, 0, 0), (True, 2, 2), (True, 0, 0),
])
def test_a_corrected_invoice_brings_a_deleted_item_back(
    client, h, vendor, day, typed_since, paid, costs,
):
    # As an item new to the store: nothing typed before is a cost of it.
    other, item = _add(client, h, "2"), _add(client, h, "1", cost=1.5)
    bill = _new(client, h, vendor, day(), _line(other), verify=True)
    if typed_since:
        _call(client, h, "put", f"/items/{item['id']}", cost=1.7)
    _call(client, h, "delete", f"/items/{item['id']}")
    lines = [_line(other), _new_line("1", "Cola", 3, unit_cost=paid)]
    _put(client, h, bill, lines=lines, verify=True)
    assert _item(client, h, item)["cost"] == costs
    # Whatever is saved next says the same.
    _new(client, h, vendor, day(), _line(item, 1, 0), verify=True)
    assert _item(client, h, item)["cost"] == costs


def test_an_item_added_again_without_a_cost_has_none(client, h, vendor, day):
    item = _add(client, h, "1", cost=1.5)
    _call(client, h, "delete", f"/items/{item['id']}")
    assert _add(client, h, "1", cost=0)["id"] == item["id"]
    bill = _new(client, h, vendor, day(1), _line(item, 1, 2), verify=True)
    assert _item(client, h, item)["cost"] == 2
    _call(client, h, "delete", f"/invoices/{bill['id']}")
    assert _item(client, h, item)["cost"] == 0


def test_an_item_added_again_as_it_was_is_new_all_the_same(client, h, vendor, day):
    item = _add(client, h, "1", cost=0, price=2)
    bill = _new(client, h, vendor, day(), _line(item, 1, 1.5), verify=True)
    _call(client, h, "delete", f"/items/{item['id']}")
    # The same price and the same cost once more, typed this time.
    assert _add(client, h, "1", cost=1.5, price=2)["id"] == item["id"]
    _call(client, h, "delete", f"/invoices/{bill['id']}")
    assert _item(client, h, item)["cost"] == 1.5
    # The price was decided at that cost: one that goes up is told.
    _new(client, h, vendor, day(), _line(item, 1, 1.9), verify=True)
    now = _item(client, h, item)
    assert (now["cost"], now["price_to_check"]) == (1.9, True)


@pytest.mark.parametrize("newer, older, costs", [
    (None, 5, 1.5),     # an older paper alone brings it back
    (2, 5, 2),          # a newer one had said what it costs
    (0, 0, 2),          # of one day: the one entered last, as always
])
def test_an_older_invoice_brings_a_deleted_item_back_with_a_cost(
    client, h, vendor, day, newer, older, costs,
):
    item, other = _add(client, h, "1", cost=1, price=5), _add(client, h, "2")
    waits = _new(client, h, vendor, day(older), _line(other))
    if newer is not None:
        _new(client, h, vendor, day(newer), _line(item, 1, 2), verify=True)
    _call(client, h, "delete", f"/items/{item['id']}")
    lines = [_line(other), _new_line("1", "Cola", 5, unit_cost=1.5)]
    _put(client, h, waits, lines=lines, verify=True)
    assert _item(client, h, item)["cost"] == costs
    # Whatever is saved next says the same.
    _new(client, h, vendor, day(9), _line(item, 1, 9), verify=True)
    assert _item(client, h, item)["cost"] == costs


def test_a_cost_taken_off_by_hand_is_what_the_invoices_say(client, h, vendor, day):
    item = _add(client, h, "1", cost=0)
    carton = _add(client, h, "2", cost=0, pack_of_item_id=item["id"], pack_units=10)

    def costs(**typed):
        if typed:
            _call(client, h, "put", f"/items/{item['id']}", **typed)
        return _item(client, h, item)["cost"], _item(client, h, carton)["cost"]

    assert costs(cost=2.75) == (2.75, 27.5)
    assert costs(cost=0) == (0, 0)
    _new(client, h, vendor, day(1), _line(item, 1, 2), verify=True)
    assert costs() == (2, 20)
    assert costs(cost=2.75) == (2.75, 27.5)
    assert costs(cost=0) == (2, 20)


def test_one_barcode_is_one_item_however_it_is_typed(client, h, vendor, day):
    # The scanner wrote it with its first zeros.
    bill = _new(client, h, vendor, day(), _new_line("0049000006346", "Cola", 2),
                verify=True)
    taken = 'An item with scan code "0049000006346" already exists.'
    # As it is printed; the small first zero skipped, the check digit
    # too, or both.
    for code in ("049000006346", "49000006346", "04900000634", "4900000634"):
        assert _call(client, h, "post", "/items", 409, pos_code=code, name="Cola") == taken
        found = _call(client, h, "get", f"/products/lookup?code={code}")["item"]
        assert found["id"] == bill["lines"][0]["item_id"]
    other = _add(client, h, "77")
    assert _call(client, h, "put", f"/items/{other['id']}", 409,
                 pos_code="049000006346") == taken
    # The item itself may be written the other way.
    _call(client, h, "put", f"/items/{found['id']}", pos_code="049000006346")


def test_a_deleted_item_comes_back_by_any_spelling(client, h):
    first = _add(client, h, "049000006346")
    _call(client, h, "delete", f"/items/{first['id']}")
    back = _add(client, h, "0049000006346", name="Cola")
    assert (back["id"], back["pos_code"]) == (first["id"], "0049000006346")
    # Nothing stands in the way of writing it as before.
    again = _call(client, h, "put", f"/items/{back['id']}", pos_code="049000006346")
    assert again["item"]["pos_code"] == "049000006346"


def test_a_live_item_comes_before_a_deleted_one_of_its_barcode(
    client, h, test_store_id,
):
    from api.Modules.Catalog.Models import PriceBookItem
    # Two rows of one barcode, as an older program made them.
    with db_session():
        db.session.add_all([
            PriceBookItem(store_id=test_store_id, pos_code="049000006346",
                          name="Old", is_active=False),
            PriceBookItem(store_id=test_store_id, pos_code="0049000006346",
                          name="Cola"),
        ])
        db.session.commit()
    said = _call(client, h, "post", "/items", 409, pos_code="049000006346", name="x")
    assert said == 'An item with scan code "0049000006346" already exists.'


def test_the_short_barcode_and_its_twelve_digits_are_one_item(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.Catalog.Models import PriceBookItem
    with db_session():      # as the price file of the old program has it
        db.session.add(PriceBookItem(
            store_id=test_store_id, pos_code="04252614", name="Can"))
        db.session.commit()
    found = _call(client, h, "get", "/products/lookup?code=042100005264")["item"]
    assert found["pos_code"] == "04252614"
    bill = _new(client, h, vendor, day(), _new_line("042100005264", "Can", 3),
                verify=True)
    assert bill["lines"][0]["item_id"] == found["id"]
    assert _call(client, h, "post", "/items", 409, pos_code="042100005264",
                 name="Can") == 'An item with scan code "04252614" already exists.'


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("ours, full", [
    ("49000006346", "049000006346"),        # Excel dropped its first zero
    ("04900000634", "049000006346"),        # the check digit left off
    ("04252614", "042100005264"),           # the short one on the can
    ("01234567895", "001234567895"),        # the first of its two zeros
    ("1234567895", "001234567895"),         # both
    ("234567898", "000234567898"),          # all three
])
def test_what_the_register_says_reaches_an_item_written_another_way(
    client, h, vendor, day, test_store_id, ours, full, live,
):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.register_prices import take_register_prices
    from api.Modules.PosImport.Services.transaction_lines import (
        list_transaction_lines,
    )
    from tests.Modules.Catalog.test_stock import _sell
    with db_session():      # as the price file of another program has it
        item = PriceBookItem(
            store_id=test_store_id, pos_code=ours, name="Cola", price_cents=200)
        db.session.add(item)
        db.session.commit()
        item = {"id": item.id}
    _new(client, h, vendor, day(1), _new_line(full, "Cola", 2, unit_cost=1.2), verify=True)
    assert _item(client, h, item)["cost"] == 1.2
    today = datetime.fromisoformat(day())
    _sell(test_store_id, full, today.replace(hour=12), 3)
    # Item movement knows it has an item.
    [row] = client.get(
        f"/api/v2/posimport/item-movement?start={day()}&end={day()}", headers=h,
    ).json()["rows"]
    assert row["in_price_book"] is True
    if not live:            # what it sold then keeps its cost
        _call(client, h, "delete", f"/items/{item['id']}")
    with db_session():
        # The Items view of Transactions: what the three cost.
        seen = list_transaction_lines(
            db.session, test_store_id, today.date(), today.date())
        assert (seen["total_cost"], seen["rows"][0]["cost"]) == (3.6, 3.6)
        # And a price changed at the register is the item's.
        rung = SimpleNamespace(
            pos_code=full, is_fuel=False, status="normal", quantity=1,
            regular_price_cents=250, price_override_cents=None)
        at = utc_now() + timedelta(hours=1)
        assert take_register_prices(db.session, test_store_id, [SimpleNamespace(
            kind="sale", training_mode=False, suspended=False, started_at=at,
            ended_at=at, items=[rung])]) == live
        db.session.commit()
    if live:
        assert _item(client, h, item)["price"] == 2.5


def test_an_older_sale_that_comes_late_is_not_the_price_now(client, h, test_store_id):
    """$4.00 again and again, then a file of the day before says $3.00."""
    from api.Modules.Catalog.Services.register_prices import take_register_prices
    item = _add(client, h, "049000006346", price=3)
    now = utc_now() + timedelta(days=9)
    for days, cents in ((5, 400), (1, 400), (2, 300)):
        rung = SimpleNamespace(
            pos_code="049000006346", is_fuel=False, status="normal", quantity=1,
            regular_price_cents=cents, price_override_cents=None)
        at = now - timedelta(days=days)
        with db_session():
            take_register_prices(db.session, test_store_id, [SimpleNamespace(
                kind="sale", training_mode=False, suspended=False, started_at=at,
                ended_at=at, items=[rung])])
            db.session.commit()
    assert _item(client, h, item)["price"] == 4


def test_a_deleted_double_does_not_hold_its_barcode_back(client, h, test_store_id):
    from api.Modules.Catalog.Models import PriceBookItem
    with db_session():
        rows = [PriceBookItem(store_id=test_store_id, pos_code=code, name="Cola")
                for code in ("49000006346", "0049000006346", "049000006346")]
        rows[1].is_active = rows[2].is_active = False
        db.session.add_all(rows)
        db.session.commit()
        ours = rows[0].id
    # One no other row has, then the very code of a deleted one, and back.
    for code in ("04900000634", "049000006346", "0049000006346", "49000006346"):
        now = _call(client, h, "put", f"/items/{ours}", pos_code=code)["item"]
        assert now["pos_code"] == code
    with db_session():
        rows = db.session.query(PriceBookItem).filter_by(store_id=test_store_id)
        assert [row.id for row in rows if row.is_active] == [ours]
        assert len({row.pos_code for row in rows}) == 3
    # The code of a deleted item of another barcode is that one's.
    bag = _add(client, h, "501")
    _call(client, h, "delete", f"/items/{ours}")
    assert "Add it again to bring it back" in _call(
        client, h, "put", f"/items/{bag['id']}", 409, pos_code="49000006346")
    assert _add(client, h, "49000006346")["id"] == ours
    # Written another way too: what it sold is its own.
    _call(client, h, "delete", f"/items/{ours}")
    assert "Add it again to bring it back" in _call(
        client, h, "put", f"/items/{bag['id']}", 409, pos_code="04900000634")


def test_a_code_the_store_made_is_no_short_barcode(client, h, test_store_id):
    from api.Modules.PosImport.Models import PosItemDaySale
    with db_session():      # the register sells it as it is
        db.session.add(PosItemDaySale(
            store_id=test_store_id, pos_code="10000016", quantity=1,
            business_date=store_local_today(db.session, test_store_id),
        ))
        db.session.commit()
    made = _add(client, h, "10000016")
    assert made["pos_code"] == "10000016"
    assert _call(client, h, "get",
                 "/products/lookup?code=100100000006")["item"] is None
    assert _add(client, h, "100100000006")["id"] != made["id"]


def test_an_item_with_no_name_yet_is_found_by_any_spelling(client, h, test_store_id):
    from api.Modules.Catalog.Services.items import create_item
    with db_session():
        # A stand-in name makes no shared product to find it by.
        create_item(db.session, test_store_id, {
            "pos_code": "049000006346", "name": "Item 6346"}, share_name=False)
        db.session.commit()
    found = _call(client, h, "get", "/products/lookup?code=0049000006346")
    assert (found["item"]["pos_code"], found["product"]) == ("049000006346", None)


def test_a_price_nobody_decided_is_to_check_on_an_item_brought_back(
    client, h, vendor, day,
):
    item = _add(client, h, "1", cost=5, price=6)
    _call(client, h, "delete", f"/items/{item['id']}")
    _new(client, h, vendor, day(), _new_line("1", "Cola", 3, unit_cost=4), verify=True)
    # Sold under what it costs; the cost of 5 it once had decides nothing.
    assert _item(client, h, item)["price_to_check"] is True


@pytest.mark.parametrize("on", [1, 12])
def test_an_item_an_invoice_brings_back_is_that_invoices(client, h, vendor, day, on):
    """As a brand-new one: its vendor, and its price typed there is
    decided, whether or not another invoice of it is newer."""
    zeta = _call(client, h, "post", "/vendors", 201, name="Zeta")["vendor"]["id"]
    item = _add(client, h, "1", cost=0, price=2)
    _new(client, h, vendor, day(9), _line(item, 1, 1.0), verify=True)
    _call(client, h, "delete", f"/items/{item['id']}")
    bill = _new(client, h, zeta, day(on), _new_line("1", "Cola", 2, unit_cost=1.5),
                _new_line("9", "New", 2, unit_cost=1.5), verify=True)
    back, new = (_item(client, h, {"id": line["item_id"]}) for line in bill["lines"])
    assert back["id"] == item["id"]
    for one, cost in ((back, 1.5 if on == 1 else 1), (new, 1.5)):
        assert (one["cost"], one["vendor_id"], one["price_to_check"]) == (
            cost, zeta, False)


@pytest.mark.parametrize("bought, typed, single, carton", [
    (None, None, 1, 10), (1.5, None, 1.5, 15), (1.5, 1.75, 1.75, 17.5),
])
def test_a_carton_linked_with_its_cost_taken_off_costs_what_its_singles_do(
    client, h, vendor, day, bought, typed, single, carton,
):
    one, pack = _add(client, h, "1", cost=1), _add(client, h, "2", cost=12, price=20)
    if bought:
        _new(client, h, vendor, day(3), _line(one, 1, bought), verify=True)
    if typed:
        _call(client, h, "put", f"/items/{one['id']}", cost=typed)
    _call(client, h, "put", f"/items/{pack['id']}", cost=0,
          pack_of_item_id=one["id"], pack_units=10)
    assert [_item(client, h, i)["cost"] for i in (one, pack)] == [single, carton]


def test_a_carton_linked_with_no_cost_brings_none_to_its_single(client, h):
    one, pack = _add(client, h, "1", cost=0), _add(client, h, "2", cost=12, price=20)
    _call(client, h, "put", f"/items/{pack['id']}", cost=0,
          pack_of_item_id=one["id"], pack_units=10)
    assert [_item(client, h, i)["cost"] for i in (one, pack)] == [0, 0]


def test_a_carton_taken_off_leaves_each_its_own_case(client, h, vendor, day):
    single = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=2)
    _new(client, h, vendor, day(),
         _line(single, 1, 24, buy_unit="case", units_per_case=24),
         _line(carton, 1, 60, buy_unit="case", units_per_case=12), verify=True)
    # Together 84.00 for 48 singles.
    assert _case(client, h, single) == (24, 42, 1.75)
    _call(client, h, "put", f"/items/{carton['id']}", pack_of_item_id=None)
    assert _case(client, h, single) == (24, 24, 1.75)
    assert _case(client, h, carton) == (12, 60, 3.5)


def test_one_item_from_two_spellings_received_and_sent_back(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.Catalog.Models import PriceBookItem
    # A store with no department is not asked for one.
    bill = _new(
        client, h, vendor, day(), _new_line("049000006346", "Cola", 2),
        _new_line("0049000006346", is_return=True), _new_line("77", "Hot dog", 1.5),
        verify=True,
    )
    assert bill["verified_at"]
    ids = [line["item_id"] for line in bill["lines"]]
    assert ids[0] == ids[1] != ids[2]
    with db_session():
        assert db.session.query(PriceBookItem).filter_by(
            store_id=test_store_id).count() == 2


@pytest.mark.parametrize("one, other", [
    ("049000006346", "49000006346"),        # its small first zero skipped
    ("042100005264", "42100005264"), ("04252614", "0042100005264"),
])
def test_two_lines_of_one_new_item_never_stop_verify(
    client, h, vendor, day, one, other,
):
    for first, second in ((one, other), (other, one)):
        bill = _new(client, h, vendor, day(), _new_line(first, "Cola", 2),
                    _new_line(second), verify=True)
        assert (bill["new_items"], bool(bill["verified_at"])) == (0, True)
        ids = {line["item_id"] for line in bill["lines"]}
        assert len(ids) == 1
        _call(client, h, "delete", f"/items/{ids.pop()}")


def test_a_code_that_reads_two_ways_leaves_no_line_out(client, h, vendor, day):
    """11 digits: this barcode without its check digit, or that one
    without its first zero."""
    either, one, two = "12345678905", "123456789050", "012345678905"
    bill = _new(client, h, vendor, day(), _new_line(one, "One", 2),
                _new_line(two, "Two", 2), _new_line(either, "Either", 2), verify=True)
    assert all(line["item_id"] and not line["new_code"] for line in bill["lines"])


@pytest.mark.parametrize("order", list(permutations((
    "12345678905", "123456789050", "012345678905"))))
def test_two_barcodes_with_the_same_11_digits_stay_two_items(client, h, vendor, day, order):
    """Whichever is scanned first."""
    bill = _new(client, h, vendor, day(), *(
        _new_line(code, code, 1) for code in order), verify=True)
    item = {code: line["item_id"] for code, line in zip(order, bill["lines"], strict=True)}
    assert item["123456789050"] != item["012345678905"]
    assert item["12345678905"] in (item["123456789050"], item["012345678905"])
    codes = {row["pos_code"] for row in _call(client, h, "get", "/items")["rows"]}
    assert codes == {"123456789050", "012345678905"}


def test_an_item_made_elsewhere_meanwhile(client, h, vendor, day):
    bill = _new(client, h, vendor, day(), _new_line("049000006346"),
                _new_line("12345", "Gum", 1))
    cola = _add(client, h, "049000006346", name="Cola", price=2.5)
    # Saved again, the line is that item's; so it is at Verify.
    saved = _put(client, h, bill, **_as_sent(bill))
    assert (saved["lines"][0]["item_id"], saved["new_items"]) == (cola["id"], 0)
    gum = _add(client, h, "12345", name="Gum 5 pack", price=1.25)
    done = _put(client, h, bill, verify=True)
    assert [line["item_id"] for line in done["lines"]] == [cola["id"], gum["id"]]
    assert _item(client, h, gum)["price"] == 1.25


def test_a_new_code_that_became_an_item_is_not_new_when_it_is_read(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.Catalog.Models import PurchaseInvoiceLine
    department = _department(test_store_id)
    first = _new(client, h, vendor, day(1), _new_line("049000006346", "Cola", 2, department))
    second = _new(client, h, vendor, day(), _new_line("0049000006346", "", 9),
                  _new_line("555"))
    assert second["new_items"] == 2
    cola = _put(client, h, first, verify=True)["lines"][0]["item_id"]
    read = _call(client, h, "get", f"/invoices/{second['id']}")["invoice"]
    line = read["lines"][0]
    assert (line["item_id"], line["item_name"], line["new_code"], line["new_price"]) == (
        cola, "Cola", "", None)
    row = _call(client, h, "get", f"/invoices?q={second['invoice_number']}")["rows"][0]
    assert row["new_items"] == read["new_items"] == 1
    # Reading it changed nothing.
    with db_session():
        assert db.session.get(PurchaseInvoiceLine, line["id"]).new_code
    assert _put(client, h, second, 409, verify=True) == "Finish 1 new item first."


def test_a_short_barcode_becomes_the_item_the_register_sells(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.PosImport.Models import PosItemDaySale
    short, long = "04252614", "042100005264"
    today = datetime.fromisoformat(day()).date()
    with db_session():
        db.session.add(PosItemDaySale(
            store_id=test_store_id, business_date=today, pos_code=long,
            description="CAN", merchandise_code="1", quantity=1, amount_cents=99,
        ))
        db.session.commit()
    found = _call(client, h, "get", f"/products/lookup?code={short}")
    assert found["register_item"]["name"] == "CAN"
    bill = _new(client, h, vendor, day(), _new_line(short, "Can", 2),
                _new_line(long), verify=True)
    [item] = {line["item_id"] for line in bill["lines"]}
    assert _item(client, h, {"id": item})["pos_code"] == long
    for code in (short, long):
        assert _call(client, h, "get", f"/products/lookup?code={code}")["item"]["id"] == item
    # Added by hand it is the same one.
    assert "already exists" in _call(
        client, h, "post", "/items", 409, pos_code=short, name="Can")


def test_a_code_the_store_made_is_kept_as_it_is_sold(
    client, h, vendor, day, test_store_id,
):
    """One in ten of its 8 digits reads as a short barcode."""
    from api.Modules.PosImport.Models import PosItemDaySale
    before, after = "10000007", "10000016"
    today = datetime.fromisoformat(day()).date()

    def sell(code, on, n):
        with db_session():
            db.session.add(PosItemDaySale(
                store_id=test_store_id, business_date=on, pos_code=code,
                description="BUN", merchandise_code="1", quantity=n, amount_cents=99,
            ))
            db.session.commit()

    sell(before, today, 1)
    sold = _add(client, h, before)
    assert sold["pos_code"] == before
    # Not sold yet: whichever way the register sends it later, it counts.
    new = _add(client, h, after)
    for item in (sold, new):
        _count(client, h, item, 10)
        sell(item["pos_code"], today + timedelta(days=4), 1)
    sell(after, today + timedelta(days=4), 3)
    assert _on_hand(client, h, sold) == 9
    assert _on_hand(client, h, new) == 6


def test_a_code_of_zeros_is_an_item_once(client, h, vendor, day):
    first = _new(client, h, vendor, day(), _new_line("0000", "Ice", 2), verify=True)
    again = _new(client, h, vendor, day(), _new_line("0000"), verify=True)
    assert again["lines"][0]["item_id"] == first["lines"][0]["item_id"]


def test_a_price_of_nothing_and_a_deleted_department_are_unfinished(
    client, h, vendor, day, test_store_id,
):
    gone = _department(test_store_id, "Old")
    _department(test_store_id, "Soda")
    bill = _new(client, h, vendor, day(), _new_line("555", "Gum", 1, gone),
                _new_line("666", "Mints", 0))
    assert bill["new_items"] == 1      # a price of nothing is no price
    from api.Modules.DayClose.Models import Department
    with db_session():
        db.session.get(Department, gone).is_active = False
        db.session.commit()
    assert _call(client, h, "get", "/invoices")["rows"][0]["new_items"] == 2
    assert _put(client, h, bill, 409, verify=True) == "Finish 2 new items first."


def test_three_hundred_codes_are_looked_up_as_fast_as_one(client, h, test_store_id):
    from sqlalchemy import event
    from api.Modules.Catalog.Services.products import lookup_scan_codes
    _add(client, h, "049000006346")
    codes = ["049000006346", *(str(n) for n in range(10_000, 10_300))]
    asked: list[str] = []
    with db_session():
        engine = db.session.get_bind()
        note = lambda _c, _cur, sql, *_: asked.append(sql)  # noqa: E731
        event.listen(engine, "before_cursor_execute", note)
        try:
            found = lookup_scan_codes(db.session, test_store_id, codes)
        finally:
            event.remove(engine, "before_cursor_execute", note)
    assert [code for code, one in found.items() if one.item] == ["049000006346"]
    assert len(asked) <= 4


# ── Two people, and another store ──────────────────────────


def test_an_invoice_changed_meanwhile_is_not_written_over(client, h, vendor, day):
    item, other = _add(client, h, "1"), _add(client, h, "2")
    mine = _new(client, h, vendor, day(), _line(item))
    seen = {"seen_at": mine["updated_at"]}
    # The invoice comes to the same: only what is on it is another item.
    theirs = _put(client, h, mine, lines=[_line(other)], **seen)
    refused = _put(client, h, mine, 409, **_as_sent(mine), verify=True, **seen)
    assert refused.startswith("This invoice was changed meanwhile.")
    now = _call(client, h, "get", f"/invoices/{mine['id']}")["invoice"]
    assert (now["lines"][0]["item_id"], now["verified_at"]) == (other["id"], None)
    assert now["updated_at"] == theirs["updated_at"]
    # Paid from the list meanwhile: a page opened before does not undo it.
    _call(client, h, "post", "/invoices/pay", invoice_ids=[mine["id"]],
          paid_how="bank", paid_on=day())
    _put(client, h, mine, 409, status="open", seen_at=now["updated_at"])
    now = _call(client, h, "get", f"/invoices/{mine['id']}")["invoice"]
    assert _put(client, h, mine, verify=True, seen_at=now["updated_at"])["verified_at"]


def test_a_payment_is_of_the_total_the_person_saw(client, h, vendor, day):
    bill = _new(client, h, vendor, day(), paper_total=100)
    pay = {"invoice_ids": [bill["id"]], "paid_how": "check", "paid_on": day()}
    _put(client, h, bill, paper_total=150)
    refused = _call(client, h, "post", "/invoices/pay", 409, total=100, **pay)
    assert refused == "An invoice was changed meanwhile. Look at the total again."
    assert _open(client, h) == [bill["invoice_number"]]
    assert _call(client, h, "post", "/invoices/pay", total=150, **pay)["total"] == 150


def test_another_stores_invoices_are_not_there(client, h, vendor, day, test_store_id):
    """Every question of these pages, asked by the store beside it."""
    from api.Modules.Catalog.Models import PriceBookItem, PurchaseInvoice, Vendor
    from api.Modules.Catalog.Services.invoice_lines import live_departments
    from api.Modules.Catalog.Services.invoices import count_to_verify
    from api.Modules.Catalog.Services.register_items import sold_as
    from api.Modules.DayClose.Models import Department
    from api.Modules.PosImport.Models import PosItemDaySale, PosMerchandiseMap
    from api.Modules.Tenancy.Models import Store
    today = datetime.fromisoformat(day()).date()
    with db_session():
        beside = Store(name="Beside", slug="beside", plan="basic", business_type="cstore")
        db.session.add(beside)
        db.session.flush()
        them = int(beside.id)
        frio = Vendor(store_id=them, name="Frio")
        soda = Department(store_id=them, name="Soda")
        db.session.add_all([frio, soda])
        db.session.flush()
        theirs = PurchaseInvoice(
            store_id=them, vendor_id=frio.id, invoice_number="9",
            invoice_date=today, subtotal_cents=700,
        )
        db.session.add_all([
            theirs, PriceBookItem(store_id=them, pos_code="777", name="Gum"),
            PosMerchandiseMap(store_id=them, merchandise_code="1", department_id=soda.id),
            PosItemDaySale(
                store_id=test_store_id, business_date=today, pos_code="777",
                description="GUM", merchandise_code="1", quantity=1, amount_cents=99),
        ])
        db.session.commit()
        their_id = int(theirs.id)
        assert live_departments(db.session, them) == {soda.id}
        assert live_departments(db.session, test_store_id) == set()
        assert (count_to_verify(db.session, them),
                count_to_verify(db.session, test_store_id)) == (1, 0)
        sold = sold_as(db.session, test_store_id, "777")
        assert (sold.name, sold.department_id) == ("GUM", None)
    assert _call(client, h, "get", "/products/lookup?code=777")["item"] is None
    assert _call(client, h, "get", "/invoices/owed") == {"rows": [], "total": 0}
    assert set(_call(client, h, "get", "/invoices")["counts"].values()) == {0}
    _call(client, h, "get", f"/invoices/{their_id}", 404)
    _call(client, h, "put", f"/invoices/{their_id}", 404, verify=True)
    _call(client, h, "delete", f"/invoices/{their_id}", 404)
    _call(client, h, "post", "/invoices/pay", 404, invoice_ids=[their_id],
          paid_how="cash", paid_on=day())
    _call(client, h, "post", "/invoices/unpay", 404, invoice_ids=[their_id])


@pytest.mark.parametrize("line", [
    {"quantity": 1e-9, "line_total": 1e7}, {"quantity": 1, "line_total": 1e10},
    {"new_code": "555", "new_department_id": 2**31},
])
def test_a_number_no_column_holds_is_refused(client, h, vendor, day, line):
    _call(client, h, "post", "/invoices", 422, vendor_id=vendor,
          invoice_number="1", invoice_date=day(), lines=[line])


def test_the_most_a_line_may_be_is_saved(client, h, vendor, day):
    item = _add(client, h, "1")
    _add(client, h, "2", pack_of_item_id=item["id"], pack_units=100_000)
    bill = _new(client, h, vendor, day(), _line(
        item, 0.001, 1e7, line_total=1e7, buy_unit="case", units_per_case=1),
        verify=True)
    assert bill["verified_at"]


# ── The money ──────────────────────────────────────────────


def test_the_total_is_the_papers_once_typed(client, h, vendor, day):
    bill = _new(
        client, h, vendor, day(), {"description": "Ice", "quantity": 3, "unit_cost": 4},
        {"description": "Empties", "unit_cost": 5, "is_return": True}, tax=0.5,
    )
    assert (bill["total"], bill["paper_total"]) == (7.5, None)
    # Not typed, it follows the lines.
    bill = _put(client, h, bill, lines=[{"description": "Ice", "unit_cost": 4}])
    assert (bill["total"], bill["paper_total"]) == (4.5, None)
    bill = _put(client, h, bill, paper_total=1204.75)
    assert (bill["total"], bill["paper_total"], bill["tax"]) == (1204.75, 1204.75, 0.5)
    # Other lines or another tax: the paper still says what is owed.
    bill = _put(client, h, bill, tax=4.75, lines=[])
    assert (bill["total"], bill["tax"]) == (1204.75, 4.75)
    bill = _put(client, h, bill, notes="x")
    assert bill["paper_total"] == 1204.75
    bill = _put(client, h, bill, paper_total=None)
    assert (bill["total"], bill["paper_total"]) == (4.75, None)
    credit = _new(client, h, vendor, day(), paper_total=-47.08)
    assert credit["total"] == -47.08


# ── Paying ─────────────────────────────────────────────────


def _open(client, h):
    return [r["invoice_number"] for r in
            _call(client, h, "get", "/invoices?tab=not_paid")["rows"]]


def test_one_check_pays_several_invoices(client, h, vendor, day):
    due = _new(client, h, vendor, day(9), paper_total=100, due_date=day(-5))
    later = _new(client, h, vendor, day(2), paper_total=1034.17, due_date=day(-20))
    credit = _new(client, h, vendor, day(1), paper_total=-15.08)
    stays = _new(client, h, vendor, day(), paper_total=7)
    other = _call(client, h, "post", "/vendors", 201, name="Alpha")["vendor"]["id"]
    alone = _new(client, h, other, day(), paper_total=3)
    owed = _call(client, h, "get", "/invoices/owed")
    assert [(r["vendor_name"], r["invoices"], r["total"], r["next_due"])
            for r in owed["rows"]] == [
        ("Frio", 4, 1126.09, day(-5)), ("Alpha", 1, 3.0, None)]
    assert owed["total"] == 1129.09

    three = [due["id"], later["id"], credit["id"]]
    paid = _call(client, h, "post", "/invoices/pay", invoice_ids=three,
                 paid_how="check", check_number=" 1042 ", paid_on=day())
    assert paid == {"invoices": 3, "total": 1119.09}
    for row in _call(client, h, "get", "/invoices?q=1042")["rows"]:
        assert (row["status"], row["paid_how"], row["check_number"], row["paid_on"]) == (
            "paid", "check", "1042", day())
    assert _open(client, h) == [alone["invoice_number"], stays["invoice_number"]]
    # Somebody paid one of them meanwhile: none is half paid.
    refused = _call(client, h, "post", "/invoices/pay", 409, paid_how="cash",
                    invoice_ids=[stays["id"], due["id"]], paid_on=day())
    assert "already paid" in refused
    assert stays["invoice_number"] in _open(client, h)
    # Undo.
    _call(client, h, "post", "/invoices/unpay", invoice_ids=three)
    row = _call(client, h, "get", f"/invoices/{due['id']}")["invoice"]
    assert (row["status"], row["paid_how"], row["check_number"], row["paid_on"]) == (
        "open", "", "", None)
    assert len(_open(client, h)) == 5


def test_what_a_payment_refuses(client, h, vendor, day, test_store_id):
    other = _call(client, h, "post", "/vendors", 201, name="Alpha")["vendor"]["id"]
    a, b = _new(client, h, vendor, day()), _new(client, h, other, day())
    pay = {"paid_how": "cash", "paid_on": day()}
    assert _call(client, h, "post", "/invoices/pay", 409, **pay,
                 invoice_ids=[a["id"], b["id"]]) == "Pay one vendor at a time."
    _call(client, h, "post", "/invoices/pay", 404, **pay, invoice_ids=[a["id"], 999_999])
    _call(client, h, "post", "/invoices/pay", 422, **pay, invoice_ids=[])
    _call(client, h, "post", "/invoices/pay", 422, paid_how="gold",
          paid_on=day(), invoice_ids=[a["id"]])
    reader, token = make_employee_client(
        test_store_id, permissions={"purchases": {"read": True}},
    )
    eh = {"Authorization": f"Bearer {token}"}
    _call(reader, eh, "get", "/invoices/owed")
    for path, body in (("pay", {**pay, "invoice_ids": [a["id"]]}),
                       ("unpay", {"invoice_ids": [a["id"]]})):
        _call(reader, eh, "post", f"/invoices/{path}", 403, **body)


def test_only_cash_is_from_the_register_and_only_a_check_has_a_number(
    client, h, vendor, day,
):
    bill = _new(client, h, vendor, day(), status="paid", paid_how="cash",
                paid_from_register=True, check_number="5", paid_on=day())
    assert (bill["paid_from_register"], bill["check_number"]) == (True, "")
    bill = _put(client, h, bill, paid_how="check", check_number="5")
    assert (bill["paid_from_register"], bill["check_number"]) == (False, "5")
    bill = _put(client, h, bill, paid_how="bank")
    assert (bill["paid_how"], bill["check_number"], bill["paid_on"]) == ("bank", "", day())


# ── Rights ─────────────────────────────────────────────────


def test_verifying_is_a_box_of_its_own(client, h, vendor, day, test_store_id):
    item = _add(client, h, "1")
    buyer, token = make_employee_client(test_store_id, permissions={
        "purchases": {"read": True, "create": True, "update": True},
    })
    eh = {"Authorization": f"Bearer {token}"}
    _new(buyer, eh, vendor, day(), _line(item), verify=True, code=403)
    bill = _new(buyer, eh, vendor, day(), _line(item, 5, 1.9))
    for verify in (True, False):
        _put(buyer, eh, bill, 403, verify=verify)
    _put(client, h, bill, verify=True)
    assert _item(client, h, item)["cost"] == 1.9
    # The buyer may correct it; then it waits for somebody who may verify.
    changed = _put(buyer, eh, bill, lines=[_line(item, 5, 1.8)])
    assert changed["was_verified"] and _item(client, h, item)["cost"] == 1

    checker, token = make_employee_client(
        test_store_id, username_suffix="checker", permissions={
            "purchases": {"read": True, "update": True},
            "purchases_verify": {"update": True},
        },
    )
    ch = {"Authorization": f"Bearer {token}"}
    # Without the price book's box: the invoice's new items are part of it.
    done = _put(checker, ch, bill, verify=True,
                lines=[_line(item, 5, 1.8), _new_line("99999", "Gum", 1)])
    assert done["verified_at"] and done["lines"][1]["item_id"]


def test_the_audit_says_who_verified_and_what_waits(
    client, h, vendor, day, test_store_id,
):
    from api.Modules.Audit.Models import OperatorAuditLog
    bill = _new(client, h, vendor, day(), paper_total=5, verify=True)
    _put(client, h, bill, paper_total=6)
    _put(client, h, bill, verify=True)
    with db_session():
        rows = [(r.action, r.summary.split(", ")[-1]) for r in db.session.query(
            OperatorAuditLog).filter_by(
                store_id=test_store_id, target_type="purchase_invoice",
        ).order_by(OperatorAuditLog.id)]
    named = f"invoice {bill['invoice_number']} (Frio) $6.00"
    assert rows == [
        ("create_purchase_invoice", "verified"),
        ("update_purchase_invoice", "to be verified again"),
        ("verify_purchase_invoice", named),
    ]


# ── What a scan finds ──────────────────────────────────────


@pytest.mark.parametrize("short, long", [
    ("04252614", "042100005264"), ("01234565", "012345000065"),
])
def test_a_short_barcode_finds_the_item_of_its_twelve_digits(
    client, h, short, long,
):
    item = _add(client, h, long)
    assert _call(client, h, "get", f"/products/lookup?code={short}")["item"]["id"] == item["id"]


def test_a_new_store_with_no_timezone(client, h, vendor, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).timezone = ""
        db.session.commit()
    bill = _new(client, h, vendor, utc_now().date().isoformat(),
                _new_line("77", "Hot dog", 1.5, unit_cost=0.4), verify=True)
    item = _call(client, h, "get", f"/items/{bill['lines'][0]['item_id']}")["item"]
    assert (item["cost"], item["price"]) == (0.4, 1.5)


def test_the_registers_words_for_a_code_the_price_book_does_not_have(
    client, h, test_store_id,
):
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosMerchandiseMap, PosTransaction, PosTransactionLine,
    )
    soda = _department(test_store_id)
    code = "049000006346"
    now = datetime.combine(utc_now().date(), datetime.min.time())
    with db_session():
        db.session.add(PosMerchandiseMap(
            store_id=test_store_id, merchandise_code="12", department_id=soda))
        for back, price, over in ((40, 199, None), (2, 219, None), (2, 50, 50)):
            on = now - timedelta(days=back)
            txn = PosTransaction(
                store_id=test_store_id, business_date=on.date(),
                reporting_date=on.date(), source_file=f"T{back}{price}.xml",
                kind="sale", ended_at=on,
            )
            db.session.add(txn)
            db.session.flush()
            db.session.add(PosTransactionLine(
                transaction_id=txn.id, store_id=test_store_id,
                business_date=on.date(), reporting_date=on.date(),
                pos_code="0" + code, quantity=1, amount_cents=price,
                regular_price_cents=price, price_override_cents=over,
            ))
            if over is None:
                db.session.add(PosItemDaySale(
                    store_id=test_store_id, business_date=on.date(),
                    pos_code="0" + code, description=f"COLA {price}",
                    merchandise_code="12", quantity=1, amount_cents=price,
                ))
        db.session.commit()
    found = _call(client, h, "get", f"/products/lookup?code={code}")
    assert found["register_item"] == {
        "name": "COLA 219", "department_id": soda, "price": 2.19}
    assert _call(client, h, "get", "/products/lookup?code=12345")["register_item"] is None
    # Known by the price book: its own words are used.
    _add(client, h, code)
    assert _call(client, h, "get", f"/products/lookup?code={code}")["register_item"] is None
