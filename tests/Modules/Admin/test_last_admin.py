"""Every store keeps an Admin; one closed store never locks a person
out of their other stores (owner, 2026-12-04).

What is pinned:

* ``store_admin_ids`` counts a store's own active admin logins plus
  the people who are Admin there from another store (members);
* the roster flags the store's only Admin (``is_last_admin``) so the
  page hides the role / switch-off controls, and the store side can
  never change that person's role or switch their login off (409);
  the superadmin still switches the login off;
* with two Admins, one may remove the other, and the activity log
  says "removed Admin";
* a person whose own store is disabled signs in (and refreshes) at
  an open store they are a member of, with the role they hold there;
  with no open store left the login is still refused.
"""
import pytest
from fastapi import HTTPException

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

PW = "pw12345678"
MSG = "This store has been disabled. Contact support."


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _mk_store(slug):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=f"Store {slug}", slug=slug, email=f"{slug}@x.com",
                  plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _mk_user(store_id, username, role="admin", active=True):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, role=role,
                 full_name=username, email=username, is_active=active)
        u.set_password(PW)
        db.session.add(u)
        db.session.commit()
        return u.id


def _member(user_id, store_id, role="admin"):
    from api.Modules.Tenancy.Models import StoreMember
    with db_session():
        db.session.add(StoreMember(user_id=user_id, store_id=store_id,
                                   role=role))
        db.session.commit()


def _set_active(store_id, value):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).is_active = value
        db.session.commit()


def _login(client, username, store_id):
    return client.post("/api/v2/auth/login", json={
        "username": username, "password": PW, "store_id": store_id,
    })


def _admin_ids(store_id):
    from api.Modules.Auth.Services.members import store_admin_ids
    with db_session():
        return store_admin_ids(db.session, store_id)


def test_store_admins_are_own_and_member_admins():
    a = _mk_store("la-a")
    b = _mk_store("la-b")
    own = _mk_user(a, "la.own@x.com")
    _mk_user(a, "la.off@x.com", active=False)
    _mk_user(a, "la.emp@x.com", role="employee")
    other = _mk_user(b, "la.other@x.com")
    other_emp = _mk_user(b, "la.otheremp@x.com", role="employee")
    _member(other, a, "admin")
    _member(other_emp, a, "employee")
    assert _admin_ids(a) == {own, other}


def test_roster_flags_the_only_admin(client, test_store_id):
    tok = login_admin(client, test_store_id)
    rows = client.get("/api/v2/admin/users", headers=_h(tok)).get_json()["rows"]
    admins = [r for r in rows if r["role"] == "admin" and r["is_active"]]
    assert len(admins) == 1 and admins[0]["is_last_admin"] is True
    assert all(not r["is_last_admin"] for r in rows if r["role"] != "admin")

    _mk_user(test_store_id, "la.second@x.com")
    rows = client.get("/api/v2/admin/users", headers=_h(tok)).get_json()["rows"]
    assert not any(r["is_last_admin"] for r in rows)


def test_the_store_side_never_removes_the_last_admin(test_store_id):
    """The rank rule and the self-edit guard already keep a store's
    own people off its only Admin; this guard holds even if they
    change."""
    from api.Modules.Admin.Controllers import _refuse_removing_last_admin
    from api.Modules.Tenancy.Models import User
    with db_session():
        only = db.session.query(User).filter_by(
            store_id=test_store_id, role="admin",
        ).one()
        for fields, field in (
            ({"role": "employee"}, "role"),
            ({"is_active": False}, "is_active"),
        ):
            with pytest.raises(HTTPException) as exc:
                _refuse_removing_last_admin(
                    db.session, {"sub": "999999"}, test_store_id, only, fields,
                )
            assert exc.value.status_code == 409
            assert field in exc.value.detail["field_errors"]
        # A name change is not a removal.
        _refuse_removing_last_admin(
            db.session, {"sub": "999999"}, test_store_id, only,
            {"full_name": "New"},
        )


def test_with_two_admins_one_removes_the_other_and_it_is_logged(
    client, test_store_id,
):
    from api.Modules.Audit.Models import OperatorAuditLog
    second = _mk_user(test_store_id, "la.two@x.com")
    tok = login_admin(client, test_store_id)
    r = client.patch(f"/api/v2/admin/users/{second}", headers=_h(tok),
                     json={"is_active": False})
    assert r.status_code == 200, r.text
    with db_session():
        rows = [
            row.summary for row in db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id).all()
        ]
    assert any("removed Admin 'la.two@x.com'" in s for s in rows), rows


def test_the_superadmin_can_switch_off_the_last_admin(client, test_store_id):
    """The superadmin's role change went (owner, 2026-12-08); what the
    superadmin still does to a store's only Admin is switch the login
    off, which the store side refuses (409 above)."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        only = db.session.query(User).filter_by(
            store_id=test_store_id, role="admin",
        ).one().id
    sa = login_superadmin(client)
    r = client.post(f"/api/v2/superadmin/users/{only}/toggle-active",
                    headers=_h(sa))
    assert r.status_code == 200, r.text
    assert r.json()["is_active"] is False
    with db_session():
        assert db.session.get(User, only).is_active is False


def test_a_disabled_own_store_signs_in_at_an_open_member_store(client):
    from tests.conftest import _starlette_client
    home = _mk_store("la-home")
    other = _mk_store("la-other")
    uid = _mk_user(home, "la.member@x.com", role="admin")
    _member(uid, other, "employee")

    _set_active(home, False)
    r = _login(client, "la.member@x.com", home)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["store_id"] == other and body["role"] == "employee"
    tok = body["access_token"]
    assert client.get("/api/v2/auth/session-status",
                      headers=_h(tok)).status_code == 200
    stores = client.get("/api/v2/auth/my-stores",
                        headers=_h(tok)).get_json()["stores"]
    assert [s["store_id"] for s in stores] == [other]

    # A silent refresh lands on the open store too.
    assert _starlette_client.cookies.get("db_refresh_token")
    r = client.post("/api/v2/auth/refresh")
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["store_id"] == other
    assert r.get_json()["role"] == "employee"

    # No open store left: refused, as before.
    _set_active(other, False)
    r = _login(client, "la.member@x.com", home)
    assert r.status_code == 403
    assert r.get_json()["detail"] == MSG
