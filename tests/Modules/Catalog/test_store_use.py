"""A thing on a vendor's invoice the store uses itself (owner,
2026-12-29): bags, cleaner, receipt paper. A person marks its line "For
store use": no item, no stock, still the invoice's money, and an expense
on the Retail P&L (``tests/Modules/RetailPL/test_store_use.py``).
"""
import pytest

from tests._app import db, db_session
from tests.Modules.Catalog.test_verify import (  # noqa: F401
    _add, _as_sent, _call, _count, _line, _new, _new_line, _on_hand, _put,
    day, h, vendor,
)


def _own(name="Paper bags", quantity=1, cost=20.0, **more):
    return {"description": name, "quantity": quantity, "unit_cost": cost,
            "store_use": True, **more}


def _items(client, h):
    return _call(client, h, "get", "/items")["total"]


def test_it_is_money_on_the_invoice_and_nothing_else(client, h, vendor, day):
    cola = _add(client, h, "1")
    _count(client, h, cola, 0)
    bill = _new(client, h, vendor, day(), _line(cola, 10, 10), _own(),
                verify=True, came_after_count=True)
    assert (bill["total"], bill["new_items"], bill["line_count"]) == (120, 0, 2)
    assert [line["store_use"] for line in bill["lines"]] == [False, True]
    bags = bill["lines"][1]
    assert (bags["item_id"], bags["description"], bags["in_stock"]) == (
        None, "Paper bags", False)
    # Verified: the colas are on the shelf, and nobody made an item of it.
    assert (_on_hand(client, h, cola), _items(client, h)) == (10, 1)


def test_it_comes_back_as_it_was_and_goes_only_when_a_person_says_so(
    client, h, vendor, day,
):
    bill = _new(client, h, vendor, day(), _own(), {
        "description": "Delivery", "quantity": 1, "unit_cost": 5})
    # The whole form saved again, as the page sends it.
    kept = _put(client, h, bill, **_as_sent(bill, notes="x"))
    assert [line["store_use"] for line in kept["lines"]] == [True, False]
    # The other way round, one line and then the other.
    sent = _as_sent(bill)["lines"]
    sent[0]["store_use"], sent[1]["store_use"] = False, True
    turned = _put(client, h, bill, lines=sent)
    assert [line["store_use"] for line in turned["lines"]] == [False, True]
    assert turned["total"] == 25


def test_a_line_saved_before_this_has_no_mark(client, h, vendor, day):
    """The page before 2026-12-29 sent no such field; nothing is guessed
    from the words."""
    bill = _new(client, h, vendor, day(),
                {"description": "Shopping bags", "quantity": 1, "unit_cost": 20})
    assert bill["lines"][0]["store_use"] is False


@pytest.mark.parametrize("what", ["item", "code"])
def test_an_item_is_never_for_store_use(client, h, vendor, day, what):
    line = (_line(_add(client, h, "1")) if what == "item"
            else _new_line("070000000012", "Spark", 2.49))
    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor, "invoice_number": "1", "invoice_date": day(),
        "lines": [{**line, "store_use": True}],
    })
    assert resp.status_code == 422
    assert "A line for store use is no item." in resp.text


def test_marked_on_a_verified_one_it_is_verified_again(client, h, vendor, day):
    cola = _add(client, h, "1")
    _count(client, h, cola, 0)
    bill = _new(client, h, vendor, day(), _line(cola, 10, 10),
                {"description": "Bags", "quantity": 1, "unit_cost": 20},
                verify=True, came_after_count=True)
    sent = _as_sent(bill)["lines"]
    sent[1]["store_use"] = True
    changed = _put(client, h, bill, lines=sent)
    assert (changed["verified_at"], changed["was_verified"]) == (None, True)
    again = _put(client, h, changed, verify=True)
    assert again["verified_at"] is not None
    # Its goods came once.
    assert _on_hand(client, h, cola) == 10


def test_sent_back_it_comes_off_the_total(client, h, vendor, day):
    bill = _new(client, h, vendor, day(), _own(cost=50),
                _own("Cleaner", 2, 10, is_return=True))
    assert bill["total"] == 30
    assert bill["lines"][1]["store_use"] is True


def test_a_vendors_words_are_kept_whole(client, h, vendor, day):
    """Bought by the case, its code gone, its name the paper's."""
    bill = _new(client, h, vendor, day(), _own("T-SHIRT BAG 1/6 500CT", 2, 9.99,
                                               buy_unit="case"))
    line = bill["lines"][0]
    assert (line["buy_unit"], line["units_per_case"], line["quantity"]) == (
        "case", None, 2)
    assert _put(client, h, bill, verify=True)["verified_at"] is not None


def test_the_mark_is_only_ever_a_persons():
    """No row of the table holds it by itself."""
    from api.Modules.Catalog.Models import PurchaseInvoiceLine
    column = PurchaseInvoiceLine.__table__.c.store_use
    assert not column.nullable
    with db_session():
        assert db.session.query(PurchaseInvoiceLine).filter_by(
            store_use=True).count() == 0
