"""Purchase invoices (P3-1): vendor invoices + price-book cost feedback.

The invariants under test:
  * invoice numbers unique per (store, vendor) — different vendors
    can reuse the same numbering,
  * the total is the paper's once typed, else what the lines and the
    tax add up to,
  * line totals default to quantity × unit cost; a keyed printed
    amount wins,
  * a verified invoice's lines set the cost of their items,
  * marking paid → un-paid clears paid_on; lines replace-all on
    update,
  * list filters by vendor / tab / search with the shared pagination
    envelope and how many each tab has,
  * cashiers can read but not manage invoices.
"""
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _mk_vendor(client, h, name="Frio Distributing"):
    resp = client.post("/api/v2/catalog/vendors", headers=h, json={
        "name": name,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["vendor"]


def _mk_item(client, h, pos_code, name, cost=0.0):
    resp = client.post("/api/v2/catalog/items", headers=h, json={
        "pos_code": pos_code, "name": name, "price": 2.99, "cost": cost,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["item"]


def test_invoice_create_totals_and_line_math(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "111", "Cola 20oz")

    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"],
        "invoice_number": "INV-1001",
        "invoice_date": "2026-08-20",
        "due_date": "2026-09-05",
        "tax": 12.40,
        "paper_total": 500.00,
        "verify": True,
        "lines": [
            # Derived line total: 24 × $1.10 = $26.40.
            {"item_id": item["id"], "quantity": 24, "unit_cost": 1.10},
            # Keyed printed amount wins over 10 × $2.00.
            {"description": "CO2 tank refill", "quantity": 10,
             "unit_cost": 2.00, "line_total": 19.75},
        ],
    })
    assert resp.status_code == 201, resp.text
    body = resp.json()
    inv = body["invoice"]
    assert inv["vendor_name"] == "Frio Distributing"
    # The paper's total is what is owed; the lines come to less.
    assert (inv["total"], inv["paper_total"], inv["tax"]) == (500.0, 500.0, 12.4)
    assert inv["line_count"] == 2
    lines = {
        (line["item_id"], line["description"]): line
        for line in inv["lines"]
    }
    assert lines[(item["id"], "")]["line_total"] == 26.40
    assert lines[(None, "CO2 tank refill")]["line_total"] == 19.75
    assert lines[(item["id"], "")]["item_name"] == "Cola 20oz"
    # The item costs what the bill says.
    assert body["items_cost_updated"] == 1
    assert client.get(
        f"/api/v2/catalog/items?q=111", headers=h,
    ).json()["rows"][0]["cost"] == 1.10


def test_invoice_number_unique_per_vendor(client, test_store_id):
    h = _admin(client, test_store_id)
    v1 = _mk_vendor(client, h, "Vendor A")
    v2 = _mk_vendor(client, h, "Vendor B")
    base = {"invoice_number": "1000", "invoice_date": "2026-08-20"}
    assert client.post("/api/v2/catalog/invoices", headers=h, json={
        **base, "vendor_id": v1["id"],
    }).status_code == 201
    # Same number at the same vendor conflicts…
    assert client.post("/api/v2/catalog/invoices", headers=h, json={
        **base, "vendor_id": v1["id"],
    }).status_code == 409
    # …but a different vendor can reuse it.
    assert client.post("/api/v2/catalog/invoices", headers=h, json={
        **base, "vendor_id": v2["id"],
    }).status_code == 201


def test_an_invoice_changes_the_cost_of_its_items(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "222", "Chips", cost=0.80)
    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"],
        "invoice_number": "INV-2",
        "invoice_date": "2026-08-21",
        "lines": [
            {"item_id": item["id"], "quantity": 12, "unit_cost": 0.95},
        ],
        "verify": True,
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["items_cost_updated"] == 1
    assert client.get(
        "/api/v2/catalog/items?q=222", headers=h,
    ).json()["rows"][0]["cost"] == 0.95


def test_invoice_update_status_and_lines(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    inv = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"],
        "invoice_number": "INV-3",
        "invoice_date": "2026-08-21",
        "lines": [{"description": "Old line", "quantity": 1,
                   "unit_cost": 100.0}],
    }).json()["invoice"]

    # Mark paid.
    resp = client.put(
        f"/api/v2/catalog/invoices/{inv['id']}", headers=h,
        json={"status": "paid", "paid_on": "2026-08-25"},
    )
    assert resp.status_code == 200
    assert resp.json()["invoice"]["paid_on"] == "2026-08-25"

    # Reopen clears paid_on; lines replace-all.
    resp = client.put(
        f"/api/v2/catalog/invoices/{inv['id']}", headers=h,
        json={
            "status": "open",
            "lines": [
                {"description": "New line", "quantity": 2,
                 "unit_cost": 40.0},
            ],
        },
    )
    body = resp.json()["invoice"]
    assert body["paid_on"] is None
    assert [line["description"] for line in body["lines"]] == ["New line"]
    assert body["lines"][0]["line_total"] == 80.0


def test_invoice_list_filters_and_delete(client, test_store_id):
    h = _admin(client, test_store_id)
    v1 = _mk_vendor(client, h, "Vendor A")
    v2 = _mk_vendor(client, h, "Vendor B")
    for vendor, number, status in (
        (v1, "A-1", "open"), (v1, "A-2", "paid"), (v2, "B-9", "open"),
    ):
        assert client.post("/api/v2/catalog/invoices", headers=h, json={
            "vendor_id": vendor["id"], "invoice_number": number,
            "invoice_date": "2026-08-22", "status": status,
            "paid_on": "2026-08-22" if status == "paid" else None,
            "paper_total": 5, "another_paper": True,
        }).status_code == 201

    body = client.get(
        f"/api/v2/catalog/invoices?vendor_id={v1['id']}", headers=h,
    ).json()
    assert body["total"] == 2
    assert set(body) == {"rows", "total", "page", "total_pages", "counts"}
    assert body["counts"] == {
        "all": 3, "to_verify": 3, "not_paid": 2, "cash": 0, "check": 0, "bank": 0,
    }
    assert client.get(
        "/api/v2/catalog/invoices?tab=not_paid", headers=h,
    ).json()["total"] == 2
    assert client.get(
        "/api/v2/catalog/invoices?q=B-", headers=h,
    ).json()["total"] == 1
    # The vendor's name finds its invoices too.
    assert client.get(
        "/api/v2/catalog/invoices?q=vendor a", headers=h,
    ).json()["total"] == 2

    target = body["rows"][0]["id"]
    assert client.delete(
        f"/api/v2/catalog/invoices/{target}", headers=h,
    ).status_code == 403
    give_admin_boxes(test_store_id, "purchases.delete")
    assert client.delete(
        f"/api/v2/catalog/invoices/{target}", headers=h,
    ).status_code == 200
    assert client.get(
        f"/api/v2/catalog/invoices/{target}", headers=h,
    ).status_code == 404


def test_invoices_are_the_purchases_box_not_the_price_book(client, test_store_id):
    """Owner, 2026-12-08: vendor costs are their own box. An Employee
    with today's defaults (Price book View) sees none; one given
    Purchases View reads them but cannot add one."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    emp, etok = make_employee_client(test_store_id)
    eh = _headers(etok)
    assert emp.get(
        "/api/v2/catalog/invoices", headers=eh,
    ).status_code == 403
    reader, rtok = make_employee_client(
        test_store_id, username_suffix="pi_reader",
        permissions={"purchases": {"read": True}},
    )
    rh = _headers(rtok)
    assert reader.get(
        "/api/v2/catalog/invoices", headers=rh,
    ).status_code == 200
    assert reader.post("/api/v2/catalog/invoices", headers=rh, json={
        "vendor_id": vendor["id"], "invoice_number": "NOPE",
        "invoice_date": "2026-08-22",
    }).status_code == 403


# ── Edge paths: validation, 404/409, cross-store ───────────


def _mk_invoice(client, h, vendor_id, number="INV-X", **overrides):
    body = {
        "vendor_id": vendor_id, "invoice_number": number,
        "invoice_date": "2026-08-20", "paper_total": 10.0,
    }
    body.update(overrides)
    resp = client.post("/api/v2/catalog/invoices", headers=h, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["invoice"]


def _foreign_vendor_and_item():
    from api.Modules.Catalog.Models import PriceBookItem, Vendor
    from api.Modules.Tenancy.Models import Store
    from tests._app import db, db_session
    with db_session():
        other = Store(name="Other Shop", slug="other-shop")
        db.session.add(other)
        db.session.commit()
        vendor = Vendor(store_id=other.id, name="Foreign Vendor")
        db.session.add(vendor)
        db.session.commit()
        item = PriceBookItem(
            store_id=other.id, pos_code="9", name="Foreign item",
            cost_cents=100,
        )
        db.session.add(item)
        db.session.commit()
        return vendor.id, item.id


def test_invoice_create_rejects_unknown_and_other_store_refs(
    client, test_store_id,
):
    h = _admin(client, test_store_id)
    foreign_vendor, foreign_item = _foreign_vendor_and_item()
    base = {"invoice_number": "INV-1", "invoice_date": "2026-08-20"}
    for vid in (999999, foreign_vendor):
        resp = client.post("/api/v2/catalog/invoices", headers=h,
                           json={**base, "vendor_id": vid})
        assert resp.status_code == 404
    vendor = _mk_vendor(client, h)
    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        **base, "vendor_id": vendor["id"],
        "lines": [{"item_id": foreign_item, "unit_cost": 5}],
    })
    assert resp.status_code == 404
    # Nothing was half-created.
    assert client.get("/api/v2/catalog/invoices",
                      headers=h).json()["total"] == 0


def test_invoice_create_validation_errors(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    base = {"vendor_id": vendor["id"], "invoice_number": "INV-V",
            "invoice_date": "2026-08-20"}
    # Blank number passes min_length but the service refuses -> 409.
    resp = client.post("/api/v2/catalog/invoices", headers=h,
                       json={**base, "invoice_number": "   "})
    assert resp.status_code == 409
    # Bad date shapes -> 422 naming the field.
    for field, value in (("invoice_date", "08/20/2026"),
                         ("due_date", "2026-13-45"),
                         ("paid_on", "not-a-date")):
        resp = client.post("/api/v2/catalog/invoices", headers=h,
                           json={**base, field: value})
        assert resp.status_code == 422
        assert resp.json()["detail"]["field"] == field
    # Schema-level: unknown status, more money than fits.
    assert client.post("/api/v2/catalog/invoices", headers=h,
                       json={**base, "status": "void"}).status_code == 422
    assert client.post("/api/v2/catalog/invoices", headers=h,
                       json={**base, "tax": 1e12}).status_code == 422


def test_invoice_get_detail_and_404s(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "30", "Soda")
    inv = _mk_invoice(client, h, vendor["id"], "INV-D", due_date="2026-09-01",
                      lines=[{"item_id": item["id"], "quantity": 3,
                              "unit_cost": 2.0}])
    resp = client.get(f"/api/v2/catalog/invoices/{inv['id']}", headers=h)
    assert resp.status_code == 200
    body = resp.json()["invoice"]
    assert body["vendor_name"] == vendor["name"]
    assert body["due_date"] == "2026-09-01"
    assert body["lines"][0]["item_name"] == "Soda"
    assert body["lines"][0]["line_total"] == 6.0
    assert client.get("/api/v2/catalog/invoices/999999",
                      headers=h).status_code == 404


def test_invoice_other_store_is_404_on_read_update_delete(
    client, test_store_id,
):
    from api.Modules.Catalog.Models import PurchaseInvoice
    from datetime import date
    from tests._app import db, db_session
    h = _admin(client, test_store_id)
    foreign_vendor, _ = _foreign_vendor_and_item()
    with db_session():
        from api.Modules.Catalog.Models import Vendor
        store_id = db.session.get(Vendor, foreign_vendor).store_id
        inv = PurchaseInvoice(
            store_id=store_id, vendor_id=foreign_vendor,
            invoice_number="F-1", invoice_date=date(2026, 1, 1),
        )
        db.session.add(inv)
        db.session.commit()
        iid = inv.id
    url = f"/api/v2/catalog/invoices/{iid}"
    assert client.get(url, headers=h).status_code == 404
    assert client.put(url, headers=h,
                      json={"notes": "x"}).status_code == 404
    give_admin_boxes(test_store_id, "purchases.delete")
    assert client.delete(url, headers=h).status_code == 404
    with db_session():
        assert db.session.get(PurchaseInvoice, iid) is not None


def test_invoice_update_validation_and_conflicts(client, test_store_id):
    h = _admin(client, test_store_id)
    v1 = _mk_vendor(client, h, "Vendor One")
    v2 = _mk_vendor(client, h, "Vendor Two")
    _mk_invoice(client, h, v1["id"], "A-1")
    b = _mk_invoice(client, h, v1["id"], "B-1", another_paper=True)
    url = f"/api/v2/catalog/invoices/{b['id']}"
    assert client.put(url, headers=h,
                      json={"invoice_number": "A-1"}).status_code == 409
    assert client.put(url, headers=h,
                      json={"invoice_number": "  "}).status_code == 409
    # Same number is fine once the invoice moves to a vendor that
    # does not have it.
    resp = client.put(url, headers=h, json={"vendor_id": v2["id"],
                                            "invoice_number": "A-1"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["invoice"]["vendor_name"] == "Vendor Two"
    assert client.put(url, headers=h,
                      json={"vendor_id": 999999}).status_code == 404
    assert client.put(url, headers=h,
                      json={"invoice_date": "bad-date!!"}).status_code == 422
    assert client.put(url, headers=h,
                      json={"status": "void"}).status_code == 422
    assert client.put("/api/v2/catalog/invoices/999999", headers=h,
                      json={"notes": "x"}).status_code == 404


def test_invoice_update_fields_dates_and_money(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    inv = _mk_invoice(client, h, vendor["id"], "INV-U",
                      due_date="2026-09-01")
    url = f"/api/v2/catalog/invoices/{inv['id']}"
    resp = client.put(url, headers=h, json={
        "invoice_date": "2026-08-01", "paper_total": 110.0, "tax": 8.25,
        "notes": " fuel surcharge ",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()["invoice"]
    assert body["invoice_date"] == "2026-08-01"
    assert body["total"] == 110.0
    assert body["notes"] == "fuel surcharge"
    # Omitting due_date leaves it; clear_due_date removes it.
    assert body["due_date"] == "2026-09-01"
    resp = client.put(url, headers=h, json={"due_date": "2026-09-15"})
    assert resp.json()["invoice"]["due_date"] == "2026-09-15"
    resp = client.put(url, headers=h, json={"clear_due_date": True})
    assert resp.json()["invoice"]["due_date"] is None


def test_changed_lines_change_the_cost_and_are_validated(
    client, test_store_id,
):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "40", "Juice", cost=1.0)
    inv = _mk_invoice(client, h, vendor["id"], "INV-C")
    url = f"/api/v2/catalog/invoices/{inv['id']}"
    resp = client.put(url, headers=h, json={
        "lines": [{"item_id": item["id"], "quantity": 2,
                   "unit_cost": 1.5}],
        "verify": True,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["items_cost_updated"] == 1
    items = client.get("/api/v2/catalog/items", headers=h).json()["rows"]
    assert items[0]["cost"] == 1.5
    # A line pointing at a missing item is refused, invoice intact.
    resp = client.put(url, headers=h, json={
        "lines": [{"item_id": 999999, "unit_cost": 1}],
    })
    assert resp.status_code == 404
    got = client.get(url, headers=h).json()["invoice"]
    assert got["line_count"] == 1


def test_invoice_line_total_keyed_amount_wins_and_unlinked_cost_skipped(
    client, test_store_id,
):
    """A free-text line and an all-free line change no cost; a keyed line_total beats quantity x unit cost."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "50", "Gum", cost=0.5)
    resp = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"], "invoice_number": "INV-K",
        "invoice_date": "2026-08-20",
        "lines": [
            {"description": "Freight", "quantity": 1, "unit_cost": 9.0,
             "line_total": 9.5},
            {"item_id": item["id"], "unit_cost": 0},
        ],
        "verify": True,
    })
    assert resp.status_code == 201, resp.text
    assert resp.json()["items_cost_updated"] == 0
    lines = resp.json()["invoice"]["lines"]
    assert lines[0]["line_total"] == 9.5
    items = client.get("/api/v2/catalog/items", headers=h).json()["rows"]
    assert items[0]["cost"] == 0.5


def test_invoice_create_with_unknown_status_in_service_is_refused(
    client, test_store_id,
):
    """The service re-checks status even if a caller bypasses the
    request schema."""
    import pytest
    from api.Core.Database import SessionLocal
    from api.Modules.Catalog.Services.errors import CatalogConflictError
    from api.Modules.Catalog.Services.invoices import (
        create_invoice, update_invoice,
    )
    from datetime import date
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    db_ = SessionLocal()
    try:
        with pytest.raises(CatalogConflictError):
            create_invoice(db_, test_store_id, {
                "vendor_id": vendor["id"], "invoice_number": "S-1",
                "invoice_date": date(2026, 1, 1), "status": "void",
            }, created_by=None)
        inv = _mk_invoice(client, h, vendor["id"], "S-2")
        with pytest.raises(CatalogConflictError):
            update_invoice(db_, test_store_id, inv["id"],
                           {"status": "void"})
    finally:
        db_.rollback()
        db_.close()


def test_invoice_list_of_some_days(client, test_store_id):
    """By the invoice's own date, both ends included, beside a tab and a
    search; a day that is none is refused."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    for number, day in (("A", "2026-05-01"), ("B", "2026-05-02"), ("C", "2026-05-03")):
        _mk_invoice(client, h, vendor["id"], number, invoice_date=day)

    def listed(**params):
        answer = client.get("/api/v2/catalog/invoices", headers=h, query_string=params)
        assert answer.status_code == 200, answer.text
        # The tabs say how many there are of all days.
        assert answer.json()["counts"]["all"] == 3
        return [row["invoice_number"] for row in answer.json()["rows"]]

    assert listed() == ["C", "B", "A"]
    assert listed(start="2026-05-02", end="2026-05-03") == ["C", "B"]
    assert listed(start="2026-05-02", end="2026-05-02") == ["B"]
    assert listed(start="2026-05-03") == ["C"]
    assert listed(end="2026-05-01") == ["A"]
    assert listed(end="2026-05-02", tab="to_verify", sort="date", dir="asc") == ["A", "B"]
    assert listed(start="2026-06-01") == []
    for bad in ({"start": "2026-02-30"}, {"end": "soon"}):
        assert client.get(
            "/api/v2/catalog/invoices", headers=h, query_string=bad).status_code == 422


def test_invoice_list_tabs_and_a_bad_tab(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    _mk_invoice(client, h, vendor["id"], "OPEN-1")
    _mk_invoice(client, h, vendor["id"], "PAID-1", status="paid",
                paid_on="2026-08-21", paid_how="check", check_number="1042",
                another_paper=True)
    for tab, found in (
        ("", ["PAID-1", "OPEN-1"]), ("check", ["PAID-1"]), ("cash", []),
        ("not_paid", ["OPEN-1"]), ("to_verify", ["PAID-1", "OPEN-1"]),
    ):
        rows = client.get(f"/api/v2/catalog/invoices?tab={tab}",
                          headers=h).json()["rows"]
        assert [r["invoice_number"] for r in rows] == found, tab
    # Found by the number of the check that paid it.
    rows = client.get("/api/v2/catalog/invoices?q=1042", headers=h).json()["rows"]
    assert [r["invoice_number"] for r in rows] == ["PAID-1"]
    assert client.get("/api/v2/catalog/invoices?tab=void",
                      headers=h).status_code == 422


def test_employee_cannot_update_or_delete_invoices(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    inv = _mk_invoice(client, h, vendor["id"], "INV-E")
    emp, etok = make_employee_client(test_store_id)
    eh = _headers(etok)
    url = f"/api/v2/catalog/invoices/{inv['id']}"
    assert emp.put(url, headers=eh, json={"notes": "x"}).status_code == 403
    assert emp.delete(url, headers=eh).status_code == 403
    assert client.get(url, headers=h).status_code == 200


def test_invoice_delete_is_the_purchases_box_not_the_price_book(
    client, test_store_id,
):
    """Delete is a box of its own (owner, 2026-12-25): neither the price
    book's Edit nor Purchases Edit deletes a vendor invoice, Purchases
    Delete does."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    inv = _mk_invoice(client, h, vendor["id"], "INV-DEL")
    url = f"/api/v2/catalog/invoices/{inv['id']}"

    pricer, ptok = make_employee_client(
        test_store_id, username_suffix="pb_editor",
        permissions={
            "catalog": {"read": True, "update": True},
            "purchases": {"read": True, "update": False},
        },
    )
    assert pricer.delete(url, headers=_headers(ptok)).status_code == 403
    assert client.get(url, headers=h).status_code == 200

    editor, etok = make_employee_client(
        test_store_id, username_suffix="pi_editor",
        permissions={"purchases": {"read": True, "update": True}},
    )
    assert editor.delete(url, headers=_headers(etok)).status_code == 403
    buyer, btok = make_employee_client(
        test_store_id, username_suffix="pi_deleter",
        permissions={"purchases": {"read": True, "delete": True}},
    )
    # It opens nothing while the store's Admin does not hold it.
    assert buyer.delete(url, headers=_headers(btok)).status_code == 403
    give_admin_boxes(test_store_id, "purchases.delete")
    assert buyer.delete(url, headers=_headers(btok)).status_code == 200
    assert client.get(url, headers=h).status_code == 404


def test_invoice_line_carries_its_item_scan_code(client, test_store_id):
    """An edited line shows the linked item's scan code, so the code
    box is never blank on a linked line (a blank box used to unlink
    the line on blur)."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    item = _mk_item(client, h, "049000006346", "Cola 20oz")
    inv = _mk_invoice(client, h, vendor["id"], "INV-CODE", lines=[
        {"item_id": item["id"], "quantity": 2, "unit_cost": 1.0},
        {"description": "Freight", "quantity": 1, "unit_cost": 5.0},
    ])
    lines = client.get(
        f"/api/v2/catalog/invoices/{inv['id']}", headers=h,
    ).json()["invoice"]["lines"]
    by_item = {line["item_id"]: line for line in lines}
    assert by_item[item["id"]]["item_pos_code"] == "049000006346"
    assert by_item[None]["item_pos_code"] == ""


def test_moving_invoice_to_vendor_that_has_its_number_is_409(
    client, test_store_id,
):
    """Changing only the vendor must run the duplicate check on the
    resulting (vendor, number) pair — it used to skip it and 500 on
    the unique constraint."""
    h = _admin(client, test_store_id)
    v1 = _mk_vendor(client, h, "Vendor One")
    v2 = _mk_vendor(client, h, "Vendor Two")
    _mk_invoice(client, h, v1["id"], "100")
    moved = _mk_invoice(client, h, v2["id"], "100")
    url = f"/api/v2/catalog/invoices/{moved['id']}"
    resp = client.put(url, headers=h, json={"vendor_id": v1["id"]})
    assert resp.status_code == 409, resp.text
    assert "already exists" in resp.json()["detail"]
    # Nothing moved.
    assert client.get(url, headers=h).json()["invoice"]["vendor_name"] \
        == "Vendor Two"


def test_invoice_vendor_change_without_clash_and_no_op_pair(
    client, test_store_id,
):
    h = _admin(client, test_store_id)
    v1 = _mk_vendor(client, h, "Vendor One")
    v2 = _mk_vendor(client, h, "Vendor Two")
    inv = _mk_invoice(client, h, v1["id"], "200")
    url = f"/api/v2/catalog/invoices/{inv['id']}"
    # Re-sending its own vendor + number is not a clash with itself.
    assert client.put(url, headers=h, json={
        "vendor_id": v1["id"], "invoice_number": "200",
    }).status_code == 200
    resp = client.put(url, headers=h, json={"vendor_id": v2["id"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["invoice"]["vendor_name"] == "Vendor Two"
    assert resp.json()["invoice"]["invoice_number"] == "200"


def test_invoice_list_sorts_by_column(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    last = _mk_vendor(client, h, "zeta")
    for number, day, total, whose in [
        ("B-2", "2026-08-01", 50.0, vendor), ("A-1", "2026-08-03", 900.0, last),
        ("C-3", "2026-08-02", 10.0, vendor),
    ]:
        resp = client.post("/api/v2/catalog/invoices", headers=h, json={
            "vendor_id": whose["id"], "invoice_number": number,
            "invoice_date": day, "paper_total": total,
        })
        assert resp.status_code == 201, resp.text

    def numbers(qs):
        resp = client.get(f"/api/v2/catalog/invoices?{qs}", headers=h)
        assert resp.status_code == 200, resp.text
        return [r["invoice_number"] for r in resp.json()["rows"]]

    assert numbers("") == ["A-1", "C-3", "B-2"]                  # newest date first
    assert numbers("sort=vendor&dir=desc") == ["A-1", "C-3", "B-2"]
    assert numbers("sort=total&dir=desc") == ["A-1", "B-2", "C-3"]
    assert numbers("sort=date&dir=asc&per_page=2") == ["B-2", "C-3"]
    assert client.get("/api/v2/catalog/invoices?dir=up", headers=h).status_code == 422


def test_an_invoice_keeps_whether_the_register_paid_it(client, test_store_id):
    """Ticked, the Retail P&L does not count it beside the Daily book's
    Purchases; an invoice nobody ticked is not from the register."""
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)
    body = {"vendor_id": vendor["id"], "invoice_date": "2026-08-01", "paper_total": 5.0}

    def add(number, **over):
        resp = client.post("/api/v2/catalog/invoices", headers=h, json={
            **body, "invoice_number": number, "another_paper": True, **over,
        })
        assert resp.status_code == 201, resp.text
        return resp.json()["invoice"]

    assert add("1")["paid_from_register"] is False
    ticked = add("2", status="paid", paid_from_register=True)
    # From the register is cash.
    assert (ticked["paid_from_register"], ticked["paid_how"]) == (True, "cash")
    url = f"/api/v2/catalog/invoices/{ticked['id']}"
    # A save that does not mention it leaves it.
    kept = client.put(url, headers=h, json={"notes": "x"}).json()["invoice"]
    assert kept["paid_from_register"] is True
    off = client.put(url, headers=h, json={"paid_from_register": False})
    assert off.json()["invoice"]["paid_from_register"] is False


# ── What the 2026-12-23 audit found ─────────────────────────────


def test_an_invoice_made_open_again_is_not_paid_from_the_register(client, test_store_id):
    h = _admin(client, test_store_id)
    inv = _mk_invoice(
        client, h, _mk_vendor(client, h)["id"], status="paid", paid_on="2026-08-01",
        paid_from_register=True,
    )["id"]
    url = f"/api/v2/catalog/invoices/{inv}"
    body = client.put(url, headers=h, json={"status": "open"}).json()["invoice"]
    assert (body["paid_from_register"], body["paid_on"]) == (False, None)
    # Paid again later, by check.
    body = client.put(url, headers=h, json={
        "status": "paid", "paid_on": "2026-08-09",
    }).json()["invoice"]
    assert (body["paid_from_register"], body["paid_on"]) == (False, "2026-08-09")
    # A change of something else leaves the date alone.
    body = client.put(url, headers=h, json={"notes": "x"}).json()["invoice"]
    assert body["paid_on"] == "2026-08-09"


def test_the_same_number_in_other_letters_is_the_same_bill(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)["id"]
    first = _mk_invoice(client, h, vendor, number="Inv-7a")["id"]
    r = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor, "invoice_number": "INV-7A", "invoice_date": "2026-08-01",
    })
    assert r.status_code == 409
    # Its own number written another way is no clash.
    assert client.put(
        f"/api/v2/catalog/invoices/{first}", headers=h, json={"invoice_number": "INV-7A"},
    ).status_code == 200


def test_money_past_what_the_database_holds_is_refused(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h)["id"]
    r = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor, "invoice_number": "1", "invoice_date": "2026-08-01",
        "paper_total": 1e18,
    })
    assert r.status_code == 422


def test_the_purchases_box_alone_can_pick_a_vendor(client, test_store_id):
    from tests.conftest import make_employee_client
    _c, only = make_employee_client(test_store_id, permissions={
        "purchases": {"read": True, "create": True},
    })
    h = _headers(only)
    assert client.get("/api/v2/catalog/vendors", headers=h).status_code == 200
    assert client.get("/api/v2/catalog/products/lookup?code=5", headers=h).status_code == 200
    assert client.get("/api/v2/catalog/items", headers=h).status_code == 403


def test_who_adds_a_department_or_an_item_reads_what_its_form_asks(
    client, test_store_id,
):
    """The popup that adds a department also opens on an item and on a
    vendor's invoice, for people without the Day close box."""
    api = "/api/v2/dayclose"
    assert client.post(
        f"{api}/departments", headers=_admin(client, test_store_id),
        json={"name": "Lotto", "type_group": "lottery", "commission_rate": 0.05},
    ).status_code == 201
    asks = (f"{api}/departments", f"{api}/department-types",
            f"{api}/departments/suggest?name=Beer")
    for boxes, expected in (
        ({"purchases": {"read": True}, "departments": {"create": True}},
         [200, 200, 200]),
        ({"catalog": {"read": True}}, [200, 403, 403]),
        ({"day_close": {"read": True}}, [200, 200, 200]),
        ({"time_clock": {"read": True}}, [403, 403, 403]),
    ):
        _c, token = make_employee_client(test_store_id, permissions=boxes)
        h = _headers(token)
        assert [client.get(url, headers=h).status_code for url in asks] == expected, boxes
        if expected[0] == 200:
            [lotto] = client.get(asks[0], headers=h).json()["departments"]
            # What the store earns on it is for who reads Day close.
            assert lotto["commission_rate"] == (0.05 if "day_close" in boxes else None)


def test_a_price_change_names_no_product(client, test_store_id):
    """An item's name was offered to every store's catalog again on each
    price change, also when nobody had changed the name."""
    from tests._app import db, db_session
    from api.Modules.Catalog.Models import PriceBookItem, Product
    h = _admin(client, test_store_id)
    item = _mk_item(client, h, "012000001291", "Pepsi 20oz")["id"]
    with db_session():
        for p in db.session.query(Product):
            db.session.delete(p)
        db.session.get(PriceBookItem, item).product_id = None
        db.session.commit()
    url = f"/api/v2/catalog/items/{item}"
    body = {"name": "Pepsi 20oz", "price": 2.5}
    assert client.put(url, headers=h, json=body).status_code == 200
    with db_session():
        assert db.session.query(Product).count() == 0
    assert client.put(url, headers=h, json={"name": "Pepsi"}).status_code == 200
    with db_session():
        assert db.session.query(Product).count() == 1


def test_an_open_invoice_was_paid_by_nothing_yet(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h, "Open vendor")
    invoice = client.post("/api/v2/catalog/invoices", headers=h, json={
        "vendor_id": vendor["id"], "invoice_number": "OPEN-1",
        "invoice_date": "2026-08-20", "paper_total": 10, "status": "open",
        "paid_on": "2026-08-21", "paid_from_register": True, "lines": [],
        "paid_how": "check", "check_number": "7",
    })
    assert invoice.status_code == 201, invoice.text
    row = invoice.json()["invoice"]
    assert (
        row["paid_on"], row["paid_from_register"], row["paid_how"], row["check_number"],
    ) == (None, False, "", "")


def test_a_line_is_capped_so_its_total_fits(client, test_store_id):
    h = _admin(client, test_store_id)
    vendor = _mk_vendor(client, h, "Big vendor")
    for line in (
        {"quantity": 1_000_001, "unit_cost": 1}, {"quantity": 1, "unit_cost": 10_000_001},
    ):
        resp = client.post("/api/v2/catalog/invoices", headers=h, json={
            "vendor_id": vendor["id"], "invoice_number": "BIG-1",
            "invoice_date": "2026-08-20", "paper_total": 10,
            "lines": [{"description": "x", **line}],
        })
        assert resp.status_code == 422, line
