"""DayClose module (P1-7): departments, register closes, day summary.

The invariants under test:
  * department names unique per store (case-insensitive),
  * a close is one per (register, shift): the register's files replace
    it, department lines replace-all,
  * over_short = cash_counted − cash_total, None until counted,
  * tender_variance = (cash + card + other) − (gross + tax),
  * day summary aggregates across closes + rolls up departments,
  * uncounted_drawers flags closes with no drawer count,
  * nobody types or deletes a close by hand,
  * module flag bundles: day_close ON for cstore, OFF for msb_hybrid.
"""
import pytest

from api.Modules.DayClose.Models import Department
from tests._app import db, db_session
from tests._register_close import book_close, day_closes
from tests.conftest import login_admin, make_employee_client


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _mk_department(client, h, name="Grocery"):
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


# ── Departments ────────────────────────────────────────────


def test_department_crud_roundtrip(client, test_store_id):
    h = _admin(client, test_store_id)
    dept = _mk_department(client, h, "Tobacco")
    assert dept["name"] == "Tobacco"

    resp = client.put(
        f"/api/v2/dayclose/departments/{dept['id']}", headers=h,
        json={"name": "Tobacco & Vape"},
    )
    assert resp.status_code == 200
    assert resp.json()["department"]["name"] == "Tobacco & Vape"
    # Deleted (the Admin needs Delete from the platform first,
    # owner 2026-12-10), it drops out of the default list; the row
    # stays for the days it sold on.
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).admin_boxes = {
            "departments.delete": True,
        }
        db.session.commit()
    assert client.delete(
        f"/api/v2/dayclose/departments/{dept['id']}", headers=h,
    ).status_code == 200
    assert client.get(
        "/api/v2/dayclose/departments", headers=h,
    ).json()["departments"] == []
    with db_session():
        assert db.session.query(Department).filter_by(
            store_id=test_store_id).count() == 1


def test_duplicate_department_name_conflicts(client, test_store_id):
    h = _admin(client, test_store_id)
    _mk_department(client, h, "Beer")
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": "beer",
    })
    assert resp.status_code == 409


# ── Register closes ────────────────────────────────────────


def test_close_math_and_day_rollup(client, test_store_id):
    """Two registers: gross/tax/tenders aggregate; department sales
    roll up across closes; over_short and tender_variance compute
    from the figures."""
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery")
    beer = _mk_department(client, h, "Beer")
    day = "2026-08-20"
    book_close(
        test_store_id, day, other_total=30.0,
        cash_counted=395.0,   # $5 short vs cash_total 400
        department_sales={groc["id"]: 700.0, beer["id"]: 300.0},
    )
    got = day_closes(client, h, day)
    assert got["gross_sales"] == 1000.0
    assert got["closes"][0]["over_short"] == -5.0
    # (400 + 650 + 30) − (1000 + 80) = 0
    assert got["closes"][0]["tender_variance"] == 0.0
    assert got["uncounted_drawers"] == 0

    book_close(
        test_store_id, day, register_label="Register 2",
        gross_sales=500.0, sales_tax=40.0,
        cash_total=240.0, card_total=310.0,
        department_sales={beer["id"]: 500.0},
    )
    got = day_closes(client, h, day)
    assert got["gross_sales"] == 1500.0
    assert got["sales_tax"] == 120.0
    assert got["cash_total"] == 640.0
    # Register 2's drawer not counted → flagged; day over_short only
    # sums the counted drawers.
    assert got["uncounted_drawers"] == 1
    assert got["over_short"] == -5.0
    # (240 + 310 + 0) − (500 + 40) = +10 on register 2.
    assert got["tender_variance"] == 10.0
    assert _totals(got) == {"Grocery": 700.0, "Beer": 800.0}


def _totals(day):
    return {t["department_name"]: t["amount"] for t in day["department_totals"]}


def test_a_close_replaces_the_same_register_and_shift(client, test_store_id):
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery")
    beer = _mk_department(client, h, "Beer")
    day = "2026-08-20"
    book_close(test_store_id, day, department_sales={groc["id"]: 1000.0})
    # The same register + (blank) shift again → replaces, and the
    # department lines replace-all (Grocery line disappears).
    book_close(test_store_id, day, gross_sales=900.0,
               department_sales={beer["id"]: 900.0})
    got = day_closes(client, h, day)
    assert len(got["closes"]) == 1
    assert got["gross_sales"] == 900.0
    assert _totals(got) == {"Beer": 900.0}

    # A different shift label on the same register is a NEW close.
    book_close(test_store_id, day, shift_label="Evening", gross_sales=100.0)
    assert len(day_closes(client, h, day)["closes"]) == 2

    # Regression: the SAME department again must not trip the (close,
    # department) unique constraint — old lines delete before
    # replacements insert.
    book_close(test_store_id, day, gross_sales=950.0,
               department_sales={beer["id"]: 950.0})
    got = day_closes(client, h, day)
    assert got["gross_sales"] == 950.0 + 100.0
    assert _totals(got) == {"Beer": 950.0}


def test_a_close_needs_the_stores_department_and_a_register(
    client, test_store_id,
):
    from api.Modules.DayClose.Services import (
        DayCloseNotFoundError, DayCloseStateError,
    )
    with pytest.raises(DayCloseNotFoundError):
        book_close(test_store_id, "2026-08-20", department_sales={99999: 10.0})
    with pytest.raises(DayCloseStateError):
        book_close(test_store_id, "2026-08-20", register_label="   ")


def test_a_department_line_may_be_below_zero(client, test_store_id):
    """A paid-out department (lottery cashed) is a minus line on a
    register's close; the day's rollup nets it."""
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery")
    paid = _mk_department(client, h, "Lottery (Cashed)")
    book_close(
        test_store_id, "2026-08-20", gross_sales=650.0, sales_tax=0.0,
        cash_total=650.0, card_total=0.0,
        department_sales={groc["id"]: 700.0, paid["id"]: -50.0},
    )
    got = day_closes(client, h, "2026-08-20")
    assert got["closes"][0]["department_sales"] == [
        {"department_id": groc["id"], "department_name": "Grocery",
         "amount": 700.0},
        {"department_id": paid["id"], "department_name": "Lottery (Cashed)",
         "amount": -50.0},
    ]
    assert _totals(got) == {"Grocery": 700.0, "Lottery (Cashed)": -50.0}


def test_nobody_types_or_deletes_a_register_close(client, test_store_id):
    """Those routes went 2026-12-25: the register's files make a close,
    and a delete with no Delete box must not come back."""
    h = _admin(client, test_store_id)
    book_close(test_store_id, "2026-08-20")
    close_id = day_closes(client, h, "2026-08-20")["closes"][0]["id"]
    assert client.post("/api/v2/dayclose/day/2026-08-20/closes", headers=h,
                       json={}).status_code in (404, 405)
    assert client.delete(f"/api/v2/dayclose/closes/{close_id}",
                         headers=h).status_code in (404, 405)
    assert len(day_closes(client, h, "2026-08-20")["closes"]) == 1


# ── Permissions ────────────────────────────────────────────


def test_an_employee_cannot_add_a_department(client, test_store_id):
    emp_client, emp_jwt = make_employee_client(test_store_id)
    assert client.post(
        "/api/v2/dayclose/departments", headers=_headers(emp_jwt),
        json={"name": "Nope"},
    ).status_code == 403


# ── Module flag bundle ─────────────────────────────────────


def test_day_close_flag_follows_business_type(client, test_store_id):
    # The folder turns Retail on with overrides; this test is about
    # the business type's own bundle, so drop them.
    from tests._modules import clear_store_modules
    clear_store_modules(test_store_id)
    from api.Modules.Billing.Services.feature_flags import (
        store_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.business_type = "cstore"
        db.session.commit()
        assert store_feature_enabled(
            db.session, store, "module_day_close",
        ) is True
        store.business_type = "msb_hybrid"
        db.session.commit()
        assert store_feature_enabled(
            db.session, store, "module_day_close",
        ) is False


def test_session_status_carries_day_close_flag(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    token = login_admin(client, test_store_id)
    body = client.get(
        "/api/v2/auth/session-status", headers=_headers(token),
    ).json()
    assert "module_day_close" in body["features"]


def test_department_name_check_treats_underscore_and_percent_literally(
    client, test_store_id,
):
    """``_`` / ``%`` in a name are characters, not LIKE wildcards:
    "A_B" is not a duplicate of "AXB" (it used to 409)."""
    h = _admin(client, test_store_id)
    _mk_department(client, h, "AXB")
    _mk_department(client, h, "A_B")
    _mk_department(client, h, "Cig 10")
    _mk_department(client, h, "Cig %")
    renamed = _mk_department(client, h, "Spare")
    resp = client.put(
        f"/api/v2/dayclose/departments/{renamed['id']}", headers=h,
        json={"name": "A%B"},
    )
    assert resp.status_code == 200, resp.text


def test_department_real_duplicates_still_conflict_case_insensitively(
    client, test_store_id,
):
    h = _admin(client, test_store_id)
    _mk_department(client, h, "A_B")
    other = _mk_department(client, h, "Other")
    resp = client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": "a_b"})
    assert resp.status_code == 409
    resp = client.put(
        f"/api/v2/dayclose/departments/{other['id']}", headers=h,
        json={"name": "A_b"},
    )
    assert resp.status_code == 409
