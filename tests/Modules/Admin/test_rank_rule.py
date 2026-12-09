"""The rank rule (api/Core/Permissions/ranks.py): who may change
whom on the team pages.

Security-critical. Before this rule (audit of 2026-10-08):
  * an employee given the Team permission could promote a
    colleague to admin, reset the admin's password, create new
    admins, or hand a colleague (or a saved role) every permission.

The rule under test: you may manage people at or below your own
rank (employee < admin < superadmin; there is no owner rank since
2026-12-04, a store's Admins are peers), assign roles at or below it, and
never grant access you do not hold yourself (which only bites on
employee-rank actors; admins hold the whole store).
"""
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _mk_user(store_id, username, role="employee", password="pw12345678"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, role=role,
                 is_active=True)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        return u.id


def _login(client, username, password, store_id):
    r = client.post("/api/v2/auth/login", json={
        "username": username, "password": password, "store_id": store_id,
    })
    return r.status_code, r.get_json()


def _give_employee_team_rights(store_id, *, create=False):
    """Employee role: Team edit (and optionally create) on top of
    the defaults. Returns a restore callable."""
    from api.Core.Permissions import (
        get_permission_matrix, reset_store_to_defaults,
        set_store_permissions,
    )
    cur = get_permission_matrix(
        store_id, ["employee"], ["employee"],
    )["matrix"]["employee"]
    cur["users"] = {"read": True, "update": True,
                    "create": create, "delete": False}
    # Roles & access is its own box since 2026-12; whoever had Team
    # edit got it with the split (``split_resources``).
    cur["roles"] = {"read": True, "update": True,
                    "create": True, "delete": True}
    set_store_permissions(store_id, "employee", cur)
    return lambda: reset_store_to_defaults(store_id, "employee")


def _all_on():
    from api.Core.Permissions import RBAC_ACTIONS, RBAC_RESOURCES
    return {r: {a: True for a in RBAC_ACTIONS} for r in RBAC_RESOURCES}


def _admin_boxes(store_id):
    """Every box the store's Admin holds: the most a role here may
    be given (owner, 2026-12-06)."""
    from api.Core.Permissions import RBAC_ACTIONS, RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import admin_grants
    held = admin_grants(int(store_id), RBAC_RESOURCES)
    return {
        r: {a: (r, a) in held for a in RBAC_ACTIONS} for r in RBAC_RESOURCES
    }


def test_admin_still_manages_peers_and_employees(client, test_store_id):
    """Unchanged behaviour at equal rank: admins run the store
    together, including each other's logins."""
    peer = _mk_user(test_store_id, "peer.admin@test.com", role="admin")
    emp = _mk_user(test_store_id, "peer.emp@test.com")
    tok = login_admin(client, test_store_id)
    r = client.patch(
        f"/api/v2/admin/users/{peer}", headers=_h(tok),
        json={"password": "new-peer-pass"},
    )
    assert r.status_code == 200, r.text
    r = client.patch(
        f"/api/v2/admin/users/{emp}", headers=_h(tok), json={"role": "admin"},
    )
    assert r.status_code == 200, r.text


# ── Finding 2: the Team permission is not a store takeover ──


def test_employee_with_team_rights_cannot_escalate(
    client, test_store_id, test_admin_id,
):
    restore = _give_employee_team_rights(test_store_id, create=True)
    try:
        actor = _mk_user(test_store_id, "hr.emp@test.com")
        buddy = _mk_user(test_store_id, "buddy.emp@test.com")
        tok = login_employee(
            client, test_store_id, "hr.emp@test.com", password="pw12345678",
        )

        rows = client.get("/api/v2/admin/users", headers=_h(tok)).get_json()
        assert rows["assignable_roles"] == ["employee"]
        by_id = {r["id"]: r for r in rows["rows"]}
        assert by_id[test_admin_id]["can_manage"] is False
        assert by_id[buddy]["can_manage"] is True
        assert by_id[actor]["can_manage"] is True

        # Up the ladder: no.
        r = client.patch(
            f"/api/v2/admin/users/{buddy}", headers=_h(tok),
            json={"role": "admin"},
        )
        assert r.status_code == 403, r.text
        r = client.patch(
            f"/api/v2/admin/users/{test_admin_id}", headers=_h(tok),
            json={"password": "takeover-1"},
        )
        assert r.status_code == 403, r.text
        r = client.post(
            "/api/v2/admin/users", headers=_h(tok), json={
                "full_name": "New Admin",
                "email": "new.admin@test.com", "password": "pw12345678",
                "role": "admin",
            },
        )
        assert r.status_code == 403, r.text

        # Sideways with more access than they hold: no.
        r = client.put(
            f"/api/v2/admin/users/{buddy}/permissions", headers=_h(tok),
            json={"matrix": _all_on()},
        )
        assert r.status_code == 403, r.text
        assert "users.delete" in r.get_json()["detail"]
        r = client.post(
            "/api/v2/admin/roles", headers=_h(tok),
            json={"name": "Everything", "matrix": _all_on()},
        )
        assert r.status_code == 403, r.text
        r = client.post(
            "/api/v2/admin/users", headers=_h(tok), json={
                "full_name": "New Emp",
                "email": "new.emp@test.com", "password": "pw12345678",
                "role": "employee", "permissions": _all_on(),
            },
        )
        assert r.status_code == 403, r.text

        # Within their own access: yes.
        r = client.patch(
            f"/api/v2/admin/users/{buddy}", headers=_h(tok),
            json={"full_name": "Buddy"},
        )
        assert r.status_code == 200, r.text
        r = client.put(
            f"/api/v2/admin/users/{buddy}/permissions", headers=_h(tok),
            json={"matrix": {"time_clock": {"read": True}}},
        )
        assert r.status_code == 200, r.text
        r = client.post(
            "/api/v2/admin/users", headers=_h(tok), json={
                "full_name": "New Emp",
                "email": "new.emp@test.com", "password": "pw12345678",
                "role": "employee",
            },
        )
        assert r.status_code == 201, r.text
    finally:
        restore()


def test_employee_cannot_assign_a_saved_role_beyond_own_access(
    client, test_store_id,
):
    """A saved role made by an admin with every permission is a
    matrix like any other: an employee may not put a colleague
    in it, nor widen a role they may edit beyond their own grants."""
    admin_tok = login_admin(client, test_store_id)
    made = client.post(
        "/api/v2/admin/roles", headers=_h(admin_tok),
        json={"name": "Manager", "matrix": _admin_boxes(test_store_id)},
    )
    assert made.status_code == 201, made.text
    role_id = made.get_json()["id"]
    restore = _give_employee_team_rights(test_store_id)
    try:
        _mk_user(test_store_id, "hr2.emp@test.com")
        buddy = _mk_user(test_store_id, "buddy2.emp@test.com")
        tok = login_employee(
            client, test_store_id, "hr2.emp@test.com", password="pw12345678",
        )
        r = client.put(
            f"/api/v2/admin/users/{buddy}/role", headers=_h(tok),
            json={"role_id": role_id},
        )
        assert r.status_code == 403, r.text
        r = client.put(
            f"/api/v2/admin/roles/{role_id}", headers=_h(tok),
            json={"matrix": _all_on()},
        )
        assert r.status_code == 403, r.text
    finally:
        restore()
        client.delete(f"/api/v2/admin/roles/{role_id}", headers=_h(admin_tok))


def test_employee_cannot_widen_their_own_role_via_store_permissions(
    client, test_store_id,
):
    """Settings edit on an employee lets them edit the Employee
    built-in role — which is their own access. It stays within
    what they already hold."""
    from api.Core.Permissions import (
        get_permission_matrix, reset_store_to_defaults,
        set_store_permissions,
    )
    cur = get_permission_matrix(
        test_store_id, ["employee"], ["employee"],
    )["matrix"]["employee"]
    cur["settings"] = {"read": True, "update": True,
                       "create": False, "delete": False}
    set_store_permissions(test_store_id, "employee", cur)
    try:
        _mk_user(test_store_id, "settings.emp@test.com")
        tok = login_employee(
            client, test_store_id, "settings.emp@test.com",
            password="pw12345678",
        )
        widened = dict(cur)
        widened["users"] = {a: True for a in ("create", "read", "update", "delete")}
        r = client.put(
            "/api/v2/admin/store-permissions", headers=_h(tok),
            json={"matrix": {"employee": widened}},
        )
        assert r.status_code == 403, r.text
    finally:
        reset_store_to_defaults(test_store_id, "employee")


# ── Finding 7: a rejected matrix save writes nothing ──


def test_store_permissions_rejected_body_writes_nothing(
    client, test_store_id,
):
    from api.Core.Permissions import _get_enforcer, get_permission_matrix
    from api.Modules.Audit.Models import OperatorAuditLog
    tok = login_admin(client, test_store_id)
    emp = get_permission_matrix(
        test_store_id, ["employee"], ["employee"],
    )["matrix"]["employee"]
    emp["transfers"] = {"create": False, "read": False,
                        "update": False, "delete": False}
    with db_session():
        n0 = db.session.query(OperatorAuditLog).count()
    before = _get_enforcer().get_filtered_policy(0, "employee", str(test_store_id))

    r = client.put(
        "/api/v2/admin/store-permissions", headers=_h(tok),
        json={"matrix": {"employee": emp, "admin": {}}},
    )
    assert r.status_code == 403
    r2 = client.put(
        "/api/v2/admin/store-permissions", headers=_h(tok),
        json={"matrix": {"employee": "not-a-matrix"}},
    )
    assert r2.status_code == 422

    assert _get_enforcer().get_filtered_policy(
        0, "employee", str(test_store_id),
    ) == before
    with db_session():
        assert db.session.query(OperatorAuditLog).count() == n0


# ── The rule itself ──


def test_rank_helpers():
    from api.Core.Permissions.ranks import (
        actor_rank_role, assignable_roles, can_assign_role, can_manage,
        grants_beyond_ceiling, matrix_grants,
    )
    admin = {"sub": "7", "role": "admin", "store_id": 1}
    # A token minted before the owner role went away still carries an
    # owner_id claim: it ranks as the admin it says it is, no higher.
    old_owner_switch = {"sub": "9", "role": "admin", "owner_id": 9, "store_id": 1}
    employee = {"sub": "3", "role": "employee", "store_id": 1}

    assert actor_rank_role(old_owner_switch) == "admin"
    assert actor_rank_role(admin) == "admin"
    assert can_manage(admin, "superadmin") is False
    assert can_manage(admin, "admin") is True
    assert can_manage(old_owner_switch, "superadmin") is False
    assert can_manage(employee, "admin") is False
    assert can_manage(employee, "employee") is True
    assert can_manage(employee, "") is True  # a malformed row is cleanable
    assert assignable_roles(employee) == ["employee"]
    assert assignable_roles(admin) == ["admin", "employee"]
    assert can_assign_role(employee, "admin") is False
    assert can_assign_role(admin, "owner") is False
    assert can_assign_role(admin, "superadmin") is False
    # Any write implies read before the ceiling is checked.
    assert matrix_grants({"transfers": {"update": True}}) == {
        ("transfers", "update"), ("transfers", "read"),
    }
    assert grants_beyond_ceiling(admin, 1, {("transfers", "delete")}) == []


# ── Bug hunt 2026-10-13: the Employees hub and saved roles ──
#
# The hub's HR record carries the login's identifier: linking a
# record to the admin's login and then PATCHing the record's email
# rewrote the admin's username, so an employee with the Team
# permission could take the admin's sign-in over. Saved roles own
# their members' overlays, so editing a role an admin wears
# rewrote the admin's access.


def _admin_username(admin_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, admin_id)
        return u.username, u.email


def test_employee_cannot_link_or_reidentify_an_admin_login(
    client, test_store_id, test_admin_id,
):
    admin_tok = login_admin(client, test_store_id)
    # An admin's own HR record, linked to the admin login (legit).
    r = client.post(
        "/api/v2/admin/employees", headers=_h(admin_tok),
        json={"name": "Store Admin", "user_id": test_admin_id},
    )
    assert r.status_code == 201, r.text
    admin_rec = r.get_json()["id"]
    before = _admin_username(test_admin_id)

    restore = _give_employee_team_rights(test_store_id, create=True)
    try:
        buddy = _mk_user(test_store_id, "hub.buddy@test.com")
        _mk_user(test_store_id, "hub.emp@test.com")
        tok = login_employee(
            client, test_store_id, "hub.emp@test.com", password="pw12345678",
        )

        # Deny: create a record pointing at the admin's login.
        r = client.post(
            "/api/v2/admin/employees", headers=_h(tok),
            json={"name": "Boss record", "user_id": test_admin_id},
        )
        assert r.status_code == 403, r.text
        # Deny: move the admin's sign-in through their HR record.
        for body in ({"email": "attacker@evil.com"},
                     {"phone": "+1 305 555 0100"}):
            r = client.patch(
                f"/api/v2/admin/employees/{admin_rec}", headers=_h(tok),
                json=body,
            )
            assert r.status_code == 403, (body, r.text)
        assert _admin_username(test_admin_id) == before
        # Deny: unlink the admin, or relink their record elsewhere.
        r = client.delete(
            f"/api/v2/admin/employees/{admin_rec}/link", headers=_h(tok),
        )
        assert r.status_code == 403, r.text
        r = client.post(
            f"/api/v2/admin/employees/{admin_rec}/link", headers=_h(tok),
            json={"user_id": buddy},
        )
        assert r.status_code == 403, r.text
        # Deny: link a fresh record to the admin's login.
        r = client.post(
            "/api/v2/admin/employees", headers=_h(tok),
            json={"name": "Plain record"},
        )
        assert r.status_code == 201, r.text
        plain = r.get_json()["id"]
        r = client.post(
            f"/api/v2/admin/employees/{plain}/link", headers=_h(tok),
            json={"user_id": test_admin_id},
        )
        assert r.status_code == 403, r.text

        # Grant: the same moves on a colleague at their own rank.
        r = client.post(
            f"/api/v2/admin/employees/{plain}/link", headers=_h(tok),
            json={"user_id": buddy},
        )
        assert r.status_code == 200, r.text
        r = client.patch(
            f"/api/v2/admin/employees/{plain}", headers=_h(tok),
            json={"email": "hub.buddy2@test.com"},
        )
        assert r.status_code == 200, r.text
        r = client.delete(
            f"/api/v2/admin/employees/{plain}/link", headers=_h(tok),
        )
        assert r.status_code == 200, r.text
        r = client.post(
            "/api/v2/admin/employees", headers=_h(tok),
            json={"name": "Buddy record", "user_id": buddy},
        )
        assert r.status_code == 201, r.text
        # HR-only fields on the admin's record do not touch a login.
        r = client.patch(
            f"/api/v2/admin/employees/{admin_rec}", headers=_h(tok),
            json={"hired_on": "2026-01-05"},
        )
        assert r.status_code == 200, r.text
        # The name and address are the login's too (one set of
        # fields, owner 2026-12-09): out of reach like the email.
        for body in ({"address_line1": "1 Main St"}, {"name": "Renamed"}):
            r = client.patch(
                f"/api/v2/admin/employees/{admin_rec}", headers=_h(tok),
                json=body,
            )
            assert r.status_code == 403, (body, r.text)
    finally:
        restore()

    # The admin still re-identifies their own record's login.
    r = client.patch(
        f"/api/v2/admin/employees/{admin_rec}", headers=_h(admin_tok),
        json={"email": "admin.moved@test.com"},
    )
    assert r.status_code == 200, r.text
    assert _admin_username(test_admin_id)[0] == "admin.moved@test.com"


def test_employee_cannot_edit_or_delete_a_role_an_admin_wears(
    client, test_store_id,
):
    from api.Core.Permissions import permissions_for
    admin_tok = login_admin(client, test_store_id)
    admin2 = _mk_user(test_store_id, "role.admin2@test.com", role="admin")
    r = client.post(
        "/api/v2/admin/roles", headers=_h(admin_tok),
        json={"name": "Mgr", "matrix": _admin_boxes(test_store_id)},
    )
    assert r.status_code == 201, r.text
    rid = r.get_json()["id"]
    r = client.put(
        f"/api/v2/admin/users/{admin2}/role", headers=_h(admin_tok),
        json={"role_id": rid},
    )
    assert r.status_code == 200, r.text
    # A role only employees wear, for the grant case.
    r = client.post(
        "/api/v2/admin/roles", headers=_h(admin_tok),
        json={"name": "Floor", "matrix": {"time_clock": {"read": True}}},
    )
    floor = r.get_json()["id"]
    emp = _mk_user(test_store_id, "role.floor@test.com")
    r = client.put(
        f"/api/v2/admin/users/{emp}/role", headers=_h(admin_tok),
        json={"role_id": floor},
    )
    assert r.status_code == 200, r.text
    perms_before = sorted(
        permissions_for("admin", store_id=test_store_id, user_id=admin2)
    )

    restore = _give_employee_team_rights(test_store_id)
    try:
        _mk_user(test_store_id, "role.emp@test.com")
        tok = login_employee(
            client, test_store_id, "role.emp@test.com", password="pw12345678",
        )
        empty = {k: {a: False for a in v} for k, v in _all_on().items()}
        r = client.put(
            f"/api/v2/admin/roles/{rid}", headers=_h(tok),
            json={"matrix": empty},
        )
        assert r.status_code == 403, r.text
        r = client.put(
            f"/api/v2/admin/roles/{rid}", headers=_h(tok),
            json={"name": "Renamed"},
        )
        assert r.status_code == 403, r.text
        r = client.delete(f"/api/v2/admin/roles/{rid}", headers=_h(tok))
        assert r.status_code == 403, r.text
        assert sorted(
            permissions_for("admin", store_id=test_store_id, user_id=admin2)
        ) == perms_before
        # Unknown role is still a 404, not a 403.
        r = client.put(
            "/api/v2/admin/roles/999999", headers=_h(tok),
            json={"name": "x"},
        )
        assert r.status_code == 404, r.text

        # Grant: a role only employees wear stays editable.
        r = client.put(
            f"/api/v2/admin/roles/{floor}", headers=_h(tok),
            json={"name": "Floor staff"},
        )
        assert r.status_code == 200, r.text
    finally:
        restore()

    # The admin still edits the admin-worn role, and deletes it once
    # nobody has it any more (a role in use is never deleted).
    r = client.put(
        f"/api/v2/admin/roles/{rid}", headers=_h(admin_tok),
        json={"name": "Managers"},
    )
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/v2/admin/roles/{rid}", headers=_h(admin_tok))
    assert r.status_code == 409, r.text
    r = client.put(
        f"/api/v2/admin/users/{admin2}/role", headers=_h(admin_tok),
        json={"role_id": None},
    )
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/v2/admin/roles/{rid}", headers=_h(admin_tok))
    assert r.status_code == 200, r.text
