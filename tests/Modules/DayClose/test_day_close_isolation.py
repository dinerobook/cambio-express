"""DayClose: cross-store isolation, validation and audit trail.

Complements `test_day_close.py` (math + happy paths). Pins:
  * another store's departments / closes are 404 and never listed,
    and cannot be referenced from a close in this store,
  * rename collisions and department-ref errors map to 409 / 404,
  * bad dates and out-of-range bodies are 422,
  * every mutating route writes an `audit_operator_log` row and a
    rejected one writes none.
"""
import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import DayCloseNotFoundError
from tests._app import db, db_session
from tests._register_close import book_close
from tests.conftest import login_admin, make_employee_client


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _second_store_admin(client):
    from api.Modules.Tenancy.Models import Store, User
    with db_session():
        s = Store(name="Close B", slug="close-b", email="b@x.com",
                  plan="basic", business_type="cstore")  # Retail store: the Admin follows its modules.
        db.session.add(s)
        db.session.flush()
        u = User(store_id=s.id, username="admin-cb@x.com",
                 full_name="Admin B", role="admin")
        u.set_password("testpass123!")
        db.session.add(u)
        db.session.commit()
        sid = s.id
    return sid, _h(login_admin(client, sid))


def _dept(client, h, name):
    resp = client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _audit_actions(store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [r.action for r in db.session.query(OperatorAuditLog)
                .filter_by(store_id=store_id).order_by(
                    OperatorAuditLog.id).all()]


# ── isolation ───────────────────────────────────────────────


def test_other_stores_department_and_close_are_404(client, test_store_id):
    h_a = _h(login_admin(client, test_store_id))
    dept = _dept(client, h_a, "Grocery")
    book_close(test_store_id, "2026-08-20", gross_sales=100.0,
               department_sales={dept["id"]: 60.0})
    sid_b, h_b = _second_store_admin(client)

    assert client.put(
        f"/api/v2/dayclose/departments/{dept['id']}", headers=h_b,
        json={"name": "Hijack"},
    ).status_code == 404
    # B cannot book sales against A's department.
    with pytest.raises(DayCloseNotFoundError):
        book_close(sid_b, "2026-08-20", department_sales={dept["id"]: 10.0})

    assert client.get("/api/v2/dayclose/departments",
                      headers=h_b).json()["departments"] == []
    b_day = client.get("/api/v2/dayclose/day/2026-08-20",
                       headers=h_b).json()
    assert b_day["closes"] == [] and b_day["gross_sales"] == 0

    # A's data is untouched.
    a_day = client.get("/api/v2/dayclose/day/2026-08-20",
                       headers=h_a).json()
    assert len(a_day["closes"]) == 1
    assert a_day["gross_sales"] == 100.0


def test_same_department_name_allowed_in_different_stores(
    client, test_store_id,
):
    h_a = _h(login_admin(client, test_store_id))
    _, h_b = _second_store_admin(client)
    _dept(client, h_a, "Produce")
    _dept(client, h_b, "Produce")


def test_requests_without_token_are_401(client):
    assert client.get("/api/v2/dayclose/departments").status_code == 401
    assert client.get("/api/v2/dayclose/day/2026-08-20").status_code == 401


def test_employee_cannot_rename_a_department(client, test_store_id):
    h_a = _h(login_admin(client, test_store_id))
    dept = _dept(client, h_a, "Deli")
    _, emp_jwt = make_employee_client(test_store_id)
    assert client.put(
        f"/api/v2/dayclose/departments/{dept['id']}", headers=_h(emp_jwt),
        json={"name": "x"},
    ).status_code == 403


# ── validation ──────────────────────────────────────────────


@pytest.mark.parametrize("day", ["2026-13-01", "2026-02-30", "20260820x",
                                 "2026-8-200"])
def test_bad_day_is_422(client, test_store_id, day):
    h = _h(login_admin(client, test_store_id))
    assert client.get(f"/api/v2/dayclose/day/{day}",
                      headers=h).status_code == 422


def test_department_validation_and_rename_conflict(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    a = _dept(client, h, "Alpha")
    b = _dept(client, h, "Beta")
    assert client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": ""}).status_code == 422
    assert client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": "x" * 81}).status_code == 422
    # Renaming onto another department (case-insensitive) conflicts.
    resp = client.put(f"/api/v2/dayclose/departments/{b['id']}",
                      headers=h, json={"name": "ALPHA"})
    assert resp.status_code == 409
    # Renaming to its own name is fine.
    assert client.put(f"/api/v2/dayclose/departments/{a['id']}",
                      headers=h, json={"name": "Alpha"}).status_code == 200
    assert client.put("/api/v2/dayclose/departments/999999", headers=h,
                      json={"name": "Z"}).status_code == 404


def test_deleted_department_hidden_unless_requested(
    client, test_store_id,
):
    from api.Modules.Tenancy.Models import Store
    h = _h(login_admin(client, test_store_id))
    d = _dept(client, h, "Seasonal")
    with db_session():
        db.session.get(Store, test_store_id).admin_boxes = {
            "departments.delete": True,
        }
        db.session.commit()
    assert client.delete(f"/api/v2/dayclose/departments/{d['id']}",
                         headers=h).status_code == 200
    assert client.get("/api/v2/dayclose/departments",
                      headers=h).json()["departments"] == []
    with db_session():
        assert db.session.get(Department, d["id"]) is not None


# ── audit trail ─────────────────────────────────────────────


def test_every_mutation_is_audited(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    d = _dept(client, h, "Audited")
    client.put(f"/api/v2/dayclose/departments/{d['id']}", headers=h,
               json={"is_ebt": True})
    assert _audit_actions(test_store_id) == [
        "create_department", "update_department",
    ]


def test_rejected_mutations_write_no_audit_row(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    _dept(client, h, "Once")
    before = _audit_actions(test_store_id)
    assert client.post("/api/v2/dayclose/departments", headers=h,
                       json={"name": "once"}).status_code == 409
    assert _audit_actions(test_store_id) == before
