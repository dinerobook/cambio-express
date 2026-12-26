"""System → Products (owner, 2026-12-25): the superadmin's list of the
product names every store's scan fills in.

* a corrected name or size reaches the items that still had the old one;
  a store's own words, prices and costs stay;
* a deleted product stays deleted when a store scans it again, and the
  stores' items stay; adding it here again brings it back;
* no answer says which store sells what;
* staff need ``sa_products``; a store login has no way in; audited.
"""
import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin
from tests.Modules.Staff.test_staff import _login, _role, _staff

URL = "/api/v2/superadmin/products"
LOOKUP = "/api/v2/catalog/products/lookup"
CODE = "049000006346"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


def _item(store_id, code, name, **fields):
    from api.Modules.Catalog.Services import create_item
    with db_session():
        item = create_item(db.session, store_id, {
            "pos_code": code, "name": name, "price": 2.49, "cost": 1.5, **fields,
        })
        db.session.commit()
        return item.id


def _read(item_id):
    from api.Modules.Catalog.Models import PriceBookItem
    with db_session():
        i = db.session.get(PriceBookItem, item_id)
        return i.name, i.size, i.price_cents, i.cost_cents, i.is_active


def _other_store():
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Second Shop", slug="second-shop")
        db.session.add(other)
        db.session.commit()
        return other.id


def _rows(client, sa, **query):
    resp = client.get(URL, headers=sa, query_string=query)
    assert resp.status_code == 200, resp.text
    return resp.json()["rows"]


def test_a_correction_reaches_only_the_items_with_the_shared_words(
    client, sa, test_store_id,
):
    from api.Modules.Audit.Models import SuperadminAuditLog
    first = _item(test_store_id, CODE, "cok 20oz")
    second = _item(_other_store(), CODE, "COCA COLA BOTTLE", size="20oz")
    [row] = _rows(client, sa)
    assert row == {
        "id": row["id"], "code": CODE, "name": "cok 20oz", "size": "",
        "is_verified": False,
    }
    resp = client.put(f"{URL}/{row['id']}", headers=sa, json={
        "name": " Coca-Cola  20 oz ", "size": "20 oz", "is_verified": True,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["items_changed"] == 1
    assert resp.json()["product"] == {
        **row, "name": "Coca-Cola 20 oz", "size": "20 oz", "is_verified": True,
    }
    assert _read(first) == ("Coca-Cola 20 oz", "20 oz", 249, 150, True)
    assert _read(second) == ("COCA COLA BOTTLE", "20oz", 249, 150, True)
    with db_session():
        assert db.session.query(SuperadminAuditLog).filter_by(
            action="update_product").count() == 1


def test_a_deleted_product_stays_deleted(client, sa, admin, test_store_id):
    item = _item(test_store_id, CODE, "Coke")
    [row] = _rows(client, sa)
    assert client.delete(f"{URL}/{row['id']}", headers=sa).status_code == 200
    assert _rows(client, sa) == []
    assert client.delete(f"{URL}/{row['id']}", headers=sa).status_code == 404
    assert _read(item) == ("Coke", "", 249, 150, True)
    # The store still finds its own item, in any spelling.
    found = client.get(
        LOOKUP, headers=admin, query_string={"code": "04900000634"},
    ).json()
    assert found["product"] is None and found["item"]["id"] == item
    # Another store brings it: it stays off.
    _item(_other_store(), CODE, "Coca-Cola")
    assert _rows(client, sa) == []
    back = client.post(URL, headers=sa, json={"code": "4900000634", "name": "Coke 20 oz"})
    assert back.status_code == 201, back.text
    assert back.json()["product"]["id"] == row["id"]
    assert [r["name"] for r in _rows(client, sa)] == ["Coke 20 oz"]


def test_adding_and_what_is_refused(client, sa):
    ok = client.post(URL, headers=sa, json={
        "code": CODE, "name": "Coke", "size": "20 oz", "is_verified": True,
    })
    assert ok.status_code == 201 and ok.json()["product"]["is_verified"] is True
    for body, word in (
        ({"code": "0" + CODE, "name": "Again"}, 'already "Coke"'),
        ({"code": "1234", "name": "Short"}, "each store's own"),
        ({"code": "00000", "name": "Zeros"}, "not a scan code"),
        ({"code": "12345", "name": "  "}, "Type the name"),
    ):
        resp = client.post(URL, headers=sa, json=body)
        assert resp.status_code == 409 and word in resp.json()["detail"], resp.text
    assert client.put(f"{URL}/999", headers=sa, json={"name": "X"}).status_code == 404


def test_the_list_is_searched_and_sorted(client, sa):
    for code, name, checked in (
        (CODE, "Coke", True), ("012000001291", "Pepsi", False), ("HOUSE1", "Our tea", False),
    ):
        client.post(URL, headers=sa, json={
            "code": code, "name": name, "is_verified": checked,
        })

    def names(**query):
        return [r["name"] for r in _rows(client, sa, **query)]

    assert names() == ["Coke", "Our tea", "Pepsi"]
    assert names(sort="name", dir="desc") == ["Pepsi", "Our tea", "Coke"]
    assert names(q="eps") == ["Pepsi"]
    assert names(q="4900000") == names(q=CODE) == names(q="4900000634") == ["Coke"]
    assert names(q="house") == ["Our tea"]
    assert names(checked="true") == ["Coke"]
    assert names(checked="false") == ["Our tea", "Pepsi"]


def test_who_may(client, sa, admin):
    assert client.get(URL, headers=admin).status_code == 403
    assert client.get(URL).status_code in (401, 403)
    role = _role(client, sa, "Products", ["sa_products.read"])
    _staff(client, sa, "nora", role)
    staff = _login(client, "nora")
    assert client.get(URL, headers=staff).status_code == 200
    assert client.post(URL, headers=staff, json={
        "code": CODE, "name": "X",
    }).status_code == 403
