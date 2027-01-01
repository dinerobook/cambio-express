"""Purchases (owner, 2026-12-25): bought by the case or the piece, what
an item cost on which day, and the price to look at when a cost goes up.

* cost of one = the item's lines / the single items on them, free goods
  averaged in; goods sent back and an all-free item change no cost;
* an older invoice typed late never changes today's cost;
* an invoice says an item's cost once, at its first Verify: corrected,
  or deleted, it moves no cost;
* a carton and its single share one cost;
* a price changes only when a person says so, and the register still
  selling at the old one does not undo it.
"""
from datetime import date, datetime, timedelta

import pytest

from api.Core.Clock import store_local_today, utc_now
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Catalog._costs import cost_on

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
    return client.post(f"{API}/vendors", headers=h, json={"name": "Frio"}).json()["vendor"]


def _call(client, h, method, path, status=200, **body):
    if path.startswith("/invoices") and method != "get":
        # Verified as it is saved: only then does it count.
        body = {"verify": True, **body}
    kwargs = {"json": body} if method in ("post", "put") else {}
    resp = getattr(client, method)(f"{API}{path}", headers=h, **kwargs)
    assert resp.status_code == status, resp.text
    return resp.json() if status < 400 else resp.json()["detail"]


def _add(client, h, code, **fields):
    return _call(client, h, "post", "/items", 201, pos_code=code,
                 **{"name": f"Item {code}", "price": 2, **fields})["item"]


def _item(client, h, item):
    return _call(client, h, "get", f"/items/{item['id']}")["item"]


_number = iter(range(1, 10_000))


def _buy(client, h, vendor, on, *lines, status=201, **fields):
    return _call(
        client, h, "post", "/invoices", status, vendor_id=vendor["id"],
        invoice_number=str(next(_number)), invoice_date=on, lines=list(lines),
        another_paper=True,
        **fields,
    )


def _case(item, quantity=1, cost=34.20, size=24, **more):
    return {"item_id": item["id"], "buy_unit": "case", "units_per_case": size,
            "quantity": quantity, "unit_cost": cost, **more}


def _each(item, quantity=1, cost=1.0, **more):
    return {"item_id": item["id"], "quantity": quantity, "unit_cost": cost, **more}


def _checks(client, h):
    return _call(client, h, "get", "/price-checks")


# ── What one costs ─────────────────────────────────────────


def test_two_cases_and_a_free_one(client, h, day, vendor):
    item = _add(client, h, "1", cost=1.38)
    saved = _buy(client, h, vendor, day(), _case(item, 2), _case(item, 1, 0))
    assert saved["items_cost_updated"] == 1
    line = saved["invoice"]["lines"][0]
    assert (line["buy_unit"], line["units_per_case"], line["line_total"]) == (
        "case", 24, 68.4)
    now = _item(client, h, item)
    # 68.40 / 72, and the case as it was billed with what it came to.
    assert (now["cost"], now["case_size"], now["case_cost"], now["case_discount"]) == (
        0.95, 24, 34.2, 11.4)
    assert now["vendor_id"] == vendor["id"]


def test_a_case_with_no_discount_says_none(client, h, day, vendor):
    item = _add(client, h, "1", case_discount=2)
    _buy(client, h, vendor, day(), _case(item, 3))
    now = _item(client, h, item)
    assert (now["cost"], now["case_cost"], now["case_discount"]) == (1.43, 34.2, None)


def test_bought_by_the_piece_leaves_the_case_alone(client, h, day, vendor):
    item = _add(client, h, "1", case_size=12, case_cost=9)
    _buy(client, h, vendor, day(), _each(item, 6, 0.8))
    now = _item(client, h, item)
    assert (now["cost"], now["case_size"], now["case_cost"]) == (0.8, 12, 9)


def test_goods_sent_back_and_free_goods_change_no_cost(client, h, day, vendor):
    item = _add(client, h, "1", cost=1.5)
    saved = _buy(
        client, h, vendor, day(), _case(item, 1, is_return=True),
        _each(item, 5, 0),
    )
    assert saved["items_cost_updated"] == 0
    assert saved["invoice"]["total"] == -34.2
    assert saved["invoice"]["lines"][0]["is_return"] is True
    assert _item(client, h, item)["cost"] == 1.5


def test_a_case_needs_its_size(client, h, day, vendor):
    item = _add(client, h, "1")
    assert _buy(client, h, vendor, day(), _case(item, size=None), status=409) == (
        'Type how many are in a case of "Item 1".')
    # A line with no item is not stock: it may say "case" alone.
    _buy(client, h, vendor, day(), {"description": "Ice", "buy_unit": "case"})


# ── On which day ───────────────────────────────────────────


def _cost_on(item, on):
    from api.Modules.Catalog.Models import PriceBookItem
    with db_session():
        row = db.session.get(PriceBookItem, item["id"])
        return cost_on(row.store_id, row.id, date.fromisoformat(on))


def test_an_older_invoice_typed_late_leaves_todays_cost(client, h, day, vendor):
    item = _add(client, h, "1")
    _buy(client, h, vendor, day(10), _each(item, 1, 1.2))
    saved = _buy(client, h, vendor, day(30), _each(item, 1, 1.0))
    assert saved["items_cost_updated"] == 0
    assert _item(client, h, item)["cost"] == 1.2
    assert [_cost_on(item, day(n)) for n in (31, 30, 11, 10, 0)] == [
        100, 100, 100, 120, 120]


def test_an_invoice_beats_an_older_typed_cost_and_a_typed_one_stays(
    client, h, day, vendor,
):
    item = _add(client, h, "1", cost=1)
    saved = _buy(client, h, vendor, day(5), _each(item, 1, 1.3))
    assert _item(client, h, item)["cost"] == 1.3
    # Typed after the invoice: it stays, also when the invoice is only
    # marked paid with the same lines.
    _call(client, h, "put", f"/items/{item['id']}", cost=1.4)
    url = f"/invoices/{saved['invoice']['id']}"
    again = _call(
        client, h, "put", url, lines=[_each(item, 1, 1.3)],
        invoice_date=day(5), paid_on=day(),
    )
    assert again["items_cost_updated"] == 0
    assert _item(client, h, item)["cost"] == 1.4


def test_the_list_reads_its_own_store_only() -> None:
    """With 50,000 stores (owner, 2026-12-28) a search read the vendors of
    all of them, and the plain list counted through the vendors."""
    from api.Modules.Catalog.Services.invoices import invoices_query
    with db_session():
        plain = str(invoices_query(db.session, 1))
        assert "JOIN" not in plain
        for asked in ({"q": "cola"}, {"sort": "vendor"}):
            sql = str(invoices_query(db.session, 1, **asked))
            assert "retail_vendor.store_id = " in sql


def test_after_verify_an_invoice_moves_no_cost(client, h, day, vendor):
    """"item aur uski cost ka invoice se koi lena dena nahi ha" (owner,
    2026-12-28): what is wrong the person puts right on the item."""
    a, b = _add(client, h, "1", cost=1), _add(client, h, "2")
    first = _buy(client, h, vendor, day(9), _each(a, 1, 1.1))
    saved = _buy(client, h, vendor, day(3), _each(a, 1, 1.5))
    url = f"/invoices/{saved['invoice']['id']}"

    def costs():
        return [_item(client, h, a)["cost"], _item(client, h, b)["cost"],
                *(_cost_on(a, day(n)) for n in (20, 9, 3, 0))]

    assert costs() == [1.5, 0, 110, 110, 150, 150]
    # Another item on it: that one's cost was not said yet.
    both = [_each(a, 1, 1.5), _each(b, 1, 0.7)]
    assert _call(client, h, "put", url, lines=both)["items_cost_updated"] == 1
    said = [1.5, 0.7, 110, 110, 150, 150]
    assert costs() == said
    for later in (
        dict(lines=[_each(a, 1, 1.9), _each(b, 2, 0.9)]),   # an amount
        dict(invoice_date=day(20)), dict(invoice_date=day()),
        dict(lines=[_each(a, 1, 8), _each(b, 1, 8)], verify=False), dict(),  # in two saves
        dict(lines=[_each(a, 1, 9), _each(b, 1, 9)]),
        dict(lines=[_each(b, 1, 0.9)]),                     # taken off
    ):
        assert _call(client, h, "put", url, **later).get("items_cost_updated", 0) == 0
        assert costs() == said, later
    # Put on it again, it is new there: its goods go in, and say a cost.
    back = [_each(a, 1, 1.6), _each(b, 1, 0.9)]
    assert _call(client, h, "put", url, lines=back)["items_cost_updated"] == 1
    said = [1.6, 0.7, 110, 110, 150, 160]
    assert costs() == said
    _call(client, h, "delete", url)
    _call(client, h, "delete", f"/invoices/{first['invoice']['id']}")
    assert costs() == said
    # The next one verified says what it costs, of whatever date it is.
    _buy(client, h, vendor, day(12), _each(a, 1, 1.2))
    assert _item(client, h, a)["cost"] == 1.2


def test_a_date_that_was_wrong_leaves_the_cost_to_the_person(client, h, day, vendor):
    """The owner's own example: the invoice of the 22nd was the 26th's."""
    can = _add(client, h, "1")
    a = _buy(client, h, vendor, day(6), _each(can, 1, 1))
    _buy(client, h, vendor, day(4), _each(can, 1, 2))
    assert _item(client, h, can)["cost"] == 2
    _call(client, h, "put", f"/invoices/{a['invoice']['id']}", invoice_date=day(2))
    assert _item(client, h, can)["cost"] == 2
    _call(client, h, "put", f"/items/{can['id']}", cost=1)
    assert _item(client, h, can)["cost"] == 1


def test_the_purchases_of_an_item(client, h, day, vendor):
    item = _add(client, h, "1")
    _buy(client, h, vendor, day(9), _each(item, 5, 1.1))
    _buy(client, h, vendor, day(2), _case(item, 2, 24), _each(item, 1, is_return=True))
    body = _call(client, h, "get", f"/items/{item['id']}/purchases")
    assert body["total"] == 3
    assert [(r["invoice_date"], r["quantity"], r["buy_unit"], r["is_return"],
             r["cost_of_one"], r["vendor_name"]) for r in body["rows"]] == [
        (day(2), 1, "each", True, 1, "Frio"),
        (day(2), 2, "case", False, 1, "Frio"),
        (day(9), 5, "each", False, 1.1, "Frio"),
    ]
    # The search box: the vendor, or the invoice's number.
    url = f"/items/{item['id']}/purchases"
    assert _call(client, h, "get", f"{url}?q=frio")["total"] == 3
    number = body["rows"][-1]["invoice_number"]
    assert {r["invoice_number"] for r in
            _call(client, h, "get", f"{url}?q={number}")["rows"]} == {number}
    assert _call(client, h, "get", f"{url}?q=nobody")["rows"] == []


# ── Carton and single ──────────────────────────────────────


def test_a_carton_and_its_single_share_one_cost(client, h, day, vendor):
    single = _add(client, h, "1", price=9)
    carton = _add(client, h, "2", price=80, pack_of_item_id=single["id"], pack_units=10)
    assert (carton["pack_of_code"], carton["pack_of_name"]) == ("1", "Item 1")
    # A case of 30 cartons at $2,100: $70 a carton, $7 a pack.
    _buy(client, h, vendor, day(), _case(carton, 1, 2100, 30))
    assert (_item(client, h, single)["cost"], _item(client, h, carton)["cost"]) == (7, 70)
    now = _item(client, h, carton)
    assert (now["case_size"], now["case_cost"], now["case_discount"]) == (30, 2100, None)
    assert _item(client, h, single)["case_size"] is None


def test_what_a_carton_may_hold(client, h):
    a, b, c = (_add(client, h, code) for code in "123")
    put = lambda item, status, **f: _call(client, h, "put", f"/items/{item['id']}", status, **f)
    assert "hold itself" in put(a, 409, pack_of_item_id=a["id"], pack_units=2)
    assert "2 or more" in put(a, 409, pack_of_item_id=b["id"])
    assert "2 or more" in put(a, 409, pack_of_item_id=b["id"], pack_units=1)
    put(a, 404, pack_of_item_id=999_999, pack_units=2)
    put(a, 200, pack_of_item_id=b["id"], pack_units=10)
    # One level only, from both sides.
    assert "itself a carton" in put(c, 409, pack_of_item_id=a["id"], pack_units=2)
    assert "cannot be a carton" in put(b, 409, pack_of_item_id=c["id"], pack_units=2)
    # Off again, by hand or with its single.
    assert put(a, 200, pack_of_item_id=None)["item"]["pack_units"] is None
    put(a, 200, pack_of_item_id=b["id"], pack_units=10)
    _call(client, h, "delete", f"/items/{b['id']}")
    now = _item(client, h, a)
    assert (now["pack_of_item_id"], now["pack_units"]) == (None, None)


def test_a_deleted_carton_holds_no_carton(client, h):
    """Nothing holds a carton, and a deleted one is no exception: its item
    may become a carton itself, linked later or added as one."""
    from api.Modules.Catalog.Models import PriceBookItem

    def holds(item):
        with db_session():
            row = db.session.get(PriceBookItem, item["id"])
            return row.pack_of_item_id, row.pack_units

    can = _add(client, h, "1")
    for code, add_again in (("2", False), ("3", True)):
        six = _add(client, h, code)
        box = _add(client, h, f"{code}0", pack_of_item_id=six["id"], pack_units=4)
        _call(client, h, "delete", f"/items/{box['id']}")
        assert holds(box) == (six["id"], 4)
        linked = {"pack_of_item_id": can["id"], "pack_units": 6}
        if add_again:
            _call(client, h, "delete", f"/items/{six['id']}")
            with db_session():      # deleted before cartons were let go of
                db.session.get(PriceBookItem, box["id"]).pack_of_item_id = six["id"]
                db.session.commit()
            _add(client, h, code, **linked)
        else:
            _call(client, h, "put", f"/items/{six['id']}", **linked)
        assert holds(six) == (can["id"], 6)
        assert holds(box) == (None, None)


# ── Prices to check ────────────────────────────────────────


def test_a_cost_that_went_up_is_listed_until_decided(client, h, day, vendor):
    item = _add(client, h, "1", price=1.49, cost=1)
    assert _checks(client, h) == {"costs_up": [], "at_register": []}
    saved = _buy(client, h, vendor, day(), _each(item, 1, 1.1))
    assert saved["prices_to_check"] == 1
    assert _item(client, h, item)["price_to_check"] is True
    assert _checks(client, h)["costs_up"] == [{
        "item_id": item["id"], "pos_code": "1", "name": "Item 1",
        "price_group_id": None, "price_group_name": "", "items": 1,
        "price": 1.49, "cost": 1.1, "cost_was": 1.0,
        "margin_was": pytest.approx(49 / 1.49), "margin_goal": None,
    }]
    # Kept: the price is decided at the new cost.
    _call(client, h, "post", f"/items/{item['id']}/price", price=None)
    assert _checks(client, h)["costs_up"] == []
    assert _item(client, h, item)["price"] == 1.49
    _buy(client, h, vendor, day(), _each(item, 1, 1.2))
    _call(client, h, "post", f"/items/{item['id']}/price", price=1.79)
    assert _checks(client, h)["costs_up"] == []
    top = _call(client, h, "get", f"/items/{item['id']}/changes")["rows"][0]
    assert (top["price"], top["cost"], top["source"]) == (1.79, 1.2, "check")
    _call(client, h, "post", f"/items/{item['id']}/price", 422, price=0)


@pytest.mark.parametrize("fields, cost, listed", [
    # Under a point of margin is noise (1.00 -> 1.01 of 2.00).
    (dict(price=2, cost=1), 1.01, False),
    (dict(price=2, cost=1), 1.03, True),
    # A goal still reached needs no look; one missed does.
    (dict(price=2, cost=1, margin_goal=40), 1.15, False),
    (dict(price=2, cost=1, margin_goal=48), 1.05, True),
    # A cost that fell, or a price the cashier types.
    (dict(price=2, cost=1), 0.5, False),
    (dict(price=2, cost=1, price_required=True), 1.5, False),
    # The first cost of an item: only when it is under water.
    (dict(price=2, cost=0), 1.5, False),
    (dict(price=2, cost=0), 2.5, True),
    (dict(price=0, cost=0), 2.5, False),
])
def test_which_costs_are_worth_a_look(client, h, day, vendor, fields, cost, listed):
    item = _add(client, h, "1", **fields)
    saved = _buy(client, h, vendor, day(), _each(item, 1, cost))
    assert saved["prices_to_check"] == int(listed)
    assert len(_checks(client, h)["costs_up"]) == int(listed)


def test_a_price_group_is_one_row_and_one_decision(client, h, day, vendor):
    group = _call(client, h, "post", "/price-groups", 201, name="Soda")["price_group"]
    a, b, c = (
        _add(client, h, code, price=2, cost=1, price_group_id=group["id"])
        for code in "123"
    )
    saved = _buy(client, h, vendor, day(), _each(a, 1, 1.2), _each(b, 1, 1.3))
    assert saved["prices_to_check"] == 1  # the group, not each item
    [row] = _checks(client, h)["costs_up"]
    assert (row["item_id"], row["price_group_name"], row["items"]) == (b["id"], "Soda", 3)
    _call(client, h, "post", f"/items/{b['id']}/price", price=2.59)
    assert _checks(client, h)["costs_up"] == []
    assert [_item(client, h, i)["price"] for i in (a, b, c)] == [2.59] * 3


def test_a_price_not_yet_at_the_register_is_listed(client, h):
    from api.Modules.Catalog.Models import PriceBookItem
    a = _add(client, h, "1", price=2.49, cost=1)
    with db_session():
        item = db.session.get(PriceBookItem, a["id"])
        item.register_price_cents, item.register_price_at = 229, utc_now()
        db.session.commit()
    assert _checks(client, h)["at_register"] == [{
        "item_id": a["id"], "pos_code": "1", "name": a["name"], "items": 1,
        "price": 2.49, "register_price": 2.29,
    }]


# ── An invoice corrected later (review, 2026-12-25) ────────


def _again(client, h, saved, *lines, **fields):
    return _call(client, h, "put", f"/invoices/{saved['invoice']['id']}",
                 lines=list(lines), **fields)








def _from_before_costs_had_dates(item, cost_cents, since):
    """The state the migration leaves: one cost, no invoice on it."""
    from api.Modules.Catalog.Models import ItemCost, PriceBookItem
    with db_session():
        row = db.session.get(PriceBookItem, item["id"])
        row.cost_cents = row.price_cost_cents = cost_cents
        db.session.query(ItemCost).filter_by(item_id=row.id).delete()
        db.session.add(ItemCost(
            store_id=row.store_id, item_id=row.id, cost_cents=cost_cents,
            from_date=since,
        ))
        db.session.commit()


def test_invoices_from_before_costs_had_dates(client, h, vendor, day):
    item = _add(client, h, "1")
    old = _buy(client, h, vendor, day(100), _each(item, 10, 1.0))
    _from_before_costs_had_dates(item, 150, date.fromisoformat(day(200)))
    # Paid from its own page, which sends the lines again.
    _again(client, h, old, _each(item, 10, 1.0), notes="paid",
           invoice_date=day(100))
    assert _item(client, h, item)["cost"] == 1.5
    _buy(client, h, vendor, day(1), _each(item, 1, 1.6))
    assert _item(client, h, item)["cost"] == 1.6


def test_the_case_is_said_once_too(client, h, vendor, day):
    item = _add(client, h, "1")
    bill = _buy(client, h, vendor, day(2), _case(item, 1, 24, 24))
    _again(client, h, bill, _case(item, 2, 12, 12))
    got = _item(client, h, item)
    assert (got["cost"], got["case_size"], got["case_cost"]) == (1, 24, 24)
    _call(client, h, "put", f"/items/{item['id']}", case_size=12, case_cost=12)
    _again(client, h, bill, _case(item, 3, 12, 12))
    got = _item(client, h, item)
    assert (got["cost"], got["case_size"], got["case_cost"]) == (1, 12, 12)


def test_a_typed_cost_is_the_cartons_too(client, h):
    single = _add(client, h, "1", price=5, cost=3)
    # A carton with no cost of its own takes the singles' in it.
    carton = _add(client, h, "2", price=45, cost=0,
                  pack_of_item_id=single["id"], pack_units=10)
    assert carton["cost"] == 30
    _call(client, h, "put", f"/items/{single['id']}", cost=4)
    assert _item(client, h, carton)["cost"] == 40
    _call(client, h, "put", f"/items/{carton['id']}", cost=42)
    assert _item(client, h, single)["cost"] == 4.2
    # Nobody looked at the other one's price.
    checks = _call(client, h, "get", "/price-checks")["costs_up"]
    assert [row["item_id"] for row in checks] == [single["id"]]
    # Saved with the cost it has: nothing moves.
    _call(client, h, "put", f"/items/{single['id']}", cost=4.2, name="Box")
    assert _item(client, h, carton)["cost"] == 42
    # Another number in it: the cost stays what its page shows.
    _call(client, h, "put", f"/items/{carton['id']}", pack_units=20)
    assert _item(client, h, carton)["cost"] == 42
    assert _item(client, h, single)["cost"] == 4.2
    # The next cost anybody says is for both again.
    _call(client, h, "put", f"/items/{single['id']}", cost=3)
    assert _item(client, h, carton)["cost"] == 60


# ── Several invoices of one item (review, 2026-12-25) ──────


def _cost(client, h, item):
    return _item(client, h, item)["cost"]


def _put(client, h, saved, **fields):
    return _call(client, h, "put", f"/invoices/{saved['invoice']['id']}", **fields)


def test_the_newest_invoice_is_todays_cost(client, h, vendor, day):
    """Typed today at 1.00, then two bills of some days ago: the state
    of every new store."""
    for code, bills in (("1", ((3, 20), (5, 30))), ("2", ((5, 30), (3, 20)))):
        item = _add(client, h, code, cost=1)
        for back, cost in bills:
            _buy(client, h, vendor, day(back), _case(item, 1, cost, 10))
        now = _item(client, h, item)
        assert (now["cost"], now["case_cost"]) == (2, 20)
        assert [_cost_on(item, day(n)) for n in (5, 4, 3, 1, 0)] == [
            300, 300, 200, 200, 200]


def test_an_invoice_dated_ahead_and_one_of_today(client, h, vendor, day):
    """Dated ahead, it is as old as the day somebody had it in hand: what
    is delivered after that is newer."""
    item = _add(client, h, "1")
    ahead = _buy(client, h, vendor, day(-10), _each(item, 1, 5))
    assert _cost(client, h, item) == 5
    today = _buy(client, h, vendor, day(), _each(item, 1, 3))
    assert _cost(client, h, item) == 3
    _again(client, h, ahead, _each(item, 1, 4))
    assert _cost(client, h, item) == 3
    # Changed and waiting, what it wrote stays, and an older one changes
    # nothing. The next newest does.
    _call(client, h, "put", f"/invoices/{today['invoice']['id']}", tax=1, verify=False)
    _buy(client, h, vendor, day(1), _each(item, 1, 2))
    assert _cost(client, h, item) == 3
    _buy(client, h, vendor, day(), _each(item, 1, 6))
    assert _cost(client, h, item) == 6


def test_the_order_they_were_typed_in_never_matters(client, h, vendor, day):
    from itertools import permutations
    bills = [(9, 1.1), (6, 1.2), (6, 1.3), (2, 1.4)]
    for n, order in enumerate(permutations(range(3))):
        item = _add(client, h, f"5{n}")
        for i in order:
            _buy(client, h, vendor, day(bills[i][0]), _each(item, 1, bills[i][1]))
        last = [i for i in order if i in (1, 2)][-1]
        assert _cost(client, h, item) == bills[last][1]
        assert _cost_on(item, day(7)) == 110
        assert _cost_on(item, day(6)) == bills[last][1] * 100


def test_how_many_a_carton_holds_was_typed_wrong(client, h, vendor, day):
    single = _add(client, h, "1", cost=5)
    carton = _add(client, h, "2")
    _buy(client, h, vendor, day(1), _each(carton, 1, 60))
    # Linked after it was bought: the singles in it, from today on.
    url = f"/items/{carton['id']}"
    _call(client, h, "put", url, pack_of_item_id=single["id"], pack_units=10)
    assert (_cost(client, h, single), _cost(client, h, carton)) == (5, 50)
    _call(client, h, "put", url, pack_units=12)
    # Put right, it moves no cost: the page shows 50 beside the 12.
    assert (_cost(client, h, single), _cost(client, h, carton)) == (5, 50)
    assert _cost_on(carton, day(1)) == 6000
    # Typed at the same time: what was typed counts.
    _call(client, h, "put", url, pack_units=10, cost=70)
    assert (_cost(client, h, single), _cost(client, h, carton)) == (7, 70)


def test_a_carton_taken_off_leaves_each_its_cost(client, h, vendor, day):
    single = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=10)
    _buy(client, h, vendor, day(5), _each(carton, 1, 60))
    _call(client, h, "put", f"/items/{carton['id']}", pack_of_item_id=None)
    assert (_cost(client, h, single), _cost(client, h, carton)) == (6, 60)
    _buy(client, h, vendor, day(1), _each(carton, 1, 80))
    assert (_cost(client, h, single), _cost(client, h, carton)) == (6, 80)


def test_a_deleted_carton_whose_single_becomes_a_carton(client, h, vendor, day):
    single, big = _add(client, h, "1"), _add(client, h, "3")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=10)
    bill = _buy(client, h, vendor, day(2), _each(carton, 1, 60))
    _call(client, h, "delete", f"/items/{carton['id']}")
    _call(client, h, "put", f"/items/{single['id']}",
          pack_of_item_id=big["id"], pack_units=2)
    _again(client, h, bill, _each(carton, 2, 60))
    _put(client, h, bill, invoice_date=day(4))
    assert (_cost(client, h, single), _cost(client, h, big)) == (6, 3)


def test_a_case_of_a_line_that_is_opened_again(client, h, vendor, day):
    item = _add(client, h, "1", case_size=24, case_cost=30, case_discount=6)
    saved = _buy(client, h, vendor, day(), _each(item, 1, 0))
    line = saved["invoice"]["lines"][0]
    # As the paper prints it: the case, and what is taken off it.
    assert (line["item_case_cost"], line["item_case_discount"]) == (30, 6)


# ── Who, and whose ─────────────────────────────────────────


def test_an_employee_looks_but_decides_nothing(client, h, test_store_id):
    item = _add(client, h, "1")
    emp, token = make_employee_client(test_store_id)
    eh = {"Authorization": f"Bearer {token}"}
    for path in ("/price-checks", "/stock", f"/items/{item['id']}/stock"):
        _call(emp, eh, "get", path)
    # What the store pays its vendors is behind the Purchases box.
    _call(emp, eh, "get", f"/items/{item['id']}/purchases", 403)
    _call(emp, eh, "post", f"/items/{item['id']}/price", 403, price=3)
    _call(emp, eh, "post", f"/items/{item['id']}/count", 403, quantity=3)
    _call(emp, eh, "delete", f"/items/{item['id']}/count", 403)


def test_another_stores_item_does_not_exist_here(client, h, test_store_id):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="other-stock", plan="trial")
        db.session.add(other)
        db.session.flush()
        row = PriceBookItem(store_id=other.id, pos_code="9", name="Theirs", price_cents=100)
        db.session.add(row)
        db.session.commit()
        item_id = row.id
    _call(client, h, "get", f"/items/{item_id}/stock", 404)
    _call(client, h, "post", f"/items/{item_id}/count", 404, quantity=1)
    _call(client, h, "delete", f"/items/{item_id}/count", 404)
    _call(client, h, "post", f"/items/{item_id}/price", 404, price=1)
    assert _call(client, h, "get", f"/items/{item_id}/purchases")["total"] == 0


# ── Found by a second reader (2026-12-26) ──────────────────


def test_a_carton_taken_off_moves_nobodys_cost_later(client, h, day, vendor):
    """One invoice had both: 10 singles at 6 and a carton of 10 at 80. An
    older one typed after they went apart brought its own lines back."""
    single = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=10)
    costs = lambda: (_item(client, h, single)["cost"], _item(client, h, carton)["cost"])
    _buy(client, h, vendor, day(5), _each(single, 10, 6), _each(carton, 1, 80))
    assert costs() == (7, 70)
    _call(client, h, "put", f"/items/{carton['id']}", pack_of_item_id=None)
    assert costs() == (7, 70)
    _buy(client, h, vendor, day(30), _each(single, 1, 5))
    assert costs() == (7, 70)
    _buy(client, h, vendor, day(1), _each(single, 1, 8))
    assert costs() == (8, 70)


def test_an_invoice_dated_ahead_never_beats_a_later_typed_cost(
    client, h, day, vendor, monkeypatch,
):
    from api.Modules.Catalog.Services import item_costs, prices
    item = _add(client, h, "1")
    _buy(client, h, vendor, day(-1), _each(item, 1, 1.3))
    _call(client, h, "put", f"/items/{item['id']}", cost=1.4)
    later = utc_now() + timedelta(days=2)
    for module in (item_costs, prices):
        monkeypatch.setattr(module, "utc_now", lambda: later)
    _buy(client, h, vendor, day(9), _each(item, 1, 1))
    assert _item(client, h, item)["cost"] == 1.4


def test_an_invoice_of_today_after_one_dated_ahead(client, h, day, vendor):
    """Both begin today, and it was compared after a cost was typed."""
    item = _add(client, h, "1")
    _buy(client, h, vendor, day(-1), _each(item, 1, 1.3))
    _call(client, h, "put", f"/items/{item['id']}", cost=1.4)
    _buy(client, h, vendor, day(), _each(item, 1, 1.1))
    assert _item(client, h, item)["cost"] == 1.1


def test_a_cost_typed_in_the_evening_begins_that_day(
    client, h, test_store_id, monkeypatch,
):
    """A new store has no timezone yet, and UTC is tomorrow by then."""
    from api.Modules.Catalog.Services import prices
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).timezone = ""
        db.session.commit()
    monkeypatch.setattr(prices, "utc_now", lambda: datetime(2026, 12, 25, 2, 30))
    item = _add(client, h, "1", cost=1)
    from api.Modules.Catalog.Models import ItemCost
    with db_session():
        [row] = db.session.query(ItemCost).filter_by(item_id=item["id"])
        assert (row.from_date, row.cost_cents) == (date(2026, 12, 24), 100)


def test_a_carton_never_holds_one(client, h):
    single = _add(client, h, "1")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=10)
    assert "2 or more" in _call(
        client, h, "put", f"/items/{carton['id']}", 409, pack_units=1)


@pytest.mark.parametrize("off", ["deleted", "to verify", "line"])
def test_a_deleted_older_invoice_is_never_todays_cost(client, h, day, vendor, off):
    """The 7 of an older invoice that is gone is no cost a person typed:
    the next old invoice typed late does not bring it to today."""
    item, other = _add(client, h, "1"), _add(client, h, "2")
    _buy(client, h, vendor, day(5), _each(item, cost=5))
    late = _buy(client, h, vendor, day(8), _each(item, cost=7), _each(other))["invoice"]
    assert _item(client, h, item)["cost"] == 5
    if off == "deleted":
        _call(client, h, "delete", f"/invoices/{late['id']}")
    elif off == "to verify":
        _call(client, h, "put", f"/invoices/{late['id']}", tax=1, verify=False)
    else:
        _call(client, h, "put", f"/invoices/{late['id']}", lines=[_each(other)])
    assert _item(client, h, item)["cost"] == 5
    _buy(client, h, vendor, day(12), _each(item, cost=3))
    assert _item(client, h, item)["cost"] == 5
