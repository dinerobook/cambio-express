"""DayClose module (P1-7): departments, register closes, day summary.

The invariants under test:
  * department names unique per store (case-insensitive),
  * POST /day/{date}/closes upserts on the (register, shift) key —
    corrections replace, department lines replace-all,
  * over_short = cash_counted − cash_total, None until counted,
  * tender_variance = (cash + card + other) − (gross + tax),
  * day summary aggregates across closes + rolls up departments,
  * uncounted_drawers flags closes with no drawer count,
  * cashiers (employees) can submit closes but not manage the
    department catalog or delete closes,
  * a day locked on the store daily book refuses every close write
    (409) until it is unlocked,
  * module flag bundles: day_close ON for cstore, OFF for msb_hybrid.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _mk_department(client, h, name="Grocery", sort_order=0):
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": name, "sort_order": sort_order,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _close_payload(**overrides):
    body = {
        "register_label": "Register 1",
        "gross_sales": 1000.0,
        "sales_tax": 80.0,
        "cash_total": 400.0,
        "card_total": 650.0,
        "other_total": 30.0,
    }
    body.update(overrides)
    return body


# ── Departments ────────────────────────────────────────────


def test_department_crud_roundtrip(client, test_store_id):
    h = _admin(client, test_store_id)
    dept = _mk_department(client, h, "Tobacco", sort_order=2)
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
    assert len(client.get(
        "/api/v2/dayclose/departments?include_inactive=1", headers=h,
    ).json()["departments"]) == 1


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
    from the entered figures."""
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery", sort_order=0)
    beer = _mk_department(client, h, "Beer", sort_order=1)

    day = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(
            register_label="Register 1",
            cash_counted=395.0,   # $5 short vs cash_total 400
            department_sales=[
                {"department_id": groc["id"], "amount": 700.0},
                {"department_id": beer["id"], "amount": 300.0},
            ],
        ),
    ).json()
    assert day["gross_sales"] == 1000.0
    assert day["closes"][0]["over_short"] == -5.0
    # (400 + 650 + 30) − (1000 + 80) = 0
    assert day["closes"][0]["tender_variance"] == 0.0
    assert day["uncounted_drawers"] == 0

    day = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(
            register_label="Register 2",
            gross_sales=500.0, sales_tax=40.0,
            cash_total=240.0, card_total=310.0, other_total=0.0,
            department_sales=[
                {"department_id": beer["id"], "amount": 500.0},
            ],
        ),
    ).json()
    assert day["gross_sales"] == 1500.0
    assert day["sales_tax"] == 120.0
    assert day["cash_total"] == 640.0
    # Register 2's drawer not counted → flagged; day over_short only
    # sums the counted drawers.
    assert day["uncounted_drawers"] == 1
    assert day["over_short"] == -5.0
    # (240 + 310 + 0) − (500 + 40) = +10 on register 2.
    assert day["tender_variance"] == 10.0
    # Department rollup: Grocery 700, Beer 300 + 500.
    totals = {
        t["department_name"]: t["amount"]
        for t in day["department_totals"]
    }
    assert totals == {"Grocery": 700.0, "Beer": 800.0}


def test_upsert_replaces_same_register_shift(client, test_store_id):
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery")
    beer = _mk_department(client, h, "Beer")

    client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(department_sales=[
            {"department_id": groc["id"], "amount": 1000.0},
        ]),
    )
    # Re-key the same register + (blank) shift → replaces, and the
    # department lines replace-all (Grocery line disappears).
    day = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(
            gross_sales=900.0,
            department_sales=[
                {"department_id": beer["id"], "amount": 900.0},
            ],
        ),
    ).json()
    assert len(day["closes"]) == 1
    assert day["gross_sales"] == 900.0
    assert [t["department_name"] for t in day["department_totals"]] == ["Beer"]

    # A different shift label on the same register is a NEW close.
    day = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(shift_label="Evening", gross_sales=100.0),
    ).json()
    assert len(day["closes"]) == 2

    # Regression: re-submitting with the SAME department must not
    # trip the (close, department) unique constraint — old lines
    # delete before replacements insert.
    day = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(
            gross_sales=950.0,
            department_sales=[
                {"department_id": beer["id"], "amount": 950.0},
            ],
        ),
    ).json()
    assert day["gross_sales"] == 950.0 + 100.0
    totals = {
        t["department_name"]: t["amount"]
        for t in day["department_totals"]
    }
    assert totals == {"Beer": 950.0}


def test_close_validation_guards(client, test_store_id):
    h = _admin(client, test_store_id)
    # Unknown department → 404.
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(department_sales=[
            {"department_id": 99999, "amount": 10.0},
        ]),
    )
    assert resp.status_code == 404
    # Duplicate department lines → 422.
    dept = _mk_department(client, h, "Deli")
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json=_close_payload(department_sales=[
            {"department_id": dept["id"], "amount": 10.0},
            {"department_id": dept["id"], "amount": 20.0},
        ]),
    )
    assert resp.status_code == 422


def test_a_department_line_may_be_below_zero(client, test_store_id):
    """A paid-out department (lottery cashed) is a minus line on a
    register's close. The register import writes such lines, and the
    close form sends every line back when the drawer is counted, so
    this route takes them and the day's rollup nets them."""
    h = _admin(client, test_store_id)
    groc = _mk_department(client, h, "Grocery", sort_order=0)
    paid = _mk_department(client, h, "Lottery (Cashed)", sort_order=1)
    body = _close_payload(
        gross_sales=650.0, sales_tax=0.0,
        cash_total=650.0, card_total=0.0, other_total=0.0,
        department_sales=[
            {"department_id": groc["id"], "amount": 700.0},
            {"department_id": paid["id"], "amount": -50.0},
        ],
    )
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h, json=body,
    )
    assert resp.status_code == 200, resp.text
    day = resp.json()
    assert day["closes"][0]["department_sales"] == [
        {"department_id": groc["id"], "department_name": "Grocery",
         "amount": 700.0},
        {"department_id": paid["id"], "department_name": "Lottery (Cashed)",
         "amount": -50.0},
    ]
    assert {
        t["department_name"]: t["amount"] for t in day["department_totals"]
    } == {"Grocery": 700.0, "Lottery (Cashed)": -50.0}

    # Saving it again with the drawer counted keeps the minus line.
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=h,
        json={**body, "cash_counted": 650.0},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["department_totals"] == day["department_totals"]

    # Still a number: not-a-number is refused like on every money field.
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes",
        headers={**h, "Content-Type": "application/json"},
        content=(
            '{"register_label": "Register 1", "gross_sales": 1.0, '
            '"department_sales": [{"department_id": %d, "amount": NaN}]}'
            % paid["id"]
        ),
    )
    assert resp.status_code == 422


def test_delete_close(client, test_store_id):
    h = _admin(client, test_store_id)
    day = client.post(
        "/api/v2/dayclose/day/2026-08-21/closes", headers=h,
        json=_close_payload(),
    ).json()
    close_id = day["closes"][0]["id"]
    day = client.delete(
        f"/api/v2/dayclose/closes/{close_id}", headers=h,
    ).json()
    assert day["closes"] == []
    assert client.delete(
        f"/api/v2/dayclose/closes/{close_id}", headers=h,
    ).status_code == 404


# ── Locked store daily book ────────────────────────────────


def _set_lock(client, h, day, locked):
    resp = client.post(
        f"/api/v2/storebook/{day}/lock", headers=h, json={"locked": locked},
    )
    assert resp.status_code == 200, resp.text


def test_locked_day_refuses_new_and_replaced_closes(client, test_store_id):
    """A locked store daily book is view only: no register close can be
    added or corrected until the day is unlocked."""
    h = _admin(client, test_store_id)
    url = "/api/v2/dayclose/day/2026-08-22/closes"
    assert client.post(url, headers=h, json=_close_payload()).status_code == 200
    _set_lock(client, h, "2026-08-22", True)
    for body in (
        _close_payload(register_label="Register 2"),     # new
        _close_payload(gross_sales=5.0),                  # replace
    ):
        resp = client.post(url, headers=h, json=body)
        assert resp.status_code == 409, body
        assert "locked" in resp.json()["detail"]
    day = client.get("/api/v2/dayclose/day/2026-08-22", headers=h).json()
    assert [c["gross_sales"] for c in day["closes"]] == [1000.0]
    _set_lock(client, h, "2026-08-22", False)
    assert client.post(
        url, headers=h, json=_close_payload(register_label="Register 2"),
    ).status_code == 200


def test_locked_day_refuses_deleting_a_close(client, test_store_id):
    h = _admin(client, test_store_id)
    close_id = client.post(
        "/api/v2/dayclose/day/2026-08-23/closes", headers=h,
        json=_close_payload(),
    ).json()["closes"][0]["id"]
    _set_lock(client, h, "2026-08-23", True)
    url = f"/api/v2/dayclose/closes/{close_id}"
    assert client.delete(url, headers=h).status_code == 409
    _set_lock(client, h, "2026-08-23", False)
    assert client.delete(url, headers=h).json()["closes"] == []


def test_employee_close_on_a_locked_day_is_refused(client, test_store_id):
    h = _admin(client, test_store_id)
    _set_lock(client, h, "2026-08-24", True)
    _emp_client, emp_jwt = make_employee_client(test_store_id)
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-24/closes", headers=_headers(emp_jwt),
        json=_close_payload(register_label="Register 9"),
    )
    assert resp.status_code == 409


# ── Permissions ────────────────────────────────────────────


def test_employee_can_close_but_not_manage(client, test_store_id):
    admin_h = _admin(client, test_store_id)
    _mk_department(client, admin_h, "Grocery")

    emp_client, emp_jwt = make_employee_client(test_store_id)
    emp_h = _headers(emp_jwt)
    # Submitting a close: allowed (day_close.create).
    resp = client.post(
        "/api/v2/dayclose/day/2026-08-20/closes", headers=emp_h,
        json=_close_payload(register_label="Register 9"),
    )
    assert resp.status_code == 200, resp.text
    close_id = resp.json()["closes"][0]["id"]
    # Department catalog + deletion: denied (day_close.update).
    assert client.post(
        "/api/v2/dayclose/departments", headers=emp_h,
        json={"name": "Nope"},
    ).status_code == 403
    assert client.delete(
        f"/api/v2/dayclose/closes/{close_id}", headers=emp_h,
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


# ── Sub-departments (P2-4) ─────────────────────────────────


def test_sub_department_one_level_rules(client, test_store_id):
    h = _admin(client, test_store_id)
    tobacco = _mk_department(client, h, "Tobacco")
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": "Cigarettes", "parent_id": tobacco["id"],
    })
    assert resp.status_code == 201, resp.text
    cigs = resp.json()["department"]
    assert cigs["parent_id"] == tobacco["id"]
    assert cigs["parent_name"] == "Tobacco"

    # Depth 2 is rejected: can't nest under a sub-department.
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": "Menthols", "parent_id": cigs["id"],
    })
    assert resp.status_code == 409

    # A department with children can't itself gain a parent.
    other = _mk_department(client, h, "Beverages")
    resp = client.put(
        f"/api/v2/dayclose/departments/{tobacco['id']}", headers=h,
        json={"parent_id": other["id"]},
    )
    assert resp.status_code == 409

    # Self-parenting is a cycle.
    resp = client.put(
        f"/api/v2/dayclose/departments/{other['id']}", headers=h,
        json={"parent_id": other["id"]},
    )
    assert resp.status_code == 409

    # Unknown / cross-store parent 404s.
    resp = client.post("/api/v2/dayclose/departments", headers=h, json={
        "name": "Bad", "parent_id": 999999,
    })
    assert resp.status_code == 404

    # 0 clears the link.
    resp = client.put(
        f"/api/v2/dayclose/departments/{cigs['id']}", headers=h,
        json={"parent_id": 0},
    )
    assert resp.status_code == 200
    assert resp.json()["department"]["parent_id"] is None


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
