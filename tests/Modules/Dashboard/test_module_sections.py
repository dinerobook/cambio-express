"""Module-driven dashboard (P1-10): sections follow enabled modules.

The invariants under test:
  * the summary carries ``modules`` so the SPA renders exactly the
    sections the store's business type enables,
  * a cstore-type store gets day_close + lottery sections and NO
    money-services data (transfer queries are skipped entirely),
  * an msb_hybrid store keeps the transfer-shaped payload and gets
    no day_close/lottery sections,
  * the day-close snapshot prefers today and falls back to the
    most recent booked business day,
  * employee summaries carry the same module sections.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _set_type(test_store_id, business_type):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = business_type
        db.session.commit()


def _summary(client, token):
    resp = client.get(
        "/api/v2/dashboard/summary", headers=_headers(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_cstore_gets_retail_sections_not_money_services(
    client, test_store_id,
):
    _set_type(test_store_id, "cstore")
    token = login_admin(client, test_store_id)
    data = _summary(client, token)
    assert "module_day_close" in data["modules"]
    assert "module_lottery" in data["modules"]
    assert "module_money_services" not in data["modules"]
    # Money-services payload empty without their module.
    assert data["company_stats"] == []
    assert data["recent_transfers"] == []
    assert data["recent_batches"] == []
    # No day-close data booked yet → section stays None.
    assert data["top_departments"] is None
    assert data["lottery"] is None


def test_msb_hybrid_keeps_transfer_shape(client, test_store_id):
    _set_type(test_store_id, "msb_hybrid")
    token = login_admin(client, test_store_id)
    data = _summary(client, token)
    assert "module_money_services" in data["modules"]
    assert data["top_departments"] is None
    assert data["lottery"] is None
    assert "total_transfers" in data["kpis"]


def _department(client, h, name):
    r = client.post(
        "/api/v2/dayclose/departments", headers=h, json={"name": name},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["department"]["id"]


def test_top_departments_are_the_ones_that_sold_most(client, test_store_id):
    """By money, not by name, on the last booked day; a payout sold
    nothing."""
    _set_type(test_store_id, "cstore")
    h = _headers(login_admin(client, test_store_id))
    sold = {
        "Auto": 1.0, "Bags": 2.0, "Candy": 3.0, "Dairy": 4.0, "Eggs": 5.0,
        "Tobacco": 5000.0, "Wine": 900.0, "Paid out": -50.0,
    }
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json={
            "register_label": "Register 1",
            "gross_sales": 5865.0, "sales_tax": 0.0,
            "cash_total": 5865.0, "card_total": 0.0, "other_total": 0.0,
            "department_sales": [
                {"department_id": _department(client, h, name), "amount": amount}
                for name, amount in sold.items()
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    top = client.get("/api/v2/dashboard/summary", headers=h).json()["top_departments"]
    assert top["date"] == "2026-08-20"
    assert [r["name"] for r in top["rows"]] == [
        "Tobacco", "Wine", "Eggs", "Dairy", "Candy",
    ]


def test_employee_summary_carries_module_sections(client, test_store_id):
    _set_type(test_store_id, "cstore")
    emp_client, emp_jwt = make_employee_client(test_store_id)
    data = _summary(client, emp_jwt)
    assert "module_day_close" in data["modules"]
    # No transfers section content without money services.
    assert data["today_transfers"] == []
    assert data["totals"]["count"] == 0
