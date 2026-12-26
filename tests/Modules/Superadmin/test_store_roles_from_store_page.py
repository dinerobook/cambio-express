"""A store's saved roles, made and given from the superadmin store page
(owner, 2026-12-08: "role jo banegay woo store ka jo page ha us mein
banegay").

What is pinned (``api/Modules/Superadmin/Controllers`` section "A
store's roles, from its page"):

* every route needs a signed-in platform caller holding
  ``sa_store_permissions`` (read to list, update to change); a store
  Admin and a staff login without the area are refused;
* a role holds only the store Admin's boxes, which follow the store's
  modules: a box of a module that is off is a 403 and nothing is made;
  a box the role already had stays on an edit;
* an edit rewrites every member's access and ends their sessions; a
  role still given to someone is not deleted (409 naming them);
* only an Employee whose own store is this one is given a role (422 for
  an Admin or Accountant, 404 for another store's or a deleted login);
  the person's access follows the role and their sessions end;
* every write leaves its superadmin audit row; the store drill's team
  row names the role.
"""
import pytest

from api.Core.Clock import utc_now
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin

SA = "/api/v2/superadmin"
PW = "pw12345678"
STAFF_PW = "staffpass123!"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


def _roles_url(store_id):
    return f"{SA}/stores/{store_id}/roles"


def _assign_url(store_id, user_id):
    return f"{SA}/stores/{store_id}/users/{user_id}/role"


def _user(store_id, username, role="employee"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, full_name=username,
                 email=username, role=role, is_active=True)
        u.set_password(PW)
        db.session.add(u)
        db.session.commit()
        return u.id


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _make_role(client, headers, store_id, name="Teller", matrix=None):
    resp = client.post(_roles_url(store_id), headers=headers, json={
        "name": name, "matrix": matrix or {"transfers": {"read": True}},
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _audit(action, store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    with db_session():
        return [
            r.details for r in db.session.query(SuperadminAuditLog)
            .filter_by(action=action, target_id=str(store_id)).all()
        ]


def _role_count(store_id):
    """The store's roles besides the Employee and Accountant every
    store starts with (Admin Services/starter_roles.py)."""
    from api.Modules.Tenancy.Models import StoreRole
    with db_session():
        return db.session.query(StoreRole).filter(
            StoreRole.store_id == store_id,
            StoreRole.name.notin_(("Employee", "Accountant")),
        ).count()


def _live_refresh_rows(user_id):
    from api.Modules.Auth.Models import RefreshToken
    with db_session():
        return (
            db.session.query(RefreshToken)
            .filter(RefreshToken.user_id == user_id,
                    RefreshToken.revoked_at.is_(None))
            .count()
        )


def _store_role_id(user_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.get(User, user_id).store_role_id


def _grants(user_id, store_id):
    from api.Core.Permissions import resolve_user_grants
    return resolve_user_grants(user_id, "employee", store_id)


def _staff(client, sa_headers, name, grants):
    """A staff login holding ``grants``; returns its headers."""
    role = client.post(f"{SA}/staff-roles", headers=sa_headers,
                       json={"name": name, "grants": grants})
    assert role.status_code == 201, role.text
    email = f"{name.lower().replace(' ', '')}@staff.test"
    made = client.post(f"{SA}/staff", headers=sa_headers, json={
        "full_name": name, "email": email, "password": STAFF_PW,
        "role_id": role.json()["role"]["id"],
    })
    assert made.status_code == 201, made.text
    resp = client.post("/api/v2/auth/login", json={
        "username": email, "password": STAFF_PW, "store_id": None,
    })
    assert resp.status_code == 200, resp.text
    return _h(resp.json()["access_token"])


def _module(client, sa_headers, store_id, key, enabled):
    """Turn one of the store's modules on or off through the real
    superadmin override route (the flag's registry row first)."""
    from api.Modules.Billing.Models import FeatureFlag
    with db_session():
        if db.session.query(FeatureFlag).filter_by(key=key).first() is None:
            db.session.add(FeatureFlag(key=key, label=key,
                                       enabled_by_default=True))
            db.session.commit()
    resp = client.put(f"/api/v2/feature-flags/{key}/stores/{store_id}",
                      headers=sa_headers, json={"enabled": enabled})
    assert resp.status_code == 200, resp.text


# ── Who may call ───────────────────────────────────────────────


def _every_route(store_id, user_id, role_id):
    return [
        ("get", _roles_url(store_id), None),
        ("post", _roles_url(store_id),
         {"name": "X", "matrix": {"transfers": {"read": True}}}),
        ("put", f"{_roles_url(store_id)}/{role_id}", {"name": "Y"}),
        ("delete", f"{_roles_url(store_id)}/{role_id}", None),
        ("put", _assign_url(store_id, user_id), {"role_id": role_id}),
        ("post", f"{_roles_url(store_id)}/{role_id}/unassign", None),
        ("delete", f"{SA}/stores/{store_id}/users/{user_id}", None),
    ]


def _call(client, method, url, headers, body):
    kwargs = {"headers": headers} if headers else {}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(url, **kwargs)


def test_a_stranger_is_401(client, sa, test_store_id):
    uid = _user(test_store_id, "anon.emp@test.com")
    rid = _make_role(client, sa, test_store_id)
    from tests.conftest import _starlette_client
    _starlette_client.cookies.clear()
    for method, url, body in _every_route(test_store_id, uid, rid):
        assert _call(client, method, url, None, body).status_code == 401, url
    assert _role_count(test_store_id) == 1
    assert _store_role_id(uid) is None


def test_a_store_admin_is_403(client, sa, test_store_id):
    uid = _user(test_store_id, "admin.emp@test.com")
    rid = _make_role(client, sa, test_store_id)
    admin = _h(login_admin(client, test_store_id))
    for method, url, body in _every_route(test_store_id, uid, rid):
        assert _call(client, method, url, admin, body).status_code == 403, url
    assert _role_count(test_store_id) == 1
    assert _store_role_id(uid) is None


def test_staff_without_the_area_is_403(client, sa, test_store_id):
    uid = _user(test_store_id, "nostaff.emp@test.com")
    rid = _make_role(client, sa, test_store_id)
    staff = _staff(client, sa, "Stores only", ["sa_stores.read"])
    for method, url, body in _every_route(test_store_id, uid, rid):
        assert _call(client, method, url, staff, body).status_code == 403, url
    assert _role_count(test_store_id) == 1


def test_staff_with_read_lists_but_does_not_change(client, sa, test_store_id):
    uid = _user(test_store_id, "readstaff.emp@test.com")
    rid = _make_role(client, sa, test_store_id)
    staff = _staff(client, sa, "Perm reader", ["sa_store_permissions.read"])
    listed = client.get(_roles_url(test_store_id), headers=staff)
    assert listed.status_code == 200, listed.text
    assert [r["name"] for r in listed.json()["roles"]] == ["Accountant", "Employee", "Teller"]
    for method, url, body in _every_route(test_store_id, uid, rid)[1:]:
        assert _call(client, method, url, staff, body).status_code == 403, url
    assert _role_count(test_store_id) == 1
    assert _store_role_id(uid) is None


def test_staff_with_update_makes_a_role(client, sa, test_store_id):
    staff = _staff(client, sa, "Perm editor", [
        "sa_store_permissions.read", "sa_store_permissions.update",
    ])
    _make_role(client, staff, test_store_id, name="By staff")
    assert len(_audit("create_store_role", test_store_id)) == 1


# ── Make, list, edit, delete ───────────────────────────────────


def test_create_and_list(client, sa, test_store_id):
    empty = client.get(_roles_url(test_store_id), headers=sa).json()
    # Every store starts with its Employee and Accountant roles.
    assert [r["name"] for r in empty["roles"]] == ["Accountant", "Employee"]
    assert "transfers.read" in empty["admin_grants"]
    assert "purchases.read" not in empty["admin_grants"]
    assert "transfers" in empty["resources"] and "read" in empty["actions"]

    made = client.post(_roles_url(test_store_id), headers=sa, json={
        "name": "  Teller  ",
        "matrix": {"transfers": {"read": True, "create": True}},
    })
    assert made.status_code == 201, made.text
    row = made.json()
    assert row["name"] == "Teller" and row["member_count"] == 0
    assert row["matrix"]["transfers"] == {
        "create": True, "read": True, "update": False, "delete": False,
    }
    assert row["matrix"]["customers"]["read"] is False

    listed = client.get(_roles_url(test_store_id), headers=sa).json()["roles"]
    assert (row["id"], "Teller") in [(r["id"], r["name"]) for r in listed]
    details = _audit("create_store_role", test_store_id)
    assert len(details) == 1 and "Teller" in details[0]


def test_bad_bodies_are_422_and_make_nothing(client, sa, test_store_id):
    url = _roles_url(test_store_id)
    _make_role(client, sa, test_store_id, name="Teller")
    for body in (
        {"name": "", "matrix": {}},
        {"name": "X"},
        {"name": "X", "matrix": "nope"},
        {"name": "X", "matrix": {"transfers": {"read": "yes"}}},
        {"name": "X", "matrix": {"nope": {"read": True}}},
        {"name": "X", "matrix": {"transfers": {"nuke": True}}},
        {"name": "X", "matrix": {}, "extra": 1},
        {"name": "Teller", "matrix": {"transfers": {"read": True}}},  # taken
    ):
        resp = client.post(url, headers=sa, json=body)
        assert resp.status_code == 422, (body, resp.status_code, resp.text)
    assert _role_count(test_store_id) == 1
    assert len(_audit("create_store_role", test_store_id)) == 1


def test_an_unknown_store_or_role_is_404(client, sa, test_store_id):
    uid = _user(test_store_id, "nf.emp@test.com")
    assert client.get(_roles_url(999999), headers=sa).status_code == 404
    assert client.post(_roles_url(999999), headers=sa, json={
        "name": "X", "matrix": {"transfers": {"read": True}},
    }).status_code == 404
    url = f"{_roles_url(test_store_id)}/999999"
    assert client.put(url, headers=sa, json={"name": "Y"}).status_code == 404
    assert client.put(url, headers=sa, json={
        "matrix": {"transfers": {"read": True}},
    }).status_code == 404
    assert client.delete(url, headers=sa).status_code == 404
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": 999999}).status_code == 404
    # A role of another store is not this store's.
    other = _store("roles-other")
    theirs = _make_role(client, sa, other, name="Theirs")
    assert client.put(f"{_roles_url(test_store_id)}/{theirs}", headers=sa,
                      json={"name": "Mine"}).status_code == 404
    assert client.delete(f"{_roles_url(test_store_id)}/{theirs}",
                         headers=sa).status_code == 404
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": theirs}).status_code == 404
    assert _store_role_id(uid) is None
    assert _audit("update_store_role", test_store_id) == []
    assert _audit("delete_store_role", test_store_id) == []
    assert _audit("assign_store_role", test_store_id) == []


def test_rename_only_reaches_nobody(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id)
    uid = _user(test_store_id, "rename.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    login_employee(client, test_store_id, "rename.emp@test.com", PW)
    assert _live_refresh_rows(uid) == 1
    resp = client.put(f"{_roles_url(test_store_id)}/{rid}", headers=sa,
                      json={"name": "Senior teller"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Senior teller"
    assert body["affected_members"] == []
    assert body["member_count"] == 1
    assert _live_refresh_rows(uid) == 1
    details = _audit("update_store_role", test_store_id)
    assert len(details) == 1 and "name only" in details[0]


def test_an_edit_reaches_every_member_and_signs_them_out(
    client, sa, test_store_id,
):
    rid = _make_role(client, sa, test_store_id,
                     matrix={"transfers": {"read": True}})
    uid = _user(test_store_id, "edit.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    login_employee(client, test_store_id, "edit.emp@test.com", PW)
    assert _live_refresh_rows(uid) == 1
    assert ("customers", "read") not in _grants(uid, test_store_id)

    resp = client.put(f"{_roles_url(test_store_id)}/{rid}", headers=sa, json={
        "matrix": {"transfers": {"read": True}, "customers": {"read": True}},
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["affected_members"] == [
        {"id": uid, "name": "edit.emp@test.com"},
    ]
    assert body["matrix"]["customers"]["read"] is True
    grants = _grants(uid, test_store_id)
    assert ("customers", "read") in grants
    assert ("transfers", "read") in grants
    assert _live_refresh_rows(uid) == 0
    details = _audit("update_store_role", test_store_id)
    assert len(details) == 1 and "edit.emp@test.com" in details[0]


# ── Only the store Admin's boxes ───────────────────────────────


def test_a_box_of_a_module_that_is_off_is_403(client, sa, test_store_id):
    # The test store's Admin has no Purchases (Retail is off there).
    resp = client.post(_roles_url(test_store_id), headers=sa, json={
        "name": "Lotto", "matrix": {"purchases": {"read": True}},
    })
    assert resp.status_code == 403, resp.text
    assert "purchases.read" in resp.json()["detail"]

    # Switching MSB off takes Transfers out of what a role may hold.
    _make_role(client, sa, test_store_id, name="Before")
    _module(client, sa, test_store_id, "module_money_services", False)
    listed = client.get(_roles_url(test_store_id), headers=sa).json()
    assert "transfers.read" not in listed["admin_grants"]
    resp = client.post(_roles_url(test_store_id), headers=sa, json={
        "name": "After", "matrix": {"transfers": {"read": True}},
    })
    assert resp.status_code == 403, resp.text
    assert "transfers.read" in resp.json()["detail"]
    assert _role_count(test_store_id) == 1
    assert len(_audit("create_store_role", test_store_id)) == 1

    # And on again: the box can be given.
    _module(client, sa, test_store_id, "module_money_services", True)
    _make_role(client, sa, test_store_id, name="After")


def test_an_edit_keeps_a_box_the_role_already_had(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id, name="Old teller",
                     matrix={"transfers": {"read": True}})
    _module(client, sa, test_store_id, "module_money_services", False)
    url = f"{_roles_url(test_store_id)}/{rid}"
    kept = client.put(url, headers=sa, json={"matrix": {
        "transfers": {"read": True}, "reports": {"read": True},
    }})
    assert kept.status_code == 200, kept.text
    assert kept.json()["matrix"]["transfers"]["read"] is True
    widened = client.put(url, headers=sa, json={"matrix": {
        "transfers": {"read": True, "create": True},
    }})
    assert widened.status_code == 403, widened.text
    assert "transfers.create" in widened.json()["detail"]
    after = client.get(_roles_url(test_store_id), headers=sa).json()["roles"][0]
    assert after["matrix"]["transfers"]["create"] is False
    assert after["matrix"]["reports"]["read"] is True
    assert len(_audit("update_store_role", test_store_id)) == 1


# ── Delete ─────────────────────────────────────────────────────


def test_a_role_in_use_is_409_and_a_free_one_goes(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id)
    uid = _user(test_store_id, "holder.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    url = f"{_roles_url(test_store_id)}/{rid}"
    busy = client.delete(url, headers=sa)
    assert busy.status_code == 409, busy.text
    assert "holder.emp@test.com" in busy.json()["detail"]
    assert _role_count(test_store_id) == 1
    assert _audit("delete_store_role", test_store_id) == []

    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": None}).status_code == 200
    gone = client.delete(url, headers=sa)
    assert gone.status_code == 200, gone.text
    assert gone.json() == {"deleted": "Teller"}
    assert _role_count(test_store_id) == 0
    details = _audit("delete_store_role", test_store_id)
    assert len(details) == 1 and "Teller" in details[0]


# ── Giving a role ──────────────────────────────────────────────


def test_giving_a_role_sets_access_and_signs_out(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id, name="Desk",
                     matrix={"customers": {"read": True}})
    uid = _user(test_store_id, "give.emp@test.com")
    before = login_employee(client, test_store_id, "give.emp@test.com", PW)
    assert ("transfers", "read") in _grants(uid, test_store_id)
    assert _live_refresh_rows(uid) == 1

    resp = client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "user_id": uid, "store_role_id": rid, "store_role_name": "Desk",
    }
    assert _store_role_id(uid) == rid
    grants = _grants(uid, test_store_id)
    assert ("customers", "read") in grants
    assert ("transfers", "read") not in grants
    assert _live_refresh_rows(uid) == 0
    details = _audit("assign_store_role", test_store_id)
    assert len(details) == 1 and "Desk" in details[0]

    # Signed in again, the person carries the role's access.
    from tests.conftest import _starlette_client
    _starlette_client.cookies.clear()
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(before)).status_code == 401
    after = login_employee(client, test_store_id, "give.emp@test.com", PW)
    perms = client.get("/api/v2/auth/session-status",
                       headers=_h(after)).json()["permissions"]
    assert "customers.read" in perms
    assert "transfers.read" not in perms
    assert client.get(f"/api/v2/transfers?store_ids={test_store_id}",
                      headers=_h(after)).status_code == 403


def test_taking_a_role_away_keeps_the_access(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id, name="Desk",
                     matrix={"customers": {"read": True}})
    uid = _user(test_store_id, "untake.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    login_employee(client, test_store_id, "untake.emp@test.com", PW)
    resp = client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": None})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "user_id": uid, "store_role_id": None, "store_role_name": None,
    }
    assert _store_role_id(uid) is None
    grants = _grants(uid, test_store_id)
    assert ("customers", "read") in grants
    assert ("transfers", "read") not in grants
    assert _live_refresh_rows(uid) == 0
    assert len(_audit("assign_store_role", test_store_id)) == 2


def test_only_an_employee_gets_a_role(client, sa, test_store_id, test_admin_id):
    rid = _make_role(client, sa, test_store_id)
    accountant = _user(test_store_id, "acct@test.com", role="accountant")
    for uid in (test_admin_id, accountant):
        resp = client.put(_assign_url(test_store_id, uid), headers=sa,
                          json={"role_id": rid})
        assert resp.status_code == 422, resp.text
        assert resp.json()["detail"] == "Only an Employee can be given a role."
        assert _store_role_id(uid) is None
    assert _audit("assign_store_role", test_store_id) == []


def test_another_stores_or_a_deleted_login_is_404(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import User
    rid = _make_role(client, sa, test_store_id)
    other = _store("roles-elsewhere")
    theirs = _user(other, "elsewhere.emp@test.com")
    gone = _user(test_store_id, "gone.emp@test.com")
    with db_session():
        db.session.get(User, gone).deleted_at = utc_now()
        db.session.commit()
    for uid in (theirs, gone, 999999):
        resp = client.put(_assign_url(test_store_id, uid), headers=sa,
                          json={"role_id": rid})
        assert resp.status_code == 404, (uid, resp.text)
    assert _store_role_id(theirs) is None
    assert _store_role_id(gone) is None
    # The other store's employee through its own store, with this
    # store's role: the role is not that store's.
    assert client.put(_assign_url(other, theirs), headers=sa,
                      json={"role_id": rid}).status_code == 404
    assert _audit("assign_store_role", test_store_id) == []
    assert _audit("assign_store_role", other) == []


def test_a_bad_assign_body_is_422(client, sa, test_store_id):
    uid = _user(test_store_id, "badbody.emp@test.com")
    for body in ({"role_id": "abc"}, {"role_id": 0}, {"role_id": 1, "x": 1}):
        resp = client.put(_assign_url(test_store_id, uid), headers=sa, json=body)
        assert resp.status_code == 422, (body, resp.text)


# ── The store page shows it ────────────────────────────────────


def test_the_drill_team_row_names_the_role(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id, name="Cashier")
    uid = _user(test_store_id, "drill.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    team = client.get(f"{SA}/stores/{test_store_id}/drill",
                      headers=sa).json()["team"]
    by_id = {u["id"]: u for u in team}
    assert by_id[uid]["store_role_id"] == rid
    assert by_id[uid]["store_role_name"] == "Cashier"
    admin_row = next(u for u in team if u["role"] == "admin")
    assert admin_row["store_role_id"] is None
    assert admin_row["store_role_name"] is None


def test_a_role_the_store_gave_its_admin_can_be_taken_off(
    client, sa, test_store_id, test_admin_id,
):
    """The store side may put its Admin in a role; the store page can
    still take it off (null), so it never blocks deleting the role."""
    rid = _make_role(client, sa, test_store_id)
    from api.Modules.Tenancy.Models import User
    with db_session():
        db.session.get(User, test_admin_id).store_role_id = rid
        db.session.commit()
    assert client.delete(f"{_roles_url(test_store_id)}/{rid}", headers=sa).status_code == 409
    resp = client.put(_assign_url(test_store_id, test_admin_id), headers=sa,
                      json={"role_id": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["store_role_id"] is None
    assert _store_role_id(test_admin_id) is None
    assert client.delete(f"{_roles_url(test_store_id)}/{rid}", headers=sa).status_code == 200


# ── Unassign a role from everyone; delete a store user ──────────
# (owner, 2026-12-08: "role delete karne se phele unassign karna phare
# aur role per unassign ka bhi ho aur user delete ka bhi ho ... agar
# direct user delete kare toh unassign ho jaye khud aur phir user
# delete ho jaye")


def _unassign_url(store_id, role_id):
    return f"{_roles_url(store_id)}/{role_id}/unassign"


def _delete_user_url(store_id, user_id):
    return f"{SA}/stores/{store_id}/users/{user_id}"


def test_unassign_takes_a_role_off_everyone_then_it_deletes(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id)
    a = _user(test_store_id, "un.a@test.com")
    b = _user(test_store_id, "un.b@test.com")
    for uid in (a, b):
        assert client.put(_assign_url(test_store_id, uid), headers=sa,
                          json={"role_id": rid}).status_code == 200
    before = _grants(a, test_store_id)
    assert client.delete(f"{_roles_url(test_store_id)}/{rid}", headers=sa).status_code == 409
    resp = client.post(_unassign_url(test_store_id, rid), headers=sa)
    assert resp.status_code == 200, resp.text
    assert {m["id"] for m in resp.json()["affected_members"]} == {a, b}
    assert _store_role_id(a) is None and _store_role_id(b) is None
    # Their access stays as it was.
    assert _grants(a, test_store_id) == before
    assert _audit("unassign_store_role", test_store_id)
    assert client.delete(f"{_roles_url(test_store_id)}/{rid}", headers=sa).status_code == 200


def test_unassign_is_guarded_and_scoped(client, sa, test_store_id):
    rid = _make_role(client, sa, test_store_id)
    other = _store("unassign-other")
    assert client.post(_unassign_url(other, rid), headers=sa).status_code == 404
    reader = _staff(client, sa, "Unassign Reader", ["sa_store_permissions.read"])
    assert client.post(_unassign_url(test_store_id, rid), headers=reader).status_code == 403


def test_deleting_a_user_takes_their_role_off_first(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import StoreMember, User
    rid = _make_role(client, sa, test_store_id)
    uid = _user(test_store_id, "gone.emp@test.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    other = _store("gone-elsewhere")
    with db_session():
        db.session.add(StoreMember(user_id=uid, store_id=other, role="employee"))
        db.session.commit()
    login = client.post("/api/v2/auth/login", json={
        "username": "gone.emp@test.com", "password": PW, "store_id": test_store_id,
    })
    assert login.status_code == 200
    resp = client.delete(_delete_user_url(test_store_id, uid), headers=sa)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"deleted": "gone.emp@test.com"}
    with db_session():
        u = db.session.get(User, uid)
        assert u.deleted_at is not None and not u.is_active
        assert u.store_role_id is None and u.email == ""
        assert u.username != "gone.emp@test.com"
        assert db.session.query(StoreMember).filter_by(user_id=uid).count() == 0
    assert _live_refresh_rows(uid) == 0
    # The sign-in name is free again, and the old login cannot sign in.
    again = client.post("/api/v2/auth/login", json={
        "username": "gone.emp@test.com", "password": PW, "store_id": test_store_id,
    })
    assert again.status_code in (401, 403)
    assert _audit("delete_store_user", test_store_id)
    # The role nobody has now deletes.
    assert client.delete(f"{_roles_url(test_store_id)}/{rid}", headers=sa).status_code == 200


def test_the_last_admin_is_never_deleted(client, sa, test_store_id, test_admin_id):
    resp = client.delete(_delete_user_url(test_store_id, test_admin_id), headers=sa)
    assert resp.status_code == 409, resp.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        assert db.session.get(User, test_admin_id).deleted_at is None
    # With a second Admin, the first can go.
    _user(test_store_id, "second.admin@test.com", role="admin")
    assert client.delete(_delete_user_url(test_store_id, test_admin_id), headers=sa).status_code == 200


def test_delete_user_is_guarded_and_scoped(client, sa, test_store_id):
    uid = _user(test_store_id, "guard.emp@test.com")
    other = _store("delete-other")
    assert client.delete(_delete_user_url(other, uid), headers=sa).status_code == 404
    assert client.delete(_delete_user_url(test_store_id, 999999), headers=sa).status_code == 404
    reader = _staff(client, sa, "Users Reader", ["sa_users.read"])
    assert client.delete(_delete_user_url(test_store_id, uid), headers=reader).status_code == 403
    # The superadmin is never a store user here.
    assert client.delete(_delete_user_url(test_store_id, 1), headers=sa).status_code == 404
    assert client.delete(_delete_user_url(test_store_id, uid), headers=sa).status_code == 200
    # Already deleted: gone.
    assert client.delete(_delete_user_url(test_store_id, uid), headers=sa).status_code == 404


def test_a_deleted_login_never_comes_back(client, sa, test_store_id):
    """Gone from the store's own Users page and the Team tab; nobody
    can switch it back on; its old password no longer works."""
    from tests.conftest import _starlette_client, login_admin
    from api.Modules.Tenancy.Models import StoreEmployee, User
    uid = _user(test_store_id, "ghost.emp@test.com")
    with db_session():
        db.session.add(StoreEmployee(store_id=test_store_id, name="Ghost", user_id=uid))
        db.session.commit()
    assert client.delete(_delete_user_url(test_store_id, uid), headers=sa).status_code == 200
    with db_session():
        new_name = db.session.get(User, uid).username
        rec = db.session.query(StoreEmployee).filter_by(name="Ghost").one()
        assert rec.user_id is None
    drill = client.get(f"{SA}/stores/{test_store_id}/drill", headers=sa).json()
    assert uid not in {m["id"] for m in drill["team"]}
    for path in ("toggle-active", "reset-2fa", "force-password-reset", "revoke-sessions"):
        resp = client.post(f"{SA}/users/{uid}/{path}", headers=sa)
        assert resp.status_code == 404, (path, resp.text)
    admin = _h(login_admin(client, test_store_id))
    users = client.get("/api/v2/admin/users", headers=admin).json()
    rows = users.get("rows", users.get("users", []))
    assert uid not in {r["id"] for r in rows}
    assert client.patch(f"/api/v2/admin/users/{uid}", headers=admin,
                        json={"is_active": True}).status_code == 404
    _starlette_client.cookies.clear()
    for name in ("ghost.emp@test.com", new_name):
        resp = client.post("/api/v2/auth/login", json={
            "username": name, "password": PW, "store_id": test_store_id,
        })
        assert resp.status_code in (401, 403), name


def test_never_leaves_another_store_without_its_admin(client, sa, test_store_id):
    from api.Modules.Tenancy.Models import StoreMember, User
    uid = _user(test_store_id, "only.elsewhere@test.com")
    other = _store("only-admin-there")
    with db_session():
        db.session.add(StoreMember(user_id=uid, store_id=other, role="admin"))
        db.session.commit()
    resp = client.delete(_delete_user_url(test_store_id, uid), headers=sa)
    assert resp.status_code == 409, resp.text
    assert "only-admin-there" in resp.json()["detail"]
    with db_session():
        assert db.session.get(User, uid).deleted_at is None
        assert db.session.query(StoreMember).filter_by(user_id=uid).count() == 1


# ── Admin in the picker (owner, 2026-12-09) ──────────────────────


def _role_of(user_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, user_id)
        return u.role, u.store_role_id


def test_the_superadmin_makes_an_admin_and_takes_admin_away(
    client, sa, test_store_id, test_admin_id,
):
    """"admin ka bhi role dikhao agar kisi ko admin bana na ho" and
    "kisi ko admin se hatana bhi ho toh woo bhi kar sake"."""
    from api.Core.Permissions import user_has_custom_permissions
    rid = _make_role(client, sa, test_store_id)
    uid = _user(test_store_id, "promote@x.com")
    assert client.put(_assign_url(test_store_id, uid), headers=sa,
                      json={"role_id": rid}).status_code == 200
    # Made Admin: the saved role and its grid go.
    r = client.put(_assign_url(test_store_id, uid), headers=sa, json={"role": "admin"})
    assert r.status_code == 200, r.text
    assert _role_of(uid) == ("admin", None)
    assert not user_has_custom_permissions(uid, test_store_id)
    # Two Admins now: either can be moved to a saved role.
    r = client.put(_assign_url(test_store_id, test_admin_id), headers=sa,
                   json={"role": "employee", "role_id": rid})
    assert r.status_code == 200, r.text
    assert _role_of(test_admin_id) == ("employee", rid)
    assert r.json()["store_role_name"] == "Teller"
    assert len(_audit("assign_store_role", test_store_id)) >= 3


def test_the_last_admin_keeps_admin(client, sa, test_store_id, test_admin_id):
    """"agar ek admin ha uska role change karu toh bole k ek admin hona
    zaruri ha"."""
    rid = _make_role(client, sa, test_store_id)
    r = client.put(_assign_url(test_store_id, test_admin_id), headers=sa,
                   json={"role": "employee", "role_id": rid})
    assert r.status_code == 409
    assert "at least one Admin" in r.json()["detail"]
    assert _role_of(test_admin_id)[0] == "admin"
    # An employee role needs a role.
    assert client.put(_assign_url(test_store_id, test_admin_id), headers=sa,
                      json={"role": "employee"}).status_code == 422
