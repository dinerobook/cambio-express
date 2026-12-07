"""No owner role any more: every owner login becomes an Admin of each
store it owns (owner, 2026-12-04).

What is pinned (``api/Modules/Auth/Services/owner_conversion.py``):

* an owner with a home store becomes ``role=admin`` there and an Admin
  member of every other linked store; module limits are cleared;
* an owner made without a store gets the lowest linked store as their
  own store; an owner linked to nothing is switched off;
* a per-user permission overlay left on an owner is cleared;
* one ``convert_owner_to_admin`` audit row per login, and a second run
  changes nothing (it runs at every boot);
* the owner links stay (they decide which stores share customers);
* afterwards the person signs in, lists every store and switches into
  each one as Admin;
* signing a store up makes an Admin with no owner link.
"""
from tests._app import db, db_session


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _make_store(slug, name):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=name, slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _make_owner(username, home, linked, module_access=None):
    from api.Modules.Tenancy.Models import StoreOwnerLink, User
    with db_session():
        u = User(store_id=home, username=username, email=username,
                 full_name="Old Owner", role="owner", is_active=True,
                 module_access=module_access)
        u.set_password("ownerpass123")
        db.session.add(u)
        db.session.flush()
        for sid in linked:
            db.session.add(StoreOwnerLink(owner_id=u.id, store_id=sid))
        db.session.commit()
        return u.id


def _convert():
    from api.Modules.Auth.Services.owner_conversion import (
        convert_owners_to_admins,
    )
    with db_session():
        return convert_owners_to_admins(db.session)


def _user(uid):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, uid)
        return {
            "role": u.role, "store_id": u.store_id,
            "is_active": u.is_active, "module_access": u.module_access,
            "store_role_id": u.store_role_id,
        }


def _members(uid):
    from api.Modules.Tenancy.Models import StoreMember
    with db_session():
        return sorted(
            (r.store_id, r.role) for r in
            db.session.query(StoreMember).filter_by(user_id=uid).all()
        )


def _links(uid):
    from api.Modules.Tenancy.Models import StoreOwnerLink
    with db_session():
        return sorted(
            r.store_id for r in
            db.session.query(StoreOwnerLink).filter_by(owner_id=uid).all()
        )


def _audit_rows(uid):
    from api.Modules.Audit.Models import SuperadminAuditLog
    with db_session():
        return [
            r.details for r in db.session.query(SuperadminAuditLog)
            .filter_by(action="convert_owner_to_admin", target_id=str(uid))
            .all()
        ]


def test_owner_becomes_admin_of_every_store_it_owns(test_store_id):
    b = _make_store("conv-b", "Conv B")
    c = _make_store("conv-c", "Conv C")
    uid = _make_owner("own1@x.com", test_store_id, [test_store_id, b, c],
                      module_access="money_services")

    assert uid in _convert()

    row = _user(uid)
    assert row["role"] == "admin"
    assert row["store_id"] == test_store_id
    assert row["is_active"] is True
    assert row["module_access"] is None
    assert row["store_role_id"] is None
    assert _members(uid) == [(b, "admin"), (c, "admin")]
    # The links stay: they decide which stores share customers.
    assert _links(uid) == sorted([test_store_id, b, c])
    details = _audit_rows(uid)
    assert len(details) == 1
    assert "own store" in details[0] and str(b) in details[0]


def test_second_run_changes_nothing():
    b = _make_store("conv-b2", "Conv B2")
    c = _make_store("conv-c2", "Conv C2")
    uid = _make_owner("own2@x.com", None, [c, b])
    _convert()
    before = (_user(uid), _members(uid))

    assert _convert() == []
    assert (_user(uid), _members(uid)) == before
    assert len(_audit_rows(uid)) == 1


def test_owner_without_a_store_gets_the_lowest_linked_store():
    b = _make_store("conv-b3", "Conv B3")
    c = _make_store("conv-c3", "Conv C3")
    uid = _make_owner("own3@x.com", None, [c, b])
    _convert()
    low, high = sorted([b, c])
    assert _user(uid)["store_id"] == low
    assert _user(uid)["role"] == "admin"
    assert _members(uid) == [(high, "admin")]


def test_owner_linked_to_nothing_is_switched_off():
    uid = _make_owner("own4@x.com", None, [])
    _convert()
    row = _user(uid)
    assert row["role"] == "admin"
    assert row["is_active"] is False
    assert _members(uid) == []
    assert "switched off" in _audit_rows(uid)[0]


def test_a_left_over_permission_overlay_is_cleared(test_store_id):
    from api.Core.Permissions import (
        set_user_permissions, user_has_custom_permissions,
    )
    b = _make_store("conv-b5", "Conv B5")
    uid = _make_owner("own5@x.com", test_store_id, [test_store_id, b])
    set_user_permissions(b, uid, {"transfers": {"read": False}})
    assert user_has_custom_permissions(uid, b)

    _convert()
    assert not user_has_custom_permissions(uid, b)


def test_after_conversion_the_person_switches_between_stores_as_admin(
    client, test_store_id,
):
    b = _make_store("conv-b6", "Conv B6")
    uid = _make_owner("own6@x.com", test_store_id, [test_store_id, b])
    _convert()

    body = client.post("/api/v2/auth/login", json={
        "username": "own6@x.com", "password": "ownerpass123",
        "store_id": test_store_id,
    }).get_json()
    token = body["access_token"]
    assert body["role"] == "admin"

    stores = client.get("/api/v2/auth/my-stores", headers=_h(token)).get_json()
    assert sorted(s["store_id"] for s in stores["stores"]) == sorted(
        [test_store_id, b],
    )

    sw = client.post("/api/v2/auth/switch-store", headers=_h(token),
                     json={"store_id": b})
    assert sw.status_code == 200
    assert sw.get_json()["role"] == "admin"
    assert sw.get_json()["user_id"] == uid
    there = sw.get_json()["access_token"]
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(there)).status_code == 200


def test_an_old_owner_token_ends_after_conversion(client, test_store_id):
    _make_owner("own7@x.com", test_store_id, [test_store_id])
    token = client.post("/api/v2/auth/login", json={
        "username": "own7@x.com", "password": "ownerpass123",
        "store_id": test_store_id,
    }).get_json()["access_token"]
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(token)).status_code == 200
    _convert()
    resp = client.get("/api/v2/auth/session-status", headers=_h(token))
    assert resp.status_code == 401


def test_signing_a_store_up_makes_an_admin_and_no_owner_link(client):
    from api.Modules.Tenancy.Models import StoreOwnerLink, User
    resp = client.post("/api/v2/auth/signup", json={
        "store_name": "Fresh Mart", "full_name": "Fresh Owner",
        "email": "fresh@x.com",
        "password": "freshpass123", "business_type": "cstore",
    })
    assert resp.status_code in (200, 201), resp.get_json()
    assert resp.get_json()["role"] == "admin"
    with db_session():
        u = db.session.query(User).filter_by(username="fresh@x.com").one()
        assert u.role == "admin" and u.store_id is not None
        assert u.email == "fresh@x.com"
        assert db.session.query(StoreOwnerLink).filter_by(
            owner_id=u.id,
        ).count() == 0


def test_no_route_makes_an_owner_any_more(client, test_store_id):
    from tests.conftest import login_superadmin
    sa = login_superadmin(client)
    assert client.post("/api/v2/auth/signup/owner", json={
        "full_name": "X", "email": "x@x.com", "password": "xxxxxxxx",
    }).status_code in (404, 405)
    from api.Modules.Tenancy.Models import User
    with db_session():
        emp = User(store_id=test_store_id, username="emp-conv@x.com",
                   full_name="E", role="employee", is_active=True)
        emp.set_password("x")
        db.session.add(emp)
        db.session.commit()
        emp_id = emp.id
    resp = client.post(f"/api/v2/superadmin/users/{emp_id}/change-role",
                       headers=_h(sa), json={"role": "owner"})
    assert resp.status_code == 422
    resp = client.post("/api/v2/superadmin/stores", headers=_h(sa), json={
        "name": "Owned", "slug": "owned-conv", "admin_name": "Owned Admin",
        "admin_email": "owned-conv@x.com", "admin_password": "ownedpass123",
        "initial_role": "owner",
    })
    assert resp.status_code == 422
    # Refused for the role, not for a missing admin field.
    assert any(
        e["loc"][-1] == "initial_role" for e in resp.get_json()["detail"]
    ), resp.get_json()
