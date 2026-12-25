"""Price book: an item or a vendor is deleted, never switched off
(owner, 2026-12-25). The Delete box starts off for the store's Admin;
what was bought and sold before stays as it was; adding the same scan
code or name brings the old one back."""
import pytest

from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Catalog.test_catalog import _headers, _mk_item, _mk_vendor

ITEMS = "/api/v2/catalog/items"
VENDORS = "/api/v2/catalog/vendors"


@pytest.fixture
def h(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _audited(action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [
            r.summary for r in
            db.session.query(OperatorAuditLog).filter_by(action=action)
        ]


def _names(client, h, url, key):
    return [r["name"] for r in client.get(url, headers=h).json()[key]]


def test_delete_is_off_until_the_platform_gives_it(client, test_store_id, h):
    item, vendor = _mk_item(client, h), _mk_vendor(client, h)
    urls = (f"{ITEMS}/{item['id']}", f"{VENDORS}/{vendor['id']}")
    for url in urls:
        assert client.delete(url, headers=h).status_code == 403
    emp, jwt = make_employee_client(test_store_id, permissions={
        "catalog": {"read": True, "update": True},
    })
    for url in urls:
        assert emp.delete(url, headers=_headers(jwt)).status_code == 403
    give_admin_boxes(test_store_id, "catalog.delete")
    for url in urls:
        assert client.delete(url, headers=h).status_code == 200
        assert client.delete(url, headers=h).status_code == 404
    assert _audited("delete_price_book_item") and _audited("delete_vendor")


def test_a_deleted_item_is_gone_and_comes_back_by_its_code(
    client, test_store_id, h,
):
    give_admin_boxes(test_store_id, "catalog.delete")
    old = _mk_item(client, h, "111", "Cola")
    other = _mk_item(client, h, "222", "Chips")
    assert client.delete(f"{ITEMS}/{old['id']}", headers=h).status_code == 200
    assert _names(client, h, ITEMS, "rows") == ["Chips"]
    assert client.put(f"{ITEMS}/{old['id']}", headers=h,
                      json={"price": 1}).status_code == 404
    # Another item may not take its code: past sales are found by it.
    taken = client.put(f"{ITEMS}/{other['id']}", headers=h,
                       json={"pos_code": "111"})
    assert taken.status_code == 409 and "deleted" in taken.json()["detail"]
    back = _mk_item(client, h, "111", "Cola 2L", price=3.0)
    assert (back["id"], back["name"], back["price"]) == (old["id"], "Cola 2L", 3.0)
    assert sorted(_names(client, h, ITEMS, "rows")) == ["Chips", "Cola 2L"]


def test_a_deleted_vendor_keeps_its_invoices(client, test_store_id, h):
    give_admin_boxes(test_store_id, "catalog.delete")
    vendor = _mk_vendor(client, h, "Frio")
    _mk_vendor(client, h, "Never bought from")
    item = _mk_item(client, h, "111", "Cola", vendor_id=vendor["id"])
    made = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"], "invoice_number": "A-1",
        "invoice_date": "2026-08-20", "subtotal": 10.0,
        "lines": [{"item_id": item["id"], "description": "Cola",
                   "quantity": 2, "unit_cost": 5.0}],
    })
    assert made.status_code == 201, made.text
    for v in client.get(VENDORS, headers=h).json()["vendors"]:
        assert client.delete(f"{VENDORS}/{v['id']}", headers=h).status_code == 200
    assert client.delete(f"{ITEMS}/{item['id']}", headers=h).status_code == 200

    assert _names(client, h, VENDORS, "vendors") == []
    # The invoices page still finds them by the vendor they are from.
    assert _names(client, h, f"{VENDORS}?with_invoices=1", "vendors") == ["Frio"]
    rows = client.get("/api/v2/catalog/invoices", headers=h).json()["rows"]
    assert [(r["vendor_name"], r["total"]) for r in rows] == [("Frio", 10.0)]
    # Its own old invoice is still edited; a new one needs a live vendor.
    inv = rows[0]["id"]
    assert client.put(f"/api/v2/catalog/invoices/{inv}", headers=h, json={
        "vendor_id": vendor["id"], "notes": "paid by check",
    }).status_code == 200
    assert client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"], "invoice_number": "A-2",
        "invoice_date": "2026-08-21",
    }).status_code == 404

    back = _mk_vendor(client, h, "frio")
    assert (back["id"], back["item_count"]) == (vendor["id"], 0)


def test_another_stores_item_and_vendor_are_not_found(client, test_store_id, h):
    from api.Modules.Catalog.Models import PriceBookItem, Vendor
    from api.Modules.Tenancy.Models import Store
    give_admin_boxes(test_store_id, "catalog.delete")
    with db_session():
        other = Store(name="Del B", slug="del-b", email="d@x.com", plan="basic")
        db.session.add(other)
        db.session.flush()
        item = PriceBookItem(store_id=other.id, pos_code="1", name="Theirs")
        vendor = Vendor(store_id=other.id, name="Theirs")
        db.session.add_all([item, vendor])
        db.session.commit()
        ids = item.id, vendor.id
    assert client.delete(f"{ITEMS}/{ids[0]}", headers=h).status_code == 404
    assert client.delete(f"{VENDORS}/{ids[1]}", headers=h).status_code == 404
    with db_session():
        assert db.session.get(PriceBookItem, ids[0]).is_active
        assert db.session.get(Vendor, ids[1]).is_active
