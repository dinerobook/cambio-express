"""Employee and Accountant are ordinary store roles (owner, 2026-12-08).

The owner: "superadmin aur admin ko chor k sare role CRUD ho sakte ha"
and "jis ki permission duga woo dikhega bhale uska k role ka naam kuch
bhi ho". Pinned here:

* the one-time move: every store gets an Employee and an Accountant
  role; employees who followed the Employee row and every accountant
  login move into them with exactly the access they had; custom
  access is left alone; it runs once; a clashing name never puts
  anyone into a role that gives something else;
* a new store starts with both roles;
* a new non-Admin login needs a role (or its own grid);
* made an Admin, a person's old role and grid go;
* an employee given Users manages only people within their own boxes
  (the box form of the old accountant rule);
* a non-Admin login's sign-in links its other logins (how accountants
  switch stores), whatever role it holds.
"""
from __future__ import annotations

from api.Core.Permissions import resolve_user_grants
from tests._app import db, db_session

PW = "pass-roles-1!"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _store(slug: str) -> int:
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=slug.title(), slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return int(s.id)


def _user(store_id: int, username: str, role: str, pw: str = PW) -> int:
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, email=username,
                 full_name=username, role=role, is_active=True)
        u.set_password(pw)
        db.session.add(u)
        db.session.commit()
        return int(u.id)


def _forget_marker() -> None:
    from api.Modules.Admin.Services.starter_roles import MARKER
    from api.Modules.Superadmin.Models import PlatformSetting
    with db_session():
        db.session.query(PlatformSetting).filter_by(key=MARKER).delete()
        db.session.commit()


def _move() -> bool:
    from api.Modules.Admin.Services.starter_roles import move_people_into_roles
    with db_session():
        return move_people_into_roles(db.session)


def _roles(store_id: int) -> dict[str, set[tuple[str, str]]]:
    from api.Modules.Tenancy.Models import StoreRole
    with db_session():
        return {
            r.name: {(p.resource, p.action) for p in r.permissions}
            for r in db.session.query(StoreRole).filter_by(store_id=store_id)
        }


def _row(uid: int):
    from api.Modules.Tenancy.Models import StoreRole, User
    with db_session():
        u = db.session.get(User, uid)
        name = None
        if u.store_role_id is not None:
            name = db.session.get(StoreRole, u.store_role_id).name
        return u.role, name


# ── the one-time move ───────────────────────────────────────


def test_the_move_keeps_everyone_where_they_were():
    from api.Core.Permissions import FIXED_ROLE_GRANTS, set_user_permissions
    sid = _store("roles-move")
    plain = _user(sid, "plain@roles.test", "employee")
    custom = _user(sid, "custom@roles.test", "employee")
    acct = _user(sid, "cpa@roles.test", "accountant")
    admin = _user(sid, "boss@roles.test", "admin")
    set_user_permissions(sid, custom, {"transfers": {"read": True}})
    before = {
        plain: resolve_user_grants(plain, "employee", sid),
        custom: resolve_user_grants(custom, "employee", sid),
        acct: resolve_user_grants(acct, "accountant", sid),
        admin: resolve_user_grants(admin, "admin", sid),
    }
    _forget_marker()
    assert _move() is True

    roles = _roles(sid)
    assert roles["Accountant"] == set(FIXED_ROLE_GRANTS["accountant"])
    assert roles["Employee"] == before[plain]
    assert _row(plain) == ("employee", "Employee")
    assert _row(custom) == ("employee", None)
    assert _row(acct) == ("employee", "Accountant")
    assert _row(admin) == ("admin", None)
    # Nobody can do more or less than before.
    assert resolve_user_grants(plain, "employee", sid) == before[plain]
    assert resolve_user_grants(custom, "employee", sid) == before[custom]
    assert resolve_user_grants(acct, "employee", sid) == before[acct]
    assert resolve_user_grants(admin, "admin", sid) == before[admin]


def test_the_move_runs_once():
    sid = _store("roles-once")
    _forget_marker()
    assert _move() is True
    later = _user(sid, "later@roles.test", "accountant")
    assert _move() is False
    assert _row(later) == ("accountant", None)


def test_a_clashing_name_never_changes_anyone():
    from api.Modules.Admin.Services.roles import create_role
    sid = _store("roles-clash")
    with db_session():
        # The store already has an "Employee" role that gives only the
        # time clock: the move must not put plain employees in it.
        create_role(db.session, sid, name="Employee", created_by=None,
                    matrix={"time_clock": {"create": True, "read": True}})
        db.session.commit()
    plain = _user(sid, "clash@roles.test", "employee")
    before = resolve_user_grants(plain, "employee", sid)
    _forget_marker()
    _move()
    assert _row(plain) == ("employee", "Employee (standard)")
    assert resolve_user_grants(plain, "employee", sid) == before


# ── new stores, new logins ──────────────────────────────────


def test_a_new_store_starts_with_both_roles(client):
    resp = client.post("/api/v2/auth/signup", json={
        "store_name": "Fresh Roles Mart", "full_name": "Fresh Owner",
        "email": "fresh-roles@x.test", "password": "fresh-pass-12345!",
        "phone": "+1-555-7788",
    })
    assert resp.status_code == 201, resp.text
    from api.Modules.Tenancy.Models import Store
    with db_session():
        sid = db.session.query(Store.id).filter_by(email="fresh-roles@x.test").scalar()
    assert {"Employee", "Accountant"} <= set(_roles(int(sid)))


def test_a_new_login_that_is_not_an_admin_needs_a_role(client, test_store_id):
    from tests.conftest import login_admin
    h = _h(login_admin(client, test_store_id))
    body = {"full_name": "No Role", "email": "norole@roles.test",
            "password": "norole-pass-123!", "role": "employee"}
    # Sent with no role, a new login gets the store's Employee role; a
    # store that deleted it must choose.
    from api.Modules.Tenancy.Models import StoreRole
    with db_session():
        db.session.query(StoreRole).filter_by(
            store_id=test_store_id, name="Employee").delete()
        db.session.commit()
    resp = client.post("/api/v2/admin/users", headers=h, json=body)
    assert resp.status_code == 422
    assert resp.get_json()["detail"]["field_errors"]["role"] == "Choose a role."
    # Accountant is a role now, never an account type.
    resp = client.post("/api/v2/admin/users", headers=h,
                       json={**body, "role": "accountant"})
    assert resp.status_code == 422
    from api.Modules.Admin.Services.starter_roles import seed_starter_roles
    with db_session():
        emp_role, acc_role = seed_starter_roles(db.session, test_store_id)
        db.session.commit()
        acc_id = int(acc_role.id)
    resp = client.post("/api/v2/admin/users", headers=h,
                       json={**body, "store_role_id": acc_id})
    assert resp.status_code == 201, resp.text
    uid = resp.get_json()["id"]
    assert _row(uid) == ("employee", "Accountant")
    assert resolve_user_grants(uid, "employee", test_store_id) == {
        ("reports", "read"), ("monthly", "read"), ("retail_pl", "read"),
        ("expenses", "read"),
    }


def test_made_an_admin_their_old_role_and_grid_go(client, test_store_id):
    from api.Core.Permissions import user_has_custom_permissions
    from api.Modules.Admin.Services.roles import assign_role
    from api.Modules.Admin.Services.starter_roles import seed_starter_roles
    from api.Modules.Tenancy.Models import User
    from tests.conftest import login_admin
    uid = _user(test_store_id, "promote@roles.test", "employee")
    with db_session():
        _emp, acc = seed_starter_roles(db.session, test_store_id)
        assign_role(db.session, test_store_id, db.session.get(User, uid), acc.id)
        db.session.commit()
    h = _h(login_admin(client, test_store_id))
    resp = client.patch(f"/api/v2/admin/users/{uid}", headers=h, json={"role": "admin"})
    assert resp.status_code == 200, resp.text
    assert _row(uid) == ("admin", None)
    assert not user_has_custom_permissions(uid, test_store_id)


# ── the rank rule, by box ───────────────────────────────────


def test_users_edit_reaches_only_people_within_your_own_boxes(client, test_store_id):
    from api.Core.Permissions import set_user_permissions
    from tests.conftest import make_employee_client
    # A bookkeeper (Reports) and a manager with Users but no Reports.
    keeper = _user(test_store_id, "keeper@roles.test", "employee")
    set_user_permissions(test_store_id, keeper, {"reports": {"read": True}})
    plain = _user(test_store_id, "plainreach@roles.test", "employee")
    set_user_permissions(test_store_id, plain, {"time_clock": {"read": True}})
    mgr, tok = make_employee_client(
        test_store_id, username_suffix="reach_mgr",
        permissions={
            "users": {"create": True, "read": True, "update": True},
            "time_clock": {"read": True},
        },
    )
    h = _h(tok)
    refused = mgr.patch(f"/api/v2/admin/users/{keeper}", headers=h,
                      json={"password": "taken-over-123!"})
    assert refused.status_code == 403
    assert "permissions you don't have" in refused.text
    ok = mgr.patch(f"/api/v2/admin/users/{plain}", headers=h,
                 json={"full_name": "Plain Renamed"})
    assert ok.status_code == 200, ok.text


# ── linked logins, whatever the role ────────────────────────


def test_a_non_admin_sign_in_links_its_logins_at_other_stores(client):
    a = _store("roles-link-a")
    b = _store("roles-link-b")
    name = "linked@roles.test"
    _user(a, name, "employee")
    _user(b, name, "employee")
    resp = client.post("/api/v2/auth/login", json={
        "username": name, "password": PW, "store_id": a,
    })
    assert resp.status_code == 200, resp.text
    token = resp.get_json()["access_token"]
    stores = client.get("/api/v2/auth/my-stores", headers=_h(token)).get_json()["stores"]
    assert {s["store_id"] for s in stores} == {a, b}
    moved = client.post("/api/v2/auth/switch-store", headers=_h(token),
                        json={"store_id": b})
    assert moved.status_code == 200, moved.text
    assert moved.get_json()["store_id"] == b
    # A different password links nothing.
    c = _store("roles-link-c")
    _user(c, name, "employee", pw="another-pass-99!")
    stores = client.get(
        "/api/v2/auth/my-stores", headers=_h(moved.get_json()["access_token"]),
    ).get_json()["stores"]
    assert c not in {s["store_id"] for s in stores}
