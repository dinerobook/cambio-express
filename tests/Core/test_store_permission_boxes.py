"""Every store capability its own box (owner, 2026-12-02; list of
nine confirmed 2026-12-04).

Pins three things:
- the one-time copy (``api/Core/Permissions/split_resources.py``)
  gives each new box exactly the access its old area gave, and writes
  it OFF where the old area was off, so nobody gains or loses;
- each route answers to its new box, not the old area or the role;
- the Admin holds every box, Retail setup ones only where the store
  has that switch.
"""
from __future__ import annotations

from tests._app import db, db_session
from tests.conftest import login_admin, login_employee


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _employee(
    client, store_id: int, username: str, matrix: dict | None,
) -> dict:
    """A fresh employee holding exactly ``matrix`` (their own rows),
    or the store's Employee row when ``matrix`` is None."""
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, role="employee",
                 is_active=True)
        u.set_password("emppass1234")
        db.session.add(u)
        db.session.commit()
        uid = int(u.id)
    if matrix is not None:
        set_user_permissions(store_id, uid, matrix)
    return _h(login_employee(client, store_id, username, "emppass1234"))


def _flag_on(store_id: int, *keys: str) -> None:
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        for key in keys:
            db.session.add(StoreFeatureOverride(
                store_id=store_id, flag_key=key, enabled=True,
            ))
        db.session.commit()
    forget_store_modules(store_id)


# ── The one-time copy ───────────────────────────────────────


def test_split_rows_copies_the_old_area_and_writes_off_where_it_was_off():
    from api.Core.Permissions import _RESOURCE_NONE
    from api.Core.Permissions.split_resources import split_rows
    rows = split_rows([
        ("day_close", "read"), ("day_close", "update"),
        ("users", "read"),
        ("time_clock", "read"), ("time_clock", "create"),
    ])
    got = set(rows)
    for box in ("departments", "chart_of_accounts", "fuel_setup",
                "register_connection"):
        assert (box, "update") in got
    # Users View → Roles View only; Users Edit was off.
    assert ("roles", "read") in got
    assert not {("roles", a) for a in ("create", "update", "delete")} & got
    # Time clock without Edit → Payroll written OFF, never left out.
    assert ("payroll", _RESOURCE_NONE) in got
    # No Store settings row → TV display not mentioned (falls back).
    assert not any(r == "tv_display" for r, _ in rows)


def test_split_rows_leaves_a_box_already_there_alone():
    from api.Core.Permissions.split_resources import split_rows
    rows = [("day_close", "update"), ("departments", "__none__")]
    assert split_rows(rows) == rows + [
        ("chart_of_accounts", "update"), ("fuel_setup", "update"),
        ("register_connection", "update"),
    ]


def _seed_old_world(store_id: int) -> dict[str, int]:
    """Rows as they stood before the boxes: the store's Employee row
    with Day close Edit, Team Edit, Settings and Time clock Edit; one
    login whose own rows turned Day close Edit off; a saved store role
    and a staff role's Store tab with the old areas."""
    from api.Core.Permissions import _replace_subject_rows
    from api.Modules.Staff.Models import StaffRole, StaffRoleGrant
    from api.Modules.Tenancy.Models import (
        StoreRole, StoreRolePermission, User,
    )
    _replace_subject_rows(str(store_id), {"employee": [
        ("day_close", "read"), ("day_close", "update"),
        ("users", "read"), ("users", "update"),
        ("settings", "read"), ("settings", "update"),
        ("time_clock", "read"), ("time_clock", "update"),
    ]})
    with db_session():
        u = User(store_id=store_id, username="split.limited@test.com",
                 role="employee", is_active=True)
        u.set_password("emppass1234")
        db.session.add(u)
        role = StoreRole(store_id=store_id, name="Old manager")
        db.session.add(role)
        db.session.flush()
        for resource, action in (
            ("day_close", "read"), ("day_close", "update"),
            ("users", "read"), ("users", "update"),
        ):
            db.session.add(StoreRolePermission(
                store_id=store_id, role_id=role.id,
                resource=resource, action=action,
            ))
        staff = StaffRole(name="Old helpdesk", created_by=None)
        staff.grants.append(StaffRoleGrant(area="store:time_clock", action="update"))
        staff.grants.append(StaffRoleGrant(area="store:settings", action="read"))
        db.session.add(staff)
        db.session.commit()
        ids = {"user": int(u.id), "role": int(role.id), "staff": int(staff.id)}
    # The limited login: Day close View only, on their own rows.
    _replace_subject_rows(str(store_id), {f"user:{ids['user']}": [
        ("day_close", "read"),
    ]})
    return ids


def _forget_marker() -> None:
    from api.Core.Permissions.split_resources import MARKER
    from api.Modules.Superadmin.Models import PlatformSetting
    with db_session():
        db.session.query(PlatformSetting).filter_by(key=MARKER).delete()
        db.session.commit()


def test_the_copy_keeps_everyone_where_they_were(test_store_id):
    from api.Core.Permissions import check_permission, resolve_grants
    from api.Core.Permissions.split_resources import split_store_boxes
    from api.Modules.Staff.Models import StaffRole
    from api.Modules.Tenancy.Models import StoreRole
    ids = _seed_old_world(test_store_id)
    _forget_marker()
    with db_session():
        assert split_store_boxes(db.session) is True

    # The store's Employee row: each old right through its new box.
    for resource, action in (
        ("departments", "update"), ("chart_of_accounts", "update"),
        ("fuel_setup", "update"), ("register_connection", "update"),
        ("roles", "read"), ("roles", "create"), ("roles", "update"),
        ("roles", "delete"), ("tv_display", "read"),
        ("tv_display", "update"), ("payroll", "update"),
    ):
        assert check_permission("employee", test_store_id, resource, action), (
            resource, action,
        )
    # Billing had no old area: still nobody's but the Admin's.
    assert not check_permission("employee", test_store_id, "billing", "update")

    # The login whose own rows had Day close Edit off gains no Retail
    # setup box from the Employee row underneath.
    mine = resolve_grants("employee", test_store_id, user_id=ids["user"])
    for box in ("departments", "chart_of_accounts", "fuel_setup",
                "register_connection"):
        assert (box, "update") not in mine, box
    # ...and keeps the areas their rows never mentioned.
    assert ("payroll", "update") in mine

    with db_session():
        role = db.session.get(StoreRole, ids["role"])
        assert role is not None
        have = {(p.resource, p.action) for p in role.permissions}
        assert {("departments", "update"), ("roles", "read"),
                ("roles", "create"), ("roles", "update"),
                ("roles", "delete")} <= have
        assert not any(r in ("payroll", "tv_display") for r, _ in have)
        staff = db.session.get(StaffRole, ids["staff"])
        assert staff is not None
        grants = {(g.area, g.action) for g in staff.grants}
        assert ("store:payroll", "update") in grants
        assert ("store:tv_display", "read") in grants
        assert ("store:tv_display", "update") not in grants


def test_the_copy_runs_once(test_store_id):
    from api.Core.Permissions import check_permission, set_store_permissions
    from api.Core.Permissions.split_resources import split_store_boxes
    _seed_old_world(test_store_id)
    _forget_marker()
    with db_session():
        assert split_store_boxes(db.session) is True
    # A store admin then takes Departments away from the Employee row.
    from api.Core.Permissions import get_permission_matrix
    m = get_permission_matrix(
        test_store_id, ["employee"], ["employee"],
    )["matrix"]["employee"]
    m["departments"] = {"update": False}
    set_store_permissions(test_store_id, "employee", m)
    with db_session():
        assert split_store_boxes(db.session) is False
    assert not check_permission(
        "employee", test_store_id, "departments", "update",
    )


# ── Each route answers to its own box ───────────────────────


def test_departments_need_their_box_not_day_close_edit(client, test_store_id):
    body = {"name": "Snacks"}
    h = _employee(client, test_store_id, "box.dc@test.com",
                  {"day_close": {"read": True, "update": True}})
    assert client.post("/api/v2/dayclose/departments", headers=h,
                       json=body).status_code == 403
    h = _employee(client, test_store_id, "box.dept@test.com",
                  {"day_close": {"read": True}, "departments": {"update": True}})
    assert client.post("/api/v2/dayclose/departments", headers=h,
                       json=body).status_code == 201


def test_fuel_grades_need_fuel_setup(client, test_store_id):
    _flag_on(test_store_id, "fuel_book")
    body = {"code": "1", "name": "Regular"}
    h = _employee(client, test_store_id, "box.fuel1@test.com",
                  {"day_close": {"read": True, "update": True}})
    assert client.post("/api/v2/fuel/grades", headers=h,
                       json=body).status_code == 403
    # The daily fuel entry stays Day close work.
    assert client.get("/api/v2/fuel/grades", headers=h).status_code == 200
    h = _employee(client, test_store_id, "box.fuel2@test.com",
                  {"day_close": {"read": True}, "fuel_setup": {"update": True}})
    assert client.post("/api/v2/fuel/grades", headers=h,
                       json=body).status_code == 201


def test_register_connection_needs_its_box(client, test_store_id):
    h = _employee(client, test_store_id, "box.reg1@test.com",
                  {"day_close": {"read": True, "update": True}})
    assert client.get("/api/v2/posimport/agent-keys", headers=h).status_code == 403
    assert client.post("/api/v2/posimport/agent-pairing", headers=h).status_code == 403
    # Importing the register's files stays Day close Edit.
    assert client.get("/api/v2/posimport/staged", headers=h).status_code == 200
    h = _employee(client, test_store_id, "box.reg2@test.com",
                  {"register_connection": {"update": True}})
    assert client.get("/api/v2/posimport/agent-keys", headers=h).status_code == 200


def test_chart_of_accounts_needs_its_box(client, test_store_id):
    _flag_on(test_store_id, "register_day_book")
    url = "/api/v2/storebook/accounts"
    h = _employee(client, test_store_id, "box.coa1@test.com",
                  {"day_close": {"read": True, "update": True}})
    assert client.get(url, headers=h).status_code == 403
    h = _employee(client, test_store_id, "box.coa2@test.com",
                  {"chart_of_accounts": {"update": True}})
    assert client.get(url, headers=h).status_code == 200


def test_payroll_needs_its_box_not_time_clock_edit(client, test_store_id):
    url = "/api/v2/admin/timeclock/credentials"
    h = _employee(client, test_store_id, "box.pay1@test.com",
                  {"time_clock": {"read": True, "create": True, "update": True}})
    assert client.get(url, headers=h).status_code == 403
    h = _employee(client, test_store_id, "box.pay2@test.com",
                  {"time_clock": {"read": True}, "payroll": {"update": True}})
    assert client.get(url, headers=h).status_code == 200


def test_billing_is_a_box_an_employee_can_be_given(client, test_store_id):
    url = "/api/v2/admin/subscription"
    h = _employee(client, test_store_id, "box.bill1@test.com",
                  {"settings": {"read": True, "update": True}})
    assert client.get(url, headers=h).status_code == 403
    assert client.get("/api/v2/admin/referrals", headers=h).status_code == 403
    h = _employee(client, test_store_id, "box.bill2@test.com",
                  {"billing": {"update": True}})
    assert client.get(url, headers=h).status_code == 200
    # The admin keeps it.
    admin = _h(login_admin(client, test_store_id))
    assert client.get(url, headers=admin).status_code == 200


def test_roles_need_roles_and_access(client, test_store_id):
    body = {"name": "Cashier", "matrix": {"transfers": {"read": True}}}
    h = _employee(client, test_store_id, "box.roles1@test.com",
                  {"users": {"read": True, "update": True}})
    assert client.post("/api/v2/admin/roles", headers=h,
                       json=body).status_code == 403
    # Whoever gives people roles still sees the list.
    assert client.get("/api/v2/admin/roles", headers=h).status_code == 200
    h = _employee(client, test_store_id, "box.roles2@test.com",
                  {"transfers": {"read": True},
                   "roles": {"read": True, "create": True}})
    assert client.post("/api/v2/admin/roles", headers=h,
                       json=body).status_code == 201
    # The built-in rows: only a store admin with the box edits them.
    assert client.get("/api/v2/admin/store-permissions",
                      headers=h).json()["editable_roles"] == []


def test_support_tickets_follow_their_box(client, test_store_id):
    ticket = {"category": "question", "subject": "Hi", "body": "Help"}
    # Everyone at the store files and follows tickets by default.
    h = _employee(client, test_store_id, "box.tk1@test.com", None)
    r = client.post("/api/v2/tickets", headers=h, json=ticket)
    assert r.status_code == 201, r.text
    tid = r.json()["ticket"]["id"]
    assert client.get("/api/v2/tickets", headers=h).status_code == 200
    # Changing its status is the box's Edit (the Admin's by default).
    assert client.put(f"/api/v2/tickets/{tid}", headers=h,
                      json={"status": "resolved"}).status_code == 403
    admin = _h(login_admin(client, test_store_id))
    assert client.put(f"/api/v2/tickets/{tid}", headers=admin,
                      json={"status": "resolved"}).status_code == 200
    # Taken away: no list, no filing, and the badge counts nothing.
    h = _employee(client, test_store_id, "box.tk2@test.com",
                  {"support_tickets": {"read": False}})
    assert client.get("/api/v2/tickets", headers=h).status_code == 403
    assert client.get(f"/api/v2/tickets/{tid}", headers=h).status_code == 403
    assert client.post("/api/v2/tickets", headers=h,
                       json=ticket).status_code == 403
    assert client.get("/api/v2/tickets/unread", headers=h).json() == {"unread": 0}


# ── The Admin holds every box, Retail setup with its switch ──


def test_the_admin_holds_the_boxes_retail_setup_with_its_switch(test_store_id):
    from api.Core.Permissions import check_permission
    always = ("roles", "payroll", "billing", "support_tickets", "tv_display")
    for box in always:
        assert check_permission("admin", test_store_id, box, "update"), box
    assert not check_permission(
        "admin", test_store_id, "chart_of_accounts", "update",
    )
    assert not check_permission("admin", test_store_id, "fuel_setup", "update")
    _flag_on(test_store_id, "register_day_book", "fuel_book")
    assert check_permission(
        "admin", test_store_id, "chart_of_accounts", "update",
    )
    assert check_permission("admin", test_store_id, "fuel_setup", "update")
