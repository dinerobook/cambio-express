"""An item's boxes (owner, 2026-12-25), when it is added and when it is changed.

* an item follows its department (tax, EBT, age, discount, product code)
  until it is given its own, also when the department changes later;
* items of a price group share one price: a new one asks first;
* every price and cost change is in the price history, with who and
  where;
* categories and price groups are the store's own; deleting one leaves
  its items; deleting needs its own box;
* nothing of another store can be linked or read.
"""
import pytest

from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client

ITEMS = "/api/v2/catalog/items"
CATEGORIES = "/api/v2/catalog/categories"
GROUPS = "/api/v2/catalog/price-groups"


@pytest.fixture
def h(client, test_store_id):
    give_admin_boxes(test_store_id, "catalog.delete")
    return {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}


def _add(client, h, code, name="Cola", **fields):
    resp = client.post(ITEMS, headers=h, json={
        "pos_code": code, "name": name, "price": 2, **fields,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["item"]


def _put(client, h, item, status=200, **fields):
    resp = client.put(f"{ITEMS}/{item['id']}", headers=h, json=fields)
    assert resp.status_code == status, resp.text
    return resp.json()["item"] if status == 200 else resp.json()["detail"]


def _changes(client, h, item):
    resp = client.get(f"{ITEMS}/{item['id']}/changes", headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()["rows"]


def _department(client, h, name="Drinks", **fields):
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": name, **fields,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _group(client, h, name="Soda 20 oz"):
    resp = client.post(GROUPS, headers=h, json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()["price_group"]


def _groups(client, h):
    return {
        g["name"]: (g["item_count"], g["price"])
        for g in client.get(GROUPS, headers=h).json()["price_groups"]
    }


# ── The fields ─────────────────────────────────────────────


def test_every_field_is_kept(client, h):
    bottle = _add(client, h, "7", "Bottle deposit", price=0.05)
    category = client.post(CATEGORIES, headers=h, json={"name": "Soda"}).json()["category"]
    vendor = client.post(
        "/api/v2/catalog/vendors", headers=h, json={"name": "Coca-Cola"},
    ).json()["vendor"]
    fields = dict(
        receipt_name="COKE", category_id=category["id"], vendor_id=vendor["id"],
        department_id=_department(client, h)["id"],
        price_group_id=_group(client, h)["id"], item_number="C-1", size="20 oz",
        unit_of_measure="ounce", price=2.49, price_required=False,
        return_price=2, cost=1.4, case_size=24, case_cost=36, case_discount=2.4,
        case_rebate=1.2, margin_goal=40, is_taxable=False, is_ebt=True,
        is_discountable=True, min_age=18, nacs_code="420",
        quantity_allowed=True, quantity_required=True,
        linked_item_id=bottle["id"], is_for_sale=False,
    )
    item = _add(client, h, "049000006346", "Coke 20oz", **fields)
    read = client.get(f"{ITEMS}/{item['id']}", headers=h).json()["item"]
    assert read == item
    assert {k: read[k] for k in fields} == fields
    assert (read["category_name"], read["price_group_name"]) == ("Soda", "Soda 20 oz")
    assert (read["linked_item_code"], read["linked_item_name"]) == ("7", "Bottle deposit")
    # Only what is sent changes, and null takes a value off.
    changed = _put(client, h, item, case_rebate=None, min_age=None)
    assert changed == {**read, "case_rebate": None, "min_age": None}


def test_the_receipt_says_the_name_unless_told(client, h):
    item = _add(client, h, "049000006346", "Coke", receipt_name="Coke")
    assert item["receipt_name"] == ""
    assert _put(client, h, item, receipt_name="COKE 20")["receipt_name"] == "COKE 20"


def test_quantity_is_asked_only_where_more_than_one_is_sold(client, h):
    item = _add(client, h, "8", quantity_allowed=False, quantity_required=True)
    assert item["quantity_required"] is False


def test_bad_values_are_refused(client, h):
    for bad in (
        {"margin_goal": 100}, {"min_age": -1}, {"case_size": 0},
        {"price": None}, {"name": None}, {"return_price": -1},
        {"unit_of_measure": "dozen"}, {"kitchen_print": True},
    ):
        body = {"pos_code": "9", "name": "X", **bad}
        assert client.post(ITEMS, headers=h, json=body).status_code == 422, bad
    item = _add(client, h, "9")
    assert "name is required" in _put(client, h, item, 409, name="  ")
    assert "itself" in _put(client, h, item, 409, linked_item_id=item["id"])


def test_no_length_stops_a_code(client, h):
    for code in ("0", "5"):
        assert _add(client, h, code)["pos_code"] == code
    long = _add(client, h, "9" * 60, "Our own long code")
    assert long["pos_code"] == "9" * 60 and long["product_id"] is not None


def test_a_deleted_item_comes_back_as_typed_now(client, h):
    item = _add(client, h, "049000006346", min_age=21, case_size=24,
                receipt_name="OLD", is_for_sale=False, size="20 oz")
    assert client.delete(f"{ITEMS}/{item['id']}", headers=h).status_code == 200
    assert client.get(f"{ITEMS}/{item['id']}", headers=h).status_code == 404
    back = _add(client, h, "049000006346", "Coke", price=3)
    assert back["id"] == item["id"]
    assert (back["min_age"], back["case_size"], back["receipt_name"]) == (None, None, "")
    assert back["is_for_sale"] is True and back["size"] == ""


# ── Following the department ───────────────────────────────


def test_an_item_follows_its_department_until_it_has_its_own(client, h):
    drinks = _department(client, h, is_taxable=True)
    item = _add(client, h, "8", department_id=drinks["id"])
    assert (item["is_taxable"], item["taxed"]) == (None, True)
    # The department changes: its items change with it.
    resp = client.put(
        f"/api/v2/dayclose/departments/{drinks['id']}", headers=h,
        json={"is_taxable": False},
    )
    assert resp.status_code == 200, resp.text
    read = client.get(f"{ITEMS}/{item['id']}", headers=h).json()["item"]
    assert (read["is_taxable"], read["taxed"]) == (None, False)
    own = _put(client, h, item, is_taxable=True)
    assert (own["is_taxable"], own["taxed"]) == (True, True)
    assert _put(client, h, item, is_taxable=None)["taxed"] is False


# ── Price history ──────────────────────────────────────────


def test_every_price_and_cost_change_is_in_the_history(client, h):
    item = _add(client, h, "8", price=2, cost=1)
    _put(client, h, item, name="Cola 2")              # no money: no row
    _put(client, h, item, price=2.5)
    _put(client, h, item, price=2.5, cost=1.25)
    rows = _changes(client, h, item)
    assert [(r["price"], r["cost"], r["source"]) for r in rows] == [
        (2.5, 1.25, "item"), (2.5, 1, "item"), (2, 1, "item"),
    ]
    assert all(r["user_name"] for r in rows)


def test_a_purchase_invoice_writes_the_history(client, h):
    item = _add(client, h, "8", price=2, cost=1)
    vendor = client.post(
        "/api/v2/catalog/vendors", headers=h, json={"name": "V"},
    ).json()["vendor"]
    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"], "invoice_number": "1",
        "invoice_date": "2026-12-20",
        "lines": [{"item_id": item["id"], "quantity": 2, "unit_cost": 1.1}],
        "verify": True,
    })
    assert resp.status_code == 201 and resp.json()["items_cost_updated"] == 1
    top = _changes(client, h, item)[0]
    assert (top["price"], top["cost"], top["source"]) == (2, 1.1, "invoice")
    assert top["user_name"]


# ── Price groups ───────────────────────────────────────────


def test_a_new_price_changes_the_whole_group_after_a_yes(client, h):
    group = _group(client, h)
    assert _groups(client, h) == {"Soda 20 oz": (0, None)}
    a = _add(client, h, "1", price_group_id=group["id"])
    b = _add(client, h, "2", price_group_id=group["id"], cost=1)
    alone = _add(client, h, "3")
    detail = _put(client, h, a, 409, price=2.5)
    assert detail == {
        "code": "price_group", "group": "Soda 20 oz", "count": 1,
        "message": 'This price also changes 1 more in the price group "Soda 20 oz".',
    }
    # Refused: nothing moved.
    assert _groups(client, h) == {"Soda 20 oz": (2, 2)}
    assert len(_changes(client, h, a)) == 1
    _put(client, h, a, price=2.5, price_whole_group=True)
    assert _groups(client, h) == {"Soda 20 oz": (2, 2.5)}
    top = _changes(client, h, b)[0]
    assert (top["price"], top["cost"], top["source"]) == (2.5, 1, "group")
    assert client.get(f"{ITEMS}/{alone['id']}", headers=h).json()["item"]["price"] == 2
    # Saving something else asks nothing.
    _put(client, h, a, name="Cola zero", price=2.5)


def test_joining_a_group_at_another_price_asks_too(client, h):
    group = _group(client, h)
    _add(client, h, "1", price_group_id=group["id"], price=2)
    assert client.post(ITEMS, headers=h, json={
        "pos_code": "2", "name": "Pepsi", "price": 3, "price_group_id": group["id"],
    }).status_code == 409
    # The refused item was not made.
    assert client.get(ITEMS, headers=h).json()["total"] == 1
    late = _add(client, h, "3", price=3)
    _put(client, h, late, 409, price_group_id=group["id"])
    _put(client, h, late, price_group_id=group["id"], price=2)


def test_a_group_is_priced_renamed_and_deleted(client, h):
    group = _group(client, h)
    a = _add(client, h, "1", price_group_id=group["id"])
    _group(client, h, "Chips")
    url = f"{GROUPS}/{group['id']}"
    resp = client.put(url, headers=h, json={"name": "Soda", "price": 2.79})
    assert resp.json()["price_group"] == {
        "id": group["id"], "name": "Soda", "item_count": 1, "price": 2.79,
    }
    assert client.put(url, headers=h, json={"name": "chips"}).status_code == 409
    assert client.put(url, headers=h, json={"name": "Soda", "price": 0}).status_code == 422
    only = client.get(f"{ITEMS}?price_group_id={group['id']}", headers=h).json()
    assert [r["id"] for r in only["rows"]] == [a["id"]]
    assert client.delete(url, headers=h).status_code == 200
    read = client.get(f"{ITEMS}/{a['id']}", headers=h).json()["item"]
    assert (read["price_group_id"], read["price"]) == (None, 2.79)


# ── Categories ─────────────────────────────────────────────


def test_categories(client, h):
    row = client.post(CATEGORIES, headers=h, json={"name": "  Soda "}).json()["category"]
    assert row == {"id": row["id"], "name": "Soda", "item_count": 0}
    assert client.post(CATEGORIES, headers=h, json={"name": "SODA"}).status_code == 409
    assert client.post(CATEGORIES, headers=h, json={"name": " "}).status_code == 409
    item = _add(client, h, "1", category_id=row["id"])
    _add(client, h, "2")
    only = client.get(f"{ITEMS}?category_id={row['id']}", headers=h).json()
    assert [r["id"] for r in only["rows"]] == [item["id"]]
    resp = client.put(f"{CATEGORIES}/{row['id']}", headers=h, json={"name": "Drinks"})
    assert resp.json()["category"]["item_count"] == 1
    assert client.delete(f"{CATEGORIES}/{row['id']}", headers=h).status_code == 200
    assert client.get(CATEGORIES, headers=h).json() == {"categories": []}
    assert client.get(f"{ITEMS}/{item['id']}", headers=h).json()["item"]["category_id"] is None


# ── Items in and out of a list, from its own page ──────────


def _move(client, h, url, row, status=200, **body):
    resp = client.post(f"{url}/{row['id']}/items", headers=h, json=body)
    assert resp.status_code == status, resp.text
    if status != 200:
        return resp.json()["detail"]
    return next(iter(resp.json().values()))


def _in(client, h, key, row):
    rows = client.get(f"{ITEMS}?{key}={row['id']}", headers=h).json()["rows"]
    return {r["pos_code"]: r["price"] for r in rows}


def test_items_go_in_and_out_of_a_category(client, h):
    soda, candy = (
        client.post(CATEGORIES, headers=h, json={"name": n}).json()["category"]
        for n in ("Soda", "Candy")
    )
    a, b, c = (_add(client, h, code) for code in "123")
    assert _move(client, h, CATEGORIES, soda, add=[a["id"], b["id"], a["id"]])[
        "item_count"] == 2
    # One in another category moves; the rest stay where they are.
    moved = _move(client, h, CATEGORIES, candy, add=[b["id"], c["id"]])
    assert moved == {"id": candy["id"], "name": "Candy", "item_count": 2}
    assert set(_in(client, h, "category_id", soda)) == {"1"}
    # Taking out one that is not in it does nothing.
    left = _move(client, h, CATEGORIES, candy, remove=[a["id"], c["id"]])
    assert left["item_count"] == 1
    assert set(_in(client, h, "category_id", soda)) == {"1"}
    # A category touches no price.
    assert len(_changes(client, h, b)) == 1


def test_items_joining_a_price_group_take_its_price(client, h):
    group = _group(client, h)
    a = _add(client, h, "1", price=2, cost=1)
    b = _add(client, h, "2", price=3)
    # The first items cost different amounts: the person says which.
    assert _move(client, h, GROUPS, group, 409, add=[a["id"], b["id"]]) == (
        "Type the price of this group."
    )
    assert _groups(client, h) == {"Soda 20 oz": (0, None)}
    assert _move(client, h, GROUPS, group, add=[a["id"], b["id"]], price=2.49) == {
        "id": group["id"], "name": "Soda 20 oz", "item_count": 2, "price": 2.49,
    }
    top = _changes(client, h, a)[0]
    assert (top["price"], top["cost"], top["source"]) == (2.49, 1, "group")
    assert top["user_name"]
    # From then on one more just takes it.
    c = _add(client, h, "3", price=1)
    _move(client, h, GROUPS, group, add=[c["id"]], remove=[a["id"]])
    assert _in(client, h, "price_group_id", group) == {"2": 2.49, "3": 2.49}
    # The one taken out keeps the price it had, and nothing is noted.
    assert len(_changes(client, h, a)) == 2
    assert client.get(f"{ITEMS}/{a['id']}", headers=h).json()["item"]["price"] == 2.49


def test_the_first_items_of_a_group_may_already_agree(client, h):
    group = _group(client, h)
    a, b = _add(client, h, "1", price=2), _add(client, h, "2", price=2)
    assert _move(client, h, GROUPS, group, add=[a["id"], b["id"]])["price"] == 2
    assert len(_changes(client, h, a)) == 1
    # Items with no price at all agree on nothing.
    free = _group(client, h, "Free")
    zero = _add(client, h, "3", price=0)
    _move(client, h, GROUPS, free, 409, add=[zero["id"]])


def test_bad_item_lists_are_refused(client, h):
    group = _group(client, h)
    a = _add(client, h, "1")
    gone = _add(client, h, "2")
    client.delete(f"{ITEMS}/{gone['id']}", headers=h)
    # All or nothing.
    _move(client, h, GROUPS, group, 404, add=[a["id"], gone["id"]])
    _move(client, h, GROUPS, group, 404, add=[a["id"], 999_999])
    assert _groups(client, h) == {"Soda 20 oz": (0, None)}
    _move(client, h, GROUPS, {"id": 999_999}, 404, add=[a["id"]])
    for bad in ({"add": [0]}, {"add": list(range(1, 1002))}, {"price": 0}, {"x": 1}):
        _move(client, h, GROUPS, group, 422, **bad)


# ── Who, and whose ─────────────────────────────────────────


def test_another_stores_rows_do_not_exist_here(client, h, test_store_id):
    from api.Modules.Catalog.Models import ItemCategory, PriceBookItem, PriceGroup
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Second Shop", slug="second-shop")
        db.session.add(other)
        db.session.flush()
        rows = [
            ItemCategory(store_id=other.id, name="C"),
            PriceGroup(store_id=other.id, name="G"),
            PriceBookItem(store_id=other.id, pos_code="1", name="I"),
        ]
        db.session.add_all(rows)
        db.session.commit()
        category, group, item = (r.id for r in rows)
    mine = _add(client, h, "1")
    for link in ({"category_id": category}, {"price_group_id": group},
                 {"linked_item_id": item}):
        _put(client, h, mine, 404, **link)
    assert client.get(f"{ITEMS}/{item}", headers=h).status_code == 404
    assert client.get(f"{ITEMS}/{item}/changes", headers=h).json()["rows"] == []
    assert client.put(f"{GROUPS}/{group}", headers=h, json={"name": "X"}).status_code == 404
    assert client.delete(f"{CATEGORIES}/{category}", headers=h).status_code == 404
    _move(client, h, CATEGORIES, {"id": category}, 404, add=[mine["id"]])
    _move(client, h, GROUPS, {"id": group}, 404, add=[mine["id"]])
    _move(client, h, GROUPS, _group(client, h, "Mine"), 404, add=[item])
    assert client.get(CATEGORIES, headers=h).json() == {"categories": []}


def test_reading_changing_and_deleting_are_three_boxes(client, h, test_store_id):
    item = _add(client, h, "1")
    group = _group(client, h)
    reader, token = make_employee_client(
        test_store_id, permissions={"catalog": {"read": True}},
    )
    eh = {"Authorization": f"Bearer {token}"}
    for url in (f"{ITEMS}/{item['id']}", f"{ITEMS}/{item['id']}/changes", CATEGORIES, GROUPS):
        assert reader.get(url, headers=eh).status_code == 200
    assert reader.post(CATEGORIES, headers=eh, json={"name": "X"}).status_code == 403
    assert reader.put(
        f"{GROUPS}/{group['id']}", headers=eh, json={"name": "X"},
    ).status_code == 403
    assert reader.delete(f"{GROUPS}/{group['id']}", headers=eh).status_code == 403
    _move(reader, eh, GROUPS, group, 403, add=[item["id"]])


def test_deleting_an_item_unlinks_it(client, h):
    bottle = _add(client, h, "7", "Deposit")
    cola = _add(client, h, "8", linked_item_id=bottle["id"])
    client.delete(f"{ITEMS}/{bottle['id']}", headers=h)
    read = client.get(f"{ITEMS}/{cola['id']}", headers=h).json()["item"]
    assert (read["linked_item_id"], read["linked_item_name"]) == (None, "")
