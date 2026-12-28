"""How many are left (owner, 2026-12-25): the last count, plus what was
bought since, minus what the register sold since.

Register rows are written the way a booked day writes them: every line
in ``PosTransactionLine`` and the day's sum in ``PosItemDaySale``, so a
sale read twice would show.
"""
from datetime import date, datetime, timedelta

import pytest

from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin

API = "/api/v2/catalog"
# Counted at noon in Austin (18:00 UTC).
NOON = datetime(2026, 12, 1, 18)
DAY = date(2026, 12, 1)
_file = iter(range(1, 10_000))


@pytest.fixture
def h(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    give_admin_boxes(test_store_id, "catalog.delete", "purchases.delete")
    with db_session():
        db.session.get(Store, test_store_id).timezone = "America/Chicago"
        db.session.commit()
    return {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}


def _call(client, h, method, path, status=200, **body):
    if path.startswith("/invoices") and method != "get":
        # Verified as it is saved: only then are its goods in stock.
        body = {"verify": True, **body}
    kwargs = {"json": body} if method in ("post", "put") else {}
    resp = getattr(client, method)(f"{API}{path}", headers=h, **kwargs)
    assert resp.status_code == status, resp.text
    return resp.json() if status < 400 else resp.json()["detail"]


def _add(client, h, code, **fields):
    return _call(client, h, "post", "/items", 201, pos_code=code,
                 **{"name": f"Item {code}", "price": 2, "cost": 1, **fields})["item"]


def _count(item, quantity, at=NOON):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.stock import count_item
    with db_session():
        count_item(
            db.session, db.session.get(PriceBookItem, item["id"]), quantity,
            by_name="Sam", at=at,
        )
        db.session.commit()


def _sell(store_id, code, at, quantity=1, *, day=None, amount=None, **line):
    """One ticket at the register's own clock time, booked."""
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosTransaction, PosTransactionLine,
    )
    day = day or at.date()
    amount = quantity * 200 if amount is None else amount
    superseded = line.pop("superseded", False)
    with db_session():
        txn = PosTransaction(
            store_id=store_id, business_date=day, reporting_date=day,
            source_file=f"PJR{next(_file)}.xml", kind="sale", ended_at=at,
            superseded=superseded,
        )
        db.session.add(txn)
        db.session.flush()
        db.session.add(PosTransactionLine(
            transaction_id=txn.id, store_id=store_id, business_date=day,
            reporting_date=day, pos_code=code, quantity=quantity,
            amount_cents=amount, **line,
        ))
        if not line and not superseded:
            total = db.session.query(PosItemDaySale).filter_by(
                store_id=store_id, business_date=day, pos_code=code,
            ).first()
            if total is None:
                total = PosItemDaySale(
                    store_id=store_id, business_date=day, pos_code=code, quantity=0,
                )
                db.session.add(total)
            total.quantity += quantity if amount >= 0 else -quantity
        db.session.commit()


def _stock(client, h, item):
    return _call(client, h, "get", f"/items/{item['id']}/stock")["stock"]


def _on(day, hour=15):
    return datetime(2026, 12, 1, hour) + timedelta(days=day)


@pytest.fixture
def vendor(client, h):
    return _call(client, h, "post", "/vendors", 201, name="Frio")["vendor"]


def _buy(client, h, vendor, on, number, *lines, status=201, **fields):
    return _call(client, h, "post", "/invoices", status, vendor_id=vendor["id"],
                 invoice_number=number, invoice_date=on, lines=list(lines),
                 another_paper=True, **fields)


def test_a_new_store_has_no_stock_until_somebody_counts(client, h, test_store_id):
    empty = _call(client, h, "get", "/stock")
    assert empty == {
        "rows": [], "total": 0, "page": 1, "total_pages": 1, "low_count": 0,
        "total_value": 0, "sales_through": None,
    }
    item = _add(client, h, "1")
    _sell(test_store_id, "1", _on(0))
    assert _stock(client, h, item) is None
    assert _call(client, h, "get", "/stock")["rows"] == []


def test_every_sale_after_the_count_comes_off_once(client, h, test_store_id):
    item = _add(client, h, "1", cost=1.5, stock_min=3)
    _count(item, 20)
    # Before the count, the same morning and the day before: on the shelf
    # figure already.
    _sell(test_store_id, "1", _on(0, 11), 5)
    _sell(test_store_id, "1", _on(-1), 5)
    # A register day that began before the count and ended after it.
    _sell(test_store_id, "1", _on(0, 13), 1, day=DAY - timedelta(days=1))
    for back in range(0, 8):
        _sell(test_store_id, "1", _on(back), 2)
    row = _stock(client, h, item)
    assert (row["counted"], row["sold"], row["on_hand"]) == (20, 17, 3)
    assert row["counted_by"] == "Sam"
    assert (row["is_low"], row["value"]) == (True, 4.5)
    # One comes back, one more is sold twice over.
    _sell(test_store_id, "1", _on(8), 1, amount=-200)
    _sell(test_store_id, "1", _on(9), 2)
    row = _stock(client, h, item)
    assert (row["on_hand"], row["is_low"]) == (2, True)
    body = _call(client, h, "get", "/stock?low=1")
    assert (body["total"], body["low_count"], body["sales_through"]) == (
        1, 1, "2026-12-10")


def test_what_is_not_a_sale(client, h, test_store_id):
    item = _add(client, h, "1")
    _count(item, 5)
    _sell(test_store_id, "1", _on(0), status="cancel")
    _sell(test_store_id, "1", _on(0), is_fuel=True)
    _sell(test_store_id, "1", _on(0), superseded=True)
    assert _stock(client, h, item)["on_hand"] == 5


def test_counted_again_starts_again(client, h, test_store_id):
    a, b = _add(client, h, "1"), _add(client, h, "2")
    _count(a, 20)
    _count(b, 20)
    for back in range(0, 10):
        _sell(test_store_id, "1", _on(back), 1)
        _sell(test_store_id, "2", _on(back), 1)
    _count(b, 7, at=NOON + timedelta(days=5))
    rows = {r["pos_code"]: r for r in _call(client, h, "get", "/stock")["rows"]}
    assert (rows["1"]["on_hand"], rows["2"]["on_hand"]) == (10, 2)
    # Not followed any more.
    _call(client, h, "delete", f"/items/{a['id']}/count")
    assert _stock(client, h, a) is None
    # A deleted item that comes back was not counted.
    _call(client, h, "delete", f"/items/{b['id']}")
    assert _stock(client, h, _add(client, h, "2")) is None


def test_the_register_spells_the_barcode_its_own_way(client, h, test_store_id):
    item = _add(client, h, "049000006346")
    _count(item, 10)
    for at, code in enumerate(("049000006346", "04900000634", "0049000006346", "49000006346")):
        _sell(test_store_id, code, _on(at * 2))
    assert _stock(client, h, item)["sold"] == 4


def test_another_items_own_code_is_not_a_spelling_of_this_one(
    client, h, test_store_id,
):
    # A code the store made up reads like the short barcode of the other.
    _sell(test_store_id, "10000016", _on(-3))
    made = _add(client, h, "10000016")
    other = _add(client, h, "100100000006")
    _count(made, 50)
    _sell(test_store_id, "100100000006", _on(3), 5)     # nobody counted that one
    assert _stock(client, h, made)["on_hand"] == 50
    _count(other, 9)
    rows = {r["pos_code"]: r for r in _call(client, h, "get", "/stock")["rows"]}
    assert rows["10000016"]["on_hand"] == _stock(client, h, made)["on_hand"] == 50


def test_a_shelf_is_the_same_asked_for_alone_or_with_the_others(
    client, h, test_store_id,
):
    # Both have an item: the code the store made, and the product whose
    # short barcode it reads like. The register pads that one's zeros.
    _sell(test_store_id, "10000016", _on(-3))
    made, product = _add(client, h, "10000016"), _add(client, h, "100100000006")
    _count(made, 50)
    _sell(test_store_id, "0100100000006", _on(3), 5)
    assert _stock(client, h, made)["on_hand"] == 50
    _count(product, 20)
    rows = {r["pos_code"]: r for r in _call(client, h, "get", "/stock")["rows"]}
    for item, left in ((made, 50), (product, 15)):
        assert rows[item["pos_code"]]["on_hand"] == left
        assert _stock(client, h, item)["on_hand"] == left


@pytest.mark.parametrize("counted, other", [
    ("0049000006346", "049000006346"), ("049000006346", "0049000006346"),
])
def test_two_items_of_one_barcode_each_keep_their_own_sales(
    client, h, test_store_id, counted, other,
):
    """As the price file of an older version made them."""
    from api.Modules.Catalog.Models import PriceBookItem
    with db_session():
        rows = [PriceBookItem(store_id=test_store_id, pos_code=code, name=code)
                for code in (counted, other)]
        db.session.add_all(rows)
        db.session.commit()
        first, second = ({"id": row.id} for row in rows)
    _count(first, 50)
    _sell(test_store_id, other, _on(5), 7)
    assert _stock(client, h, first)["on_hand"] == 50
    _count(second, 20)
    _sell(test_store_id, counted, _on(6), 2)
    # Nobody's own spelling: the older item's, whoever asks.
    _sell(test_store_id, "49000006346", _on(7), 3)
    left = {counted: 45, other: 13}
    assert left == {r["pos_code"]: r["on_hand"] for r in
                    _call(client, h, "get", "/stock")["rows"]}
    assert [_stock(client, h, one)["on_hand"] for one in (first, second)] == [45, 13]


@pytest.mark.parametrize("carton", [False, True])
def test_a_deleted_double_takes_no_sales_from_the_live_one(
    client, h, test_store_id, carton,
):
    """The deleted one has the very code the register sends, the live one
    writes it another way: stock and cost are the live one's."""
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.PosImport.Services.transaction_lines import (
        list_transaction_lines,
    )
    single = _add(client, h, "111", cost=0.1)
    with db_session():
        rows = [
            PriceBookItem(
                store_id=test_store_id, pos_code="049000006346", name="Old",
                cost_cents=100, is_active=False,
                pack_of_item_id=single["id"] if carton else None, pack_units=10,
            ),
            PriceBookItem(
                store_id=test_store_id, pos_code="0049000006346", name="Cola",
                cost_cents=300,
            ),
        ]
        db.session.add_all(rows)
        db.session.commit()
        live = {"id": rows[1].id}
    _count(single, 200)
    _count(live, 50)
    _sell(test_store_id, "049000006346", _on(5), 3)
    assert [_stock(client, h, one)["on_hand"] for one in (single, live)] == [200, 47]
    assert {r["pos_code"]: r["on_hand"] for r in
            _call(client, h, "get", "/stock")["rows"]} == {
        "111": 200, "0049000006346": 47}
    with db_session():
        assert list_transaction_lines(
            db.session, test_store_id, _on(5).date(), _on(5).date(),
        )["total_cost"] == 9.0


def test_a_sale_that_reads_two_ways_leaves_one_shelf(client, h, test_store_id):
    """Both barcodes are items; the register sends the 11 digits either
    is written with. The list and each item's page say the same."""
    pair = [_add(client, h, code) for code in ("123456789050", "012345678905")]
    for item in pair:
        _count(item, 100)
    _sell(test_store_id, "12345678905", _on(5), 2)
    alone = {item["pos_code"]: _stock(client, h, item)["on_hand"] for item in pair}
    assert sorted(alone.values()) == [98, 100]
    assert alone == {r["pos_code"]: r["on_hand"] for r in
                     _call(client, h, "get", "/stock")["rows"]}


@pytest.mark.parametrize("how", ["another code", "deleted"])
def test_a_sale_that_reads_two_ways_moves_to_no_other_shelf(
    client, h, test_store_id, how,
):
    """The one it was taken from gets another code, or is deleted."""
    first, second = (
        _add(client, h, code) for code in ("123456789050", "012345678905"))
    for item in (first, second):
        _count(item, 100)
    _sell(test_store_id, "12345678905", _on(5), 2)
    assert [_stock(client, h, i)["on_hand"] for i in (first, second)] == [98, 100]
    if how == "deleted":
        _call(client, h, "delete", f"/items/{first['id']}")
    else:
        _call(client, h, "put", f"/items/{first['id']}", pos_code="555000111222")
        assert _stock(client, h, first)["on_hand"] == 98
    assert _stock(client, h, second)["on_hand"] == 100


def test_a_deleted_code_the_store_made_keeps_its_sales(client, h, test_store_id):
    """It reads like the short barcode of another item, which the
    register sends with 12 digits: what is sold under the 8 is not that."""
    from api.Modules.PosImport.Services.transaction_lines import (
        list_transaction_lines,
    )
    _sell(test_store_id, "10000016", _on(-3))
    made = _add(client, h, "10000016", cost=1)
    product = _add(client, h, "100100000006", cost=30)
    _count(product, 20)

    def costs():
        with db_session():
            return [row["cost"] for row in list_transaction_lines(
                db.session, test_store_id, _on(-3).date(), _on(9).date(),
            )["rows"]]

    assert costs() == [1.0]
    _call(client, h, "delete", f"/items/{made['id']}")
    assert costs() == [1.0]
    _sell(test_store_id, "10000016", _on(5), 1)
    assert costs() == [1.0, 1.0]
    _sell(test_store_id, "100100000006", _on(6), 2)
    assert costs() == [60.0, 1.0, 1.0]
    assert _stock(client, h, product)["on_hand"] == 18
    assert [r["on_hand"] for r in _call(client, h, "get", "/stock")["rows"]] == [18]


def _price_file(*rows):
    from tests._xlsx import make_xlsx
    from tests.Modules.Catalog.test_universal_products import HEADER, _row
    return make_xlsx([HEADER, *(_row(code, "CAN", unit_cost=1, retail=2) for code in rows)])


@pytest.mark.parametrize("how", ["add", "recode", "file"])
def test_setting_up_one_item_moves_no_other_shelf(client, h, test_store_id, how):
    from tests.Modules.Catalog.test_universal_products import _post_import
    # The register sold a code that reads like this item's short barcode.
    counted, second = _add(client, h, "100100000006"), _add(client, h, "77")
    _count(counted, 50)
    _sell(test_store_id, "10000016", _on(3), 7)
    left = _stock(client, h, counted)["on_hand"]
    # It gets an item of its own: from now on its sales are that one's.
    if how == "add":
        second = _add(client, h, "10000016")
    elif how == "recode":
        _call(client, h, "put", f"/items/{second['id']}", pos_code="10000016")
    else:
        file = _price_file("10000016")
        assert _post_import(client, h, file, apply=True).json()["items_new"] == 1
    assert _stock(client, h, counted)["on_hand"] == left
    if how == "add":
        _call(client, h, "delete", f"/items/{second['id']}")
    elif how == "recode":
        _call(client, h, "put", f"/items/{second['id']}", pos_code="78")
    assert _stock(client, h, counted)["on_hand"] == left


def test_a_file_with_one_barcode_in_three_spellings_makes_one_item(
    client, h, test_store_id,
):
    from tests.Modules.Catalog.test_universal_products import _post_import
    file = _price_file("049000006346", "04900000634", "0049000006346", "49000006346")
    for new in (1, 0):
        r = _post_import(client, h, file, apply=True).json()
        assert r["items_new"] == new
        assert {i["code"]: i["count"] for i in r["issues"]} == {"duplicate_code": 3}
    [item] = _call(client, h, "get", "/items")["rows"]
    _count(item, 50)
    _sell(test_store_id, "0049000006346", _on(3), 6)
    assert _stock(client, h, item)["on_hand"] == 44


def test_a_carton_takes_its_singles(client, h, test_store_id, vendor):
    pack = _add(client, h, "1", stock_min=30)
    carton = _add(client, h, "2", pack_of_item_id=pack["id"], pack_units=10)
    _count(carton, 50)
    _sell(test_store_id, "2", _on(0))
    _sell(test_store_id, "1", _on(5), 3)
    _buy(client, h, vendor, "2026-12-03", "1",
         {"item_id": carton["id"], "buy_unit": "case", "units_per_case": 3, "unit_cost": 210})
    for item in (pack, carton):
        row = _stock(client, h, item)
        assert (row["item_id"], row["received"], row["sold"], row["on_hand"]) == (
            pack["id"], 30, 13, 67)
        assert _call(client, h, "get", f"/items/{item['id']}/stock")["item"] == {
            "item_id": pack["id"], "pos_code": "1", "name": "Item 1",
            "case_size": None, "packs": [{
                "item_id": carton["id"], "pos_code": "2", "name": "Item 2",
                "units": 10}]}
    # One row for the two of them.
    assert _call(client, h, "get", "/stock")["total"] == 1


def test_bought_since_the_count(client, h, vendor):
    item = _add(client, h, "1")
    _count(item, 10)
    line = {"item_id": item["id"], "quantity": 4, "unit_cost": 1}
    _buy(client, h, vendor, "2026-11-30", "a", line)
    _buy(client, h, vendor, "2026-12-02", "b", {**line, "buy_unit": "case", "units_per_case": 6})
    _buy(client, h, vendor, "2026-12-03", "c", {**line, "is_return": True})
    row = _stock(client, h, item)
    assert (row["received"], row["on_hand"]) == (20, 30)


def test_an_invoice_of_the_day_of_the_count_asks_once(client, h, vendor):
    item, other = _add(client, h, "1"), _add(client, h, "2")
    _count(item, 10)
    line = {"item_id": item["id"], "quantity": 4, "unit_cost": 1}
    asked = _buy(client, h, vendor, "2026-12-01", "a", line, status=409)
    assert (asked["code"], asked["item"], asked["more"]) == (
        "counted_same_day", "Item 1", 0)
    # Nothing was saved, and an item nobody counted asks nothing.
    assert _call(client, h, "get", "/invoices")["total"] == 0
    _buy(client, h, vendor, "2026-12-01", "b", {**line, "item_id": other["id"]})
    # On the shelf when counted: in the count already.
    before = _buy(client, h, vendor, "2026-12-01", "a", line, came_after_count=False)
    assert _stock(client, h, item)["on_hand"] == 10
    after = _buy(client, h, vendor, "2026-12-01", "c", line, came_after_count=True)
    assert _stock(client, h, item)["on_hand"] == 14
    # Saved again: it was answered.
    url = f"/invoices/{after['invoice']['id']}"
    _call(client, h, "put", url, lines=[{**line, "quantity": 5}])
    assert _stock(client, h, item)["on_hand"] == 15
    # A new date is a new question; another day needs none.
    _call(client, h, "put", url, invoice_date="2026-12-02")
    assert _stock(client, h, item)["on_hand"] == 15
    assert _call(client, h, "put", url, 409, invoice_date="2026-12-01")["code"] == (
        "counted_same_day")
    assert before["invoice"]["line_count"] == 1


def test_each_item_keeps_its_own_answer(client, h, vendor):
    a, b, c = (_add(client, h, code) for code in "123")
    for item in (a, b, c):
        _count(item, 10)

    def line(item, quantity):
        return {"item_id": item["id"], "quantity": quantity, "unit_cost": 1}
    bill = _buy(client, h, vendor, "2026-12-01", "a", line(a, 48),
                came_after_count=True)
    url = f"/invoices/{bill['invoice']['id']}"
    # Two forgotten items: asked about them, and only them.
    more = [line(a, 48), line(b, 5), line(c, 6)]
    asked = _call(client, h, "put", url, 409, lines=more)
    assert (asked["item"], asked["more"]) == ("Item 2", 1)
    _call(client, h, "put", url, lines=more, came_after_count=False)
    assert [_stock(client, h, item)["on_hand"] for item in (a, b, c)] == [58, 10, 10]


def test_a_deleted_carton_keeps_what_it_sold(client, h, test_store_id, vendor):
    pack = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=pack["id"], pack_units=10)
    _count(pack, 100)
    _buy(client, h, vendor, "2026-12-02", "a",
         {"item_id": carton["id"], "quantity": 5, "unit_cost": 10})
    _sell(test_store_id, "2", _on(5), 3)
    _sell(test_store_id, "1", _on(5), 20)
    assert _stock(client, h, pack)["on_hand"] == 100
    _call(client, h, "delete", f"/items/{carton['id']}")
    assert _stock(client, h, pack)["on_hand"] == 100


def test_the_stock_of_one_department(client, h, test_store_id):
    from tests.Modules.Catalog.test_verify import _department
    soda, snacks = (_department(test_store_id, n) for n in ("Soda", "Snacks"))
    for code, department in (("1", soda), ("2", snacks), ("3", None)):
        item = client.post(f"{API}/items", headers=h, json={
            "pos_code": code, "name": code, "price": 2, "department_id": department,
        }).json()["item"]
        client.post(f"{API}/items/{item['id']}/count", headers=h, json={"quantity": 3})
    names = lambda more: [  # noqa: E731
        r["name"] for r in client.get(f"{API}/stock{more}", headers=h).json()["rows"]]
    assert names("") == ["1", "2", "3"]
    assert (names(f"?department_id={soda}"), names(f"?department_id={snacks}")) == (
        ["1"], ["2"])


def test_low_is_at_the_number_not_under_it(client, h, test_store_id):
    item, none_left = _add(client, h, "1", stock_min=10), _add(client, h, "2", stock_min=0)
    _count(item, 11)
    _count(none_left, 1)
    low = lambda: _call(client, h, "get", "/stock")["low_count"]
    assert low() == 0
    _sell(test_store_id, "1", _on(0))
    assert low() == 1
    _sell(test_store_id, "2", _on(0))
    assert low() == 2


def _today(test_store_id, ahead=0):
    from api.Core.Clock import store_local_today
    with db_session():
        return store_local_today(db.session, test_store_id) + timedelta(days=ahead)


def test_an_invoice_dated_ahead_waits_for_its_day(client, h, test_store_id, vendor):
    item = _add(client, h, "1")
    _count(item, 50)
    line = {"item_id": item["id"], "quantity": 4, "unit_cost": 1}
    _buy(client, h, vendor, _today(test_store_id, 1).isoformat(), "a", line)
    assert _stock(client, h, item)["on_hand"] == 50
    _buy(client, h, vendor, _today(test_store_id).isoformat(), "b", line)
    assert _stock(client, h, item)["on_hand"] == 54


def test_a_new_scan_code_keeps_the_stock(client, h, test_store_id, vendor):
    item, same = _add(client, h, "1"), _add(client, h, "9")
    line = {"item_id": item["id"], "quantity": 4, "unit_cost": 1}
    for one in (item, same):
        _count(one, 50)
        _buy(client, h, vendor, "2026-12-02", one["pos_code"],
             {**line, "item_id": one["id"]})
        _sell(test_store_id, one["pos_code"], _on(5), 20)
    url = f"/items/{item['id']}"
    before = _stock(client, h, item)
    assert before["on_hand"] == 34
    _call(client, h, "put", url, pos_code="77")
    # The same count, by the same person, at the same time.
    assert _stock(client, h, item) == {**before, "pos_code": "77"}
    # An older invoice typed since, and sales that come in since, count
    # like they do for an item that kept its code.
    for one, code in ((item, "77"), (same, "9")):
        _buy(client, h, vendor, "2026-12-03", f"late {code}",
             {**line, "item_id": one["id"], "quantity": 24})
        _sell(test_store_id, code, _on(6), 2)
    assert [_stock(client, h, one)["on_hand"] for one in (item, same)] == [56, 56]
    # Back again: what sold under the first code is not taken twice.
    _call(client, h, "put", url, pos_code="1")
    assert _stock(client, h, item)["on_hand"] == 56


def test_linking_a_carton_or_taking_it_off_keeps_the_stock(
    client, h, test_store_id, vendor,
):
    pack = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=pack["id"], pack_units=10)
    _count(pack, 100)
    _sell(test_store_id, "2", _on(5), 3)
    _buy(client, h, vendor, "2026-12-03", "a",
         {"item_id": carton["id"], "quantity": 2, "unit_cost": 10})
    left = lambda: _stock(client, h, pack)["on_hand"]
    url = f"/items/{carton['id']}"
    assert left() == 90
    _call(client, h, "put", url, pack_of_item_id=None)
    assert left() == 90
    # It sold and bought on its own before it is linked again.
    _sell(test_store_id, "2", _on(6), 1)
    _call(client, h, "put", url, pack_of_item_id=pack["id"], pack_units=10)
    assert left() == 90
    _sell(test_store_id, "2", _on(7), 1)
    assert left() == 80
    # How many it holds was typed wrong: the 2 bought and the 4 that sold
    # off this shelf are 5 each, 100 + 10 - 20. The one it sold while it
    # stood alone never was on it.
    # The page sends the code with it, as it was.
    _call(client, h, "put", url, pack_units=5, pos_code="2")
    assert left() == 90
    # Deleted, and its code added as an item of its own.
    _call(client, h, "delete", url)
    assert left() == 90
    assert _add(client, h, "2")["pack_of_item_id"] is None
    assert left() == 90


@pytest.mark.parametrize("away", ["", "recoded", "taken off", "recoded, taken off"])
@pytest.mark.parametrize("alone", [0, 3])
def test_a_wrong_number_in_a_carton_is_corrected_for_what_sold_off_its_shelf(
    client, h, test_store_id, alone, away,
):
    """Whatever its scan code was and wherever it was in between; what it
    sold before it was linked is none of this shelf's business."""
    pack, carton = _add(client, h, "1"), _add(client, h, "2")
    url, link = f"/items/{carton['id']}", {"pack_of_item_id": pack["id"], "pack_units": 10}
    _count(pack, 100)
    if alone:
        _sell(test_store_id, "2", _on(5), alone)
    _call(client, h, "put", url, **link)
    _sell(test_store_id, "2", _on(6), 4)
    if "recoded" in away:
        _call(client, h, "put", url, pos_code="7")
    if "taken off" in away:
        _call(client, h, "put", url, pack_of_item_id=None)
        _sell(test_store_id, "7" if "recoded" in away else "2", _on(6, 15), 2)
        _call(client, h, "put", url, **{**link, "pack_units": 6})
    left = lambda: _stock(client, h, pack)["on_hand"]
    assert left() == 60                 # no link or code moved any
    _call(client, h, "put", url, pack_units=12)
    assert left() == 100 - 4 * 12
    _sell(test_store_id, "7" if "recoded" in away else "2", _on(7), 1)
    assert left() == 100 - 5 * 12
    # A new scan code and the right number in one save: the code moves
    # nothing, the number does.
    _call(client, h, "put", url, pos_code="9", pack_units=8)
    assert left() == 100 - 5 * 8


def test_a_new_scan_code_and_a_new_single_in_one_save(client, h, test_store_id):
    """The new code was sold while it was nobody's: not off this shelf."""
    pack, carton = _add(client, h, "1"), _add(client, h, "2")
    _count(pack, 100)
    _sell(test_store_id, "7", _on(5), 3)
    _sell(test_store_id, "2", _on(5), 2)
    url, left = f"/items/{carton['id']}", lambda: _stock(client, h, pack)["on_hand"]
    _call(client, h, "put", url, pos_code="7", pack_of_item_id=pack["id"], pack_units=10)
    assert left() == 100
    _sell(test_store_id, "7", _on(6), 1)
    assert left() == 90
    _call(client, h, "put", url, pos_code="8", pack_of_item_id=None)
    _sell(test_store_id, "8", _on(6, 20), 1)
    assert left() == 90


def test_a_number_corrected_on_another_single_moves_the_first_ones_shelf_not(
    client, h, vendor,
):
    """Two cartons of 10 came while it hung on the first single."""
    first, second, carton = (_add(client, h, code) for code in "123")
    _count(first, 100)
    _count(second, 50)
    url = f"/items/{carton['id']}"
    _call(client, h, "put", url, pack_of_item_id=first["id"], pack_units=10)
    _buy(client, h, vendor, str(_on(5).date()), "A1",
         {"item_id": carton["id"], "quantity": 2, "unit_cost": 5}, verify=True)
    left = lambda: [_stock(client, h, i)["on_hand"] for i in (first, second)]
    assert left() == [120, 50]              # 100 + 2 x 10
    _call(client, h, "put", url, pack_of_item_id=second["id"], pack_units=10)
    _call(client, h, "put", url, pack_units=12)
    assert left() == [120, 50]


def test_a_number_corrected_is_that_cartons_alone(client, h, test_store_id):
    """Two cartons sold under codes they no longer have."""
    single, ten, five = (_add(client, h, code) for code in "123")
    _count(single, 200)
    for box, units in ((ten, 10), (five, 5)):
        _call(client, h, "put", f"/items/{box['id']}",
              pack_of_item_id=single["id"], pack_units=units)
    _sell(test_store_id, "2", _on(5), 3)
    _sell(test_store_id, "3", _on(5), 4)
    for box, code in ((ten, "8"), (five, "9")):
        _call(client, h, "put", f"/items/{box['id']}", pos_code=code)
    assert _stock(client, h, single)["on_hand"] == 150      # 200 - 3x10 - 4x5
    _call(client, h, "put", f"/items/{ten['id']}", pack_units=12)
    assert _stock(client, h, single)["on_hand"] == 144      # 200 - 3x12 - 4x5


def test_a_count_of_before_keeps_what_sold_before_it_was_kept_item_by_item(
    client, h, test_store_id,
):
    """``sold_before``: in singles, all there was to say until then."""
    from api.Modules.Catalog.Models import ItemCount
    item = _add(client, h, "1")
    _count(item, 100)
    row = db.session.query(ItemCount).filter_by(item_id=item["id"]).one()
    row.sold_before = 7
    db.session.commit()
    _sell(test_store_id, "1", _on(5), 2)
    assert _stock(client, h, item)["on_hand"] == 100 - 7 - 2
    _call(client, h, "put", f"/items/{item['id']}", pos_code="5")
    assert _stock(client, h, item)["on_hand"] == 100 - 7 - 2


def test_an_invoice_deleted_after_its_carton_was_linked_or_taken_off(
    client, h, vendor,
):
    """Its goods come off the shelf they went on, and no other."""
    pack, carton = _add(client, h, "1"), _add(client, h, "2")
    _count(pack, 100)
    left = lambda: _stock(client, h, pack)["on_hand"]
    link = {"pack_of_item_id": pack["id"], "pack_units": 10}
    url = f"/items/{carton['id']}"
    line = {"item_id": carton["id"], "quantity": 5, "unit_cost": 10}
    alone = _buy(client, h, vendor, "2026-12-03", "a", line)["invoice"]
    _call(client, h, "put", url, **link)
    linked = _buy(client, h, vendor, "2026-12-04", "b", line)["invoice"]
    assert left() == 150
    # Saved again after the link: still not the single's.
    _call(client, h, "put", f"/invoices/{alone['id']}", lines=[line])
    assert left() == 150
    _call(client, h, "delete", f"/invoices/{alone['id']}")
    assert left() == 150
    _call(client, h, "put", url, pack_of_item_id=None)
    assert left() == 150
    _call(client, h, "delete", f"/invoices/{linked['id']}")
    assert left() == 100


def test_a_carton_gets_a_new_scan_code(client, h, test_store_id):
    pack = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=pack["id"], pack_units=10)
    _count(pack, 100)
    _sell(test_store_id, "2", _on(5), 3)
    _sell(test_store_id, "1", _on(5), 1)
    _call(client, h, "put", f"/items/{carton['id']}", pos_code="22")
    assert _stock(client, h, pack)["on_hand"] == 69


def test_counting_and_finding(client, h):
    a = _add(client, h, "111", name="Cola", stock_min=5)
    _add(client, h, "222", name="Chips")
    got = _call(client, h, "post", f"/items/{a['id']}/count", quantity=4)["stock"]
    assert (got["on_hand"], got["is_low"], got["value"]) == (4, True, 4)
    assert got["counted_by"]
    assert _call(client, h, "get", "/stock?q=col")["total"] == 1
    assert _call(client, h, "get", "/stock?q=chi")["total"] == 0
    for bad in (-1, None):
        _call(client, h, "post", f"/items/{a['id']}/count", 422, quantity=bad)


def test_the_timezone_comes_before_the_first_count(client, h, test_store_id):
    """A brand-new store has none saved: an evening's count would land
    on the next day, and the register's sales hours away from it."""
    from api.Modules.Tenancy.Models import Store
    a = _add(client, h, "90001")
    assert _call(client, h, "get", f"/items/{a['id']}/stock")["needs_timezone"] is False
    with db_session():
        db.session.get(Store, test_store_id).timezone = ""
        db.session.commit()
    shelf = _call(client, h, "get", f"/items/{a['id']}/stock")
    assert shelf["needs_timezone"] is True and shelf["stock"] is None
    refused = _call(client, h, "post", f"/items/{a['id']}/count", 409, quantity=3)
    assert "timezone" in refused
    assert _call(client, h, "get", f"/items/{a['id']}/stock")["stock"] is None
