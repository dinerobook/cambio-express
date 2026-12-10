"""Store members: one login, more than one store (owner, 2026-12-04).

What is pinned (``api/Modules/Auth/INVARIANTS.md``, "Store members"):

* a further store is added with the members service (the superadmin
  no longer adds anyone: owner, 2026-12-06, a store's people are made
  by its own Admin); the platform only lists them, and the store
  changes the role and removes the row on its Employees page, both
  audited (the platform's change / remove went, owner 2026-12-10);
  refusals (not a store admin / employee, own store, already a
  member, unknown store or role) write nothing;
* ``/auth/my-stores`` lists the person's own store and their further
  stores; ``/auth/switch-store`` mints a token for the SAME user at
  the chosen store with the role they hold THERE, and it works there;
* the live principal re-checks the member row on every call: removing
  it or changing its role ends that store's token at once, and the
  person's own store is untouched;
* a store outside the person's list is the opaque 404; a disabled
  member store is left out and refused;
* a one-store login works exactly as before;
* the data-retention purge clears member rows on both sides.
"""
from datetime import timedelta

from api.Core.Clock import utc_now
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _make_store(slug, name):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=name, slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _make_login(store_id, username, role="employee", email=""):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, full_name=username,
                 email=email or username, role=role, is_active=True)
        u.set_password("x")
        db.session.add(u)
        db.session.commit()
        return u.id


class _Added:
    """What a member add answered: 201, or the refusal's status."""

    def __init__(self, status_code):
        self.status_code = status_code


def _add(client, sa, store_id, identifier, role="admin"):
    """Add a further store with the members service, the way a later
    invite will (the superadmin's Add went, owner 2026-12-06). The
    login is looked up by username or email like the old route."""
    from sqlalchemy import func
    from api.Modules.Auth.Services.members import (
        MEMBER_ROLES, MemberError, add_member,
    )
    from api.Modules.Tenancy.Models import User
    ident = identifier.strip().lower()
    with db_session():
        matches = (
            db.session.query(User)
            .filter(User.store_id.isnot(None),
                    User.role.in_(MEMBER_ROLES),
                    (func.lower(User.username) == ident)
                    | (func.lower(User.email) == ident))
            .all()
        )
        if len(matches) != 1:
            return _Added(404 if not matches else 409)
        try:
            add_member(db.session, matches[0], store_id, role, added_by=None)
        except MemberError as e:
            db.session.rollback()
            return _Added(e.status)
        db.session.commit()
        return _Added(201)


def _store_admin(client, store_id, username):
    """A signed-in Admin of the store, who changes or removes the
    people from other stores on its Employees page."""
    _make_login(store_id, username, role="admin")
    return login_employee(client, store_id, username)


def _saved_role(store_id, name="Cashier"):
    """One of the store's saved roles, holding Transfers View."""
    from api.Modules.Admin.Services.roles import create_role
    with db_session():
        role = create_role(
            db.session, store_id, name=name,
            matrix={"transfers": {"read": True}}, created_by=None,
        )
        db.session.commit()
        return role.id


def _member_count():
    from api.Modules.Tenancy.Models import StoreMember
    with db_session():
        return db.session.query(StoreMember).count()


def test_one_login_two_stores_with_a_role_at_each(client, test_store_id):
    other = _make_store("member-other", "Other Store")
    uid = _make_login(test_store_id, "maria@x.com", role="employee")
    sa = login_superadmin(client)

    assert _add(client, sa, other, "MARIA@x.com", role="admin").status_code == 201
    listed = client.get(
        f"/api/v2/superadmin/stores/{other}/members", headers=_h(sa),
    )
    assert listed.status_code == 200, listed.text
    row = listed.json()["rows"][0]
    assert row["user_id"] == uid and row["role"] == "admin"
    assert row["home_store_id"] == test_store_id
    assert row["home_store_name"] == "Test Store"

    token = login_employee(client, test_store_id, "maria@x.com")
    stores = client.get("/api/v2/auth/my-stores", headers=_h(token)).json()
    by_id = {s["store_id"]: s for s in stores["stores"]}
    assert set(by_id) == {test_store_id, other}
    assert by_id[test_store_id]["is_home"] is True
    assert by_id[test_store_id]["is_current"] is True
    assert by_id[other]["is_home"] is False

    # Enter the other store: same person, the role held THERE.
    switched = client.post("/api/v2/auth/switch-store", headers=_h(token),
                           json={"store_id": other})
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert body["user_id"] == uid
    assert body["store_id"] == other and body["role"] == "admin"
    assert "owner_id" not in body
    assert "store.admin" in body["permissions"]
    there = body["access_token"]
    # The token works as an admin of the other store …
    assert client.get("/api/v2/admin/users",
                      headers=_h(there)).status_code == 200
    status = client.get("/api/v2/auth/session-status", headers=_h(there))
    assert status.json()["store_name"] == "Other Store"

    # … and switching back gives the own store's role again.
    back = client.post("/api/v2/auth/switch-store", headers=_h(there),
                       json={"store_id": test_store_id})
    assert back.status_code == 200
    assert back.json()["role"] == "employee"
    assert back.json()["store_id"] == test_store_id

    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        rows = (db.session.query(OperatorAuditLog)
                .filter_by(action="member_switch_store").all())
        assert {(r.store_id, r.user_id) for r in rows} >= {
            (other, uid), (test_store_id, uid),
        }


def test_removing_the_member_row_ends_that_store_at_once(
    client, test_store_id,
):
    other = _make_store("member-gone", "Gone Store")
    uid = _make_login(test_store_id, "pedro@x.com")
    boss = _store_admin(client, other, "boss-gone@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "pedro@x.com").status_code == 201

    home = login_employee(client, test_store_id, "pedro@x.com")
    there = client.post("/api/v2/auth/switch-store", headers=_h(home),
                        json={"store_id": other}).json()["access_token"]
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(there)).status_code == 200

    resp = client.delete(f"/api/v2/admin/members/{uid}", headers=_h(boss))
    assert resp.status_code == 200, resp.text
    assert client.get(f"/api/v2/superadmin/stores/{other}/members",
                      headers=_h(sa)).json()["rows"] == []

    # The other store's token is dead on its next call …
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(there)).status_code == 401
    # … the own store is untouched, and the list is one store again.
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(home)).status_code == 200
    stores = client.get("/api/v2/auth/my-stores", headers=_h(home)).json()
    assert [s["store_id"] for s in stores["stores"]] == [test_store_id]
    assert client.post("/api/v2/auth/switch-store", headers=_h(home),
                       json={"store_id": other}).status_code == 404


def test_changing_the_role_there_ends_the_old_token(client, test_store_id):
    other = _make_store("member-role", "Role Store")
    uid = _make_login(test_store_id, "lucia@x.com")
    # The store has its own Admin, so the member is not its last.
    boss = _store_admin(client, other, "boss-role@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "lucia@x.com", role="admin").status_code == 201
    home = login_employee(client, test_store_id, "lucia@x.com")
    there = client.post("/api/v2/auth/switch-store", headers=_h(home),
                        json={"store_id": other}).json()["access_token"]

    role_id = _saved_role(other)
    resp = client.patch(
        f"/api/v2/admin/members/{uid}", headers=_h(boss),
        json={"role": "employee", "store_role_id": role_id},
    )
    assert resp.status_code == 200, resp.text
    row = client.get(f"/api/v2/superadmin/stores/{other}/members",
                     headers=_h(sa)).json()["rows"][0]
    assert row["role"] == "employee"
    assert row["store_role_id"] == role_id
    assert row["store_role_name"] == "Cashier"
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(there)).status_code == 401
    # Every session ends (the token carries the old boxes); signed in
    # again, the new role holds.
    home = login_employee(client, test_store_id, "lucia@x.com")
    again = client.post("/api/v2/auth/switch-store", headers=_h(home),
                        json={"store_id": other})
    assert again.status_code == 200 and again.json()["role"] == "employee"


def test_a_member_gets_a_saved_role_or_admin(client, test_store_id):
    """The member change takes the store's Admin or one of its saved
    roles: the role's boxes become the person's grid at that store
    only, and Admin clears them."""
    from api.Core.Permissions import (
        resolve_user_grants, user_has_custom_permissions,
    )
    other = _make_store("member-saved", "Saved Store")
    stranger = _make_store("member-saved-x", "Stranger Store")
    boss = _store_admin(client, other, "boss-saved@x.com")
    uid = _make_login(test_store_id, "nora@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "nora@x.com", role="admin").status_code == 201
    url = f"/api/v2/admin/members/{uid}"

    def held():
        return client.get(f"/api/v2/superadmin/stores/{other}/members",
                          headers=_h(sa)).json()["rows"][0]

    # An employee needs a role, and only one of THIS store's.
    assert client.patch(url, headers=_h(boss),
                        json={"role": "employee"}).status_code == 422
    foreign = _saved_role(stranger, "Elsewhere")
    assert client.patch(url, headers=_h(boss), json={
        "role": "employee", "store_role_id": foreign,
    }).status_code in (404, 422)

    role_id = _saved_role(other)
    resp = client.patch(url, headers=_h(boss), json={
        "role": "employee", "store_role_id": role_id,
    })
    assert resp.status_code == 200, resp.text
    assert held()["store_role_name"] == "Cashier"
    assert ("transfers", "read") in resolve_user_grants(uid, "employee", other)
    assert not user_has_custom_permissions(uid, test_store_id)

    back = client.patch(url, headers=_h(boss), json={"role": "admin"})
    assert back.status_code == 200, back.text
    row = held()
    assert row["role"] == "admin" and row["store_role_id"] is None
    assert not user_has_custom_permissions(uid, other)


def test_a_store_outside_the_list_or_disabled_is_refused(
    client, test_store_id,
):
    from api.Modules.Tenancy.Models import Store
    other = _make_store("member-off", "Off Store")
    stranger = _make_store("member-stranger", "Stranger Store")
    _make_login(test_store_id, "ana@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "ana@x.com").status_code == 201
    home = login_employee(client, test_store_id, "ana@x.com")

    assert client.post("/api/v2/auth/switch-store", headers=_h(home),
                       json={"store_id": stranger}).status_code == 404

    with db_session():
        db.session.get(Store, other).is_active = False
        db.session.commit()
    stores = client.get("/api/v2/auth/my-stores", headers=_h(home)).json()
    assert [s["store_id"] for s in stores["stores"]] == [test_store_id]
    assert client.post("/api/v2/auth/switch-store", headers=_h(home),
                       json={"store_id": other}).status_code == 403


def test_a_one_store_login_sees_only_its_store(client, test_store_id):
    token = login_admin(client, test_store_id)
    stores = client.get("/api/v2/auth/my-stores", headers=_h(token)).json()
    assert [s["store_id"] for s in stores["stores"]] == [test_store_id]
    assert stores["stores"][0]["is_home"] is True
    same = client.post("/api/v2/auth/switch-store", headers=_h(token),
                       json={"store_id": test_store_id})
    assert same.status_code == 200 and same.json()["role"] == "admin"


def test_add_refusals_write_nothing(client, test_store_id):
    other = _make_store("member-refuse", "Refuse Store")
    _make_login(test_store_id, "own@x.com")
    _make_login(test_store_id, "boss@x.com", role="owner")
    _make_login(test_store_id, "books@x.com", role="accountant")
    # Two logins share one email: the identifier must be the username.
    _make_login(test_store_id, "twin-a", email="twin@x.com")
    _make_login(other, "twin-b", email="twin@x.com")
    sa = login_superadmin(client)

    assert _add(client, sa, other, "nobody@x.com").status_code == 404
    assert _add(client, sa, other, "boss@x.com").status_code == 404
    assert _add(client, sa, other, "books@x.com").status_code == 404
    assert _add(client, sa, test_store_id, "own@x.com").status_code == 409
    assert _add(client, sa, other, "twin@x.com").status_code == 409
    assert _add(client, sa, 999999, "own@x.com").status_code == 404
    assert _add(client, sa, other, "own@x.com", role="owner").status_code == 422
    assert _member_count() == 0

    assert _add(client, sa, other, "twin-a").status_code == 201
    assert _add(client, sa, other, "twin-a").status_code == 409
    assert _member_count() == 1


def test_member_changes_are_audited(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    other = _make_store("member-audit", "Audit Store")
    uid = _make_login(test_store_id, "audit@x.com")
    boss = _store_admin(client, other, "boss-audit@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "audit@x.com").status_code == 201
    assert client.patch(
        f"/api/v2/admin/members/{uid}", headers=_h(boss),
        json={"role": "admin"},
    ).status_code == 200
    assert client.delete(
        f"/api/v2/admin/members/{uid}", headers=_h(boss),
    ).status_code == 200
    with db_session():
        actions = sorted(
            r.action for r in db.session.query(OperatorAuditLog)
            .filter(OperatorAuditLog.store_id == other,
                    OperatorAuditLog.action.in_((
                        "member_role_changed", "member_removed",
                    ))).all()
        )
    assert actions == ["member_removed", "member_role_changed"]


def test_only_the_platform_lists_a_stores_members(client, test_store_id):
    other = _make_store("member-gate", "Gate Store")
    _make_login(test_store_id, "gate@x.com")
    admin = login_admin(client, test_store_id)
    assert client.get(f"/api/v2/superadmin/stores/{other}/members",
                      headers=_h(admin)).status_code == 403
    assert _member_count() == 0


def test_the_superadmin_no_longer_adds_people_to_a_store(
    client, test_store_id,
):
    """Owner, 2026-12-06: "super admin k Ander store k Liya user bana
    rae woo nahi banani". The Add route is gone; a store's people are
    made by its own Admin."""
    other = _make_store("member-noadd", "No Add Store")
    _make_login(test_store_id, "noadd@x.com")
    sa = login_superadmin(client)
    resp = client.post(
        f"/api/v2/superadmin/stores/{other}/members", headers=_h(sa),
        json={"identifier": "noadd@x.com", "role": "employee"},
    )
    assert resp.status_code == 405
    assert _member_count() == 0


def test_the_platform_no_longer_changes_or_removes_a_member(
    client, test_store_id,
):
    """Owner, 2026-12-10: "hata do card aur uska code". The store page's
    "From other stores" card went with its change and remove; the
    store does both on its own Employees page."""
    other = _make_store("member-nochange", "No Change Store")
    uid = _make_login(test_store_id, "nochange@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "nochange@x.com").status_code == 201
    url = f"/api/v2/superadmin/stores/{other}/members/{uid}"
    assert client.patch(url, headers=_h(sa),
                        json={"role": "admin"}).status_code in (404, 405)
    assert client.delete(url, headers=_h(sa)).status_code in (404, 405)
    assert _member_count() == 1


def test_retention_purge_clears_member_rows_both_ways(test_store_id):
    """Purging a store drops the people from other stores who worked
    there, and a purged store's own people stop working elsewhere."""
    from api.Modules.Billing.Services.retention import purge_expired_stores
    from api.Modules.Tenancy.Models import Store, StoreMember
    doomed = _make_store("member-doomed", "Doomed Store")
    keeper = _make_store("member-keeper", "Keeper Store")
    visitor = _make_login(keeper, "visitor@x.com")
    local = _make_login(doomed, "local@x.com")
    with db_session():
        db.session.add(StoreMember(user_id=visitor, store_id=doomed,
                                   role="employee"))
        db.session.add(StoreMember(user_id=local, store_id=keeper,
                                   role="employee"))
        s = db.session.get(Store, doomed)
        s.plan = "inactive"
        s.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        assert purge_expired_stores(db.session) == 1
        assert db.session.query(StoreMember).count() == 0


def test_signed_in_as_a_member_the_switch_keeps_the_impersonation(
    client, test_store_id,
):
    """A superadmin signed in as the person may move with them to a
    further store; the token still says who is really behind it."""
    import jwt as _jwt
    other = _make_store("member-imp", "Imp Store")
    uid = _make_login(test_store_id, "imp@x.com")
    sa = login_superadmin(client)
    assert _add(client, sa, other, "imp@x.com").status_code == 201
    imp = client.post(f"/api/v2/superadmin/impersonate/{uid}", headers=_h(sa))
    assert imp.status_code == 200, imp.text
    token = imp.json()["token"]
    switched = client.post("/api/v2/auth/switch-store", headers=_h(token),
                           json={"store_id": other})
    assert switched.status_code == 200, switched.text
    claims = _jwt.decode(switched.json()["access_token"],
                         options={"verify_signature": False})
    assert claims["store_id"] == other and claims["sub"] == str(uid)
    assert claims["impersonated_by"] is not None
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(switched.json()["access_token"]),
                      ).json()["impersonation"] is not None
