"""Departments: Add, Edit and Delete boxes; Delete replaces Active /
Inactive; the platform edits a store's Admin role (owner, 2026-12-10).

What is pinned:

* a store's Admin adds and edits departments but does not delete them
  until the platform turns Departments Delete on for that store, from
  the store page's Admin role (``/superadmin/stores/{id}/admin-role``,
  audited); the platform can turn any of the Admin's boxes off too;
* the Admin role takes only boxes of areas the store's modules open,
  and no store login changes it;
* deleting a department takes it out of every list and frees its
  register numbers, its Daily book line, its sub-departments and its
  items, while the days it sold on keep their numbers;
* adding a department with a deleted one's name brings that one back;
* a department is never switched off any more (``is_active`` is
  refused);
* everyone who could edit departments before keeps adding them (the
  one-time copy ``casbin_actions:departments_create``).
"""
from __future__ import annotations

from datetime import date

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin, make_employee_client

DEPTS = "/api/v2/dayclose/departments"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _admin_role_url(store_id):
    return f"/api/v2/superadmin/stores/{store_id}/admin-role"


def _add(client, h, name, **extra):
    resp = client.post(DEPTS, headers=h, json={"name": name, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()["department"]


def _give_admin_delete(client, store_id, on=True):
    sa = _h(login_superadmin(client))
    role = client.get(_admin_role_url(store_id), headers=sa)
    assert role.status_code == 200, role.text
    held = set(role.json()["held"])
    if on:
        held.add("departments.delete")
    else:
        held.discard("departments.delete")
    resp = client.put(_admin_role_url(store_id), headers=sa,
                      json={"grants": sorted(held)})
    assert resp.status_code == 200, resp.text
    return resp.json()


# ── Who may do what ─────────────────────────────────────────


def test_the_admin_adds_and_edits_but_does_not_delete(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Grocery")
    resp = client.put(f"{DEPTS}/{dept['id']}", headers=h, json={"name": "Groceries"})
    assert resp.status_code == 200, resp.text
    assert client.delete(f"{DEPTS}/{dept['id']}", headers=h).status_code == 403
    assert [d["name"] for d in client.get(DEPTS, headers=h).json()["departments"]] == [
        "Groceries",
    ]


def test_the_platform_gives_the_admin_delete_and_takes_it_back(
    client, test_store_id,
):
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Ice")
    answer = _give_admin_delete(client, test_store_id)
    assert "departments.delete" in answer["held"]
    assert answer["changed"] == ["departments.delete"]
    assert client.delete(f"{DEPTS}/{dept['id']}", headers=h).status_code == 200
    assert client.get(DEPTS, headers=h).json()["departments"] == []

    other = _add(client, h, "Snacks")
    answer = _give_admin_delete(client, test_store_id, on=False)
    assert "departments.delete" not in answer["held"]
    assert answer["changed"] == []
    assert client.delete(f"{DEPTS}/{other['id']}", headers=h).status_code == 403


def test_the_platform_can_take_a_box_off_the_admin(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Beer")
    sa = _h(login_superadmin(client))
    held = set(client.get(_admin_role_url(test_store_id), headers=sa).json()["held"])
    held.discard("departments.update")
    resp = client.put(_admin_role_url(test_store_id), headers=sa,
                      json={"grants": sorted(held)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["changed"] == ["departments.update"]
    assert client.put(f"{DEPTS}/{dept['id']}", headers=h,
                      json={"name": "Beer & wine"}).status_code == 403
    # Adding is still theirs.
    _add(client, h, "Wine")


def test_the_admin_role_takes_only_open_boxes_and_is_audited(
    client, test_store_id,
):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sa = _h(login_superadmin(client))
    role = client.get(_admin_role_url(test_store_id), headers=sa).json()
    assert "departments.delete" in role["off_by_default"]
    assert "departments.delete" in role["open"]
    assert "departments.delete" not in role["held"]
    assert role["actions"]["departments"] == ["create", "update", "delete"]
    resp = client.put(_admin_role_url(test_store_id), headers=sa,
                      json={"grants": ["nope.read"]})
    assert resp.status_code == 422
    _give_admin_delete(client, test_store_id)
    with db_session():
        rows = db.session.query(SuperadminAuditLog).filter_by(
            action="update_store_admin_role",
        ).all()
        assert rows and "departments.delete on" in rows[-1].details


def test_no_store_login_edits_the_admin_role(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(_admin_role_url(test_store_id), headers=h).status_code == 403
    assert client.put(_admin_role_url(test_store_id), headers=h,
                      json={"grants": []}).status_code == 403


def test_an_employee_with_add_alone_cannot_edit_or_delete(client, test_store_id):
    _c, token = make_employee_client(test_store_id, permissions={
        "day_close": {"read": True}, "departments": {"create": True},
    })
    emp = _h(token)
    dept = _add(client, emp, "Candy")
    assert client.put(f"{DEPTS}/{dept['id']}", headers=emp,
                      json={"name": "Sweets"}).status_code == 403
    assert client.delete(f"{DEPTS}/{dept['id']}", headers=emp).status_code == 403


# ── What deleting does ──────────────────────────────────────


def test_deleting_frees_everything_but_keeps_the_days_it_sold_on(
    client, test_store_id,
):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.DayClose.Models import Department, DepartmentSale, RegisterClose
    from api.Modules.PosImport.Models import PosMerchandiseMap
    from api.Modules.StoreBook.Models import StoreBookAccount
    h = _h(login_admin(client, test_store_id))
    parent = _add(client, h, "Tobacco", pos_codes=["12"])
    child = _add(client, h, "Vape", parent_id=parent["id"])
    with db_session():
        db.session.add(PriceBookItem(
            store_id=test_store_id, pos_code="0001", name="Lighter",
            department_id=parent["id"],
        ))
        db.session.add(StoreBookAccount(
            store_id=test_store_id, department_id=parent["id"],
            line="merchandise", effect=1,
        ))
        close = RegisterClose(
            store_id=test_store_id, report_date=date(2026, 12, 1),
            register_label="Register 1",
        )
        db.session.add(close)
        db.session.flush()
        db.session.add(DepartmentSale(
            store_id=test_store_id, register_close_id=close.id,
            department_id=parent["id"], amount_cents=12_345,
        ))
        db.session.commit()
    _give_admin_delete(client, test_store_id)
    assert client.delete(f"{DEPTS}/{parent['id']}", headers=h).status_code == 200
    # Twice is a 404: it is gone.
    assert client.delete(f"{DEPTS}/{parent['id']}", headers=h).status_code == 404
    assert client.put(f"{DEPTS}/{parent['id']}", headers=h,
                      json={"name": "x"}).status_code == 404
    listed = client.get(DEPTS, headers=h).json()["departments"]
    assert [(d["name"], d["parent_id"]) for d in listed] == [("Vape", None)]
    with db_session():
        assert db.session.query(PosMerchandiseMap).filter_by(
            store_id=test_store_id, merchandise_code="12",
        ).count() == 0
        assert db.session.query(StoreBookAccount).filter_by(
            department_id=parent["id"],
        ).count() == 0
        assert db.session.query(PriceBookItem).filter_by(
            name="Lighter",
        ).one().department_id is None
        # The day it sold on keeps its number, under the same row.
        assert db.session.query(DepartmentSale).filter_by(
            department_id=parent["id"],
        ).one().amount_cents == 12_345
        assert db.session.get(Department, parent["id"]).name == "Tobacco"
        assert db.session.get(Department, child["id"]).parent_id is None
    # The freed number can go to another department.
    _add(client, h, "Cigars", pos_codes=["12"])


def test_adding_a_deleted_name_brings_it_back(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Lottery", department_type="lottery_sell")
    _give_admin_delete(client, test_store_id)
    assert client.delete(f"{DEPTS}/{dept['id']}", headers=h).status_code == 200
    again = _add(client, h, "lottery")
    assert again["id"] == dept["id"]
    assert again["name"] == "lottery"
    # A live name is still refused.
    resp = client.post(DEPTS, headers=h, json={"name": "LOTTERY"})
    assert resp.status_code == 409


def test_a_department_is_never_switched_off(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Dairy")
    resp = client.put(f"{DEPTS}/{dept['id']}", headers=h, json={"is_active": False})
    assert resp.status_code == 422


def test_deleting_is_audited(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    h = _h(login_admin(client, test_store_id))
    dept = _add(client, h, "Ice cream")
    _give_admin_delete(client, test_store_id)
    assert client.delete(f"{DEPTS}/{dept['id']}", headers=h).status_code == 200
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, action="delete_department",
        ).count() == 1


# ── The one-time copy ───────────────────────────────────────


def test_whoever_could_edit_departments_keeps_adding():
    from api.Core.Permissions.split_resources import ACTION_WAVES, added_actions
    (_marker, wave), = ACTION_WAVES
    assert added_actions([("departments", "update")], wave) == [
        ("departments", "create"),
    ]
    assert added_actions(
        [("departments", "update"), ("departments", "create")], wave,
    ) == []
    assert added_actions([("departments", "__none__")], wave) == []
    assert added_actions([("day_close", "update")], wave) == []
