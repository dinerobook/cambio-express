"""Platform staff: staff roles, staff logins and the per-feature gate
on every superadmin route (owner, 2026-11-30; api/Modules/Staff).

The rules pinned here:
* one superadmin, untouchable from the app;
* a staff login does only what its role allows, live;
* a staff user gives only what they hold (roles and logins);
* delete reaches downward only, and nobody deletes themselves;
* a staff user manages only the staff below them, and only store
  logins on the users page;
* staff sign in with a password only, and are signed out after 7 days.
"""
from __future__ import annotations

import jwt
import pytest

from tests._app import db, db_session
from tests.conftest import login_superadmin

PASSWORD = "staffpass123!"


@pytest.fixture
def sa(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


def _role(client, headers, name, grants):
    resp = client.post(
        "/api/v2/superadmin/staff-roles", headers=headers,
        json={"name": name, "grants": grants},
    )
    assert resp.status_code == 201, resp.text
    return resp.get_json()["role"]["id"]


def _email(name):
    """A staff login signs in with its email (owner, 2026-12-06: no
    username on the staff form); the tests name people by first name."""
    return name if "@" in name else f"{name}@staff.test"


def _staff(client, headers, name, role_id):
    resp = client.post(
        "/api/v2/superadmin/staff", headers=headers,
        json={
            "full_name": name.title(), "email": _email(name),
            "password": PASSWORD, "role_id": role_id,
        },
    )
    assert resp.status_code == 201, resp.text
    return next(
        s["id"] for s in resp.get_json()["staff"] if s["username"] == _email(name)
    )


def _login(client, name):
    resp = client.post(
        "/api/v2/auth/login",
        json={"username": _email(name), "password": PASSWORD, "store_id": None},
    )
    assert resp.status_code == 200, resp.text
    body = resp.get_json()
    assert "access_token" in body, body  # password only, no 2FA step
    return {"Authorization": f"Bearer {body['access_token']}"}


def _user_id(role):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User).filter_by(role=role).first().id


# ── The area list ──────────────────────────────────────────────


def test_every_area_is_a_superadmin_permission():
    from api.Modules.Staff.Services.areas import STAFF_AREA_GROUPS, STAFF_AREAS
    keys = [a for _g, areas in STAFF_AREA_GROUPS for a, _x in areas]
    assert len(keys) == len(set(keys))
    assert all(k.startswith("sa_") for k in keys)
    assert all(set(v) <= {"read", "create", "update", "delete"} for v in STAFF_AREAS.values())


def test_every_superadmin_route_is_gated(client, sa):
    """A staff login with no permissions is refused every superadmin
    route (GET included), except the area list it needs to draw the
    role editor and stopping an impersonation it is not in."""
    from api.main import create_app
    rid = _role(client, sa, "Nothing", [])
    _staff(client, sa, "nobody", rid)
    h = _login(client, "nobody")
    app = create_app()
    allowed = {"/api/v2/superadmin/staff-areas", "/api/v2/superadmin/impersonate/stop"}
    checked = 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/superadmin"):
            continue
        full = "/api/v2" + path
        if full in allowed or "{" in path and "slug" in path:
            continue
        url = full.replace("{store_id}", "1").replace("{user_id}", "1")
        url = url.replace("{role_id}", "1").replace("{owner_id}", "1")
        url = url.replace("{discount_id}", "1").replace("{template_id}", "1")
        for method in getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}:
            resp = client._request(method, url, headers=h, json={})
            assert resp.status_code in (403, 404, 422), (method, url, resp.status_code)
            if resp.status_code != 422:
                checked += 1
    # The walker found the platform's routes (fewer since the Feature
    # flags and Rule templates pages went, 2026-12-04).
    assert checked > 30


# ── Sign-in and the gate ───────────────────────────────────────


def test_staff_signs_in_with_password_and_sees_only_its_pages(client, sa):
    rid = _role(client, sa, "Store support", ["sa_stores.read", "sa_tickets.update"])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    status = client.get("/api/v2/auth/session-status", headers=h).get_json()
    assert "sa_stores.read" in status["permissions"]
    assert "sa_tickets.read" in status["permissions"]  # a write implies read
    assert "sa_billing.read" not in status["permissions"]
    assert client.get("/api/v2/superadmin/stores", headers=h).status_code == 200
    assert client.get("/api/v2/superadmin/billing-overview", headers=h).status_code == 403
    assert client.get("/api/v2/tickets/all", headers=h).status_code == 200


def test_taking_a_permission_away_bites_on_the_next_request(client, sa):
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    assert client.get("/api/v2/superadmin/stores", headers=h).status_code == 200
    resp = client.put(
        f"/api/v2/superadmin/staff-roles/{rid}", headers=sa,
        json={"name": "Stores", "grants": []},
    )
    assert resp.status_code == 200, resp.text
    assert client.get("/api/v2/superadmin/stores", headers=h).status_code == 403


def test_a_disabled_staff_login_is_signed_out(client, sa):
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    sid = _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    resp = client.patch(
        f"/api/v2/superadmin/staff/{sid}", headers=sa, json={"is_active": False},
    )
    assert resp.status_code == 200
    assert client.get("/api/v2/superadmin/stores", headers=h).status_code == 401


def test_staff_sign_in_lasts_seven_days():
    from api.Modules.Auth.Services.refresh import (
        SUPPORT_REFRESH_TOKEN_TTL_SECONDS, refresh_ttl_for_role,
    )
    assert refresh_ttl_for_role("staff") == SUPPORT_REFRESH_TOKEN_TTL_SECONDS


def test_store_logins_never_pass_the_gate(client, test_store_id):
    from tests.conftest import login_admin
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    assert client.get("/api/v2/superadmin/stores", headers=h).status_code == 403
    assert client.get("/api/v2/superadmin/staff-areas", headers=h).status_code == 403


# ── What a staff user may hand out ─────────────────────────────


def _maker(client, sa, extra=()):
    """Sara: may make roles and staff, and holds stores view only."""
    rid = _role(client, sa, "Manager", [
        "sa_staff_roles.create", "sa_staff_roles.update", "sa_staff_roles.delete",
        "sa_staff.create", "sa_staff.update", "sa_staff.delete",
        "sa_stores.read", *extra,
    ])
    _staff(client, sa, "sara", rid)
    return _login(client, "sara"), rid


def test_a_staff_user_gives_only_what_they_hold(client, sa):
    h, _ = _maker(client, sa)
    over = client.post(
        "/api/v2/superadmin/staff-roles", headers=h,
        json={"name": "Too much", "grants": ["sa_stores.read", "sa_billing.read"]},
    )
    assert over.status_code == 403
    assert "sa_billing.read" in over.get_json()["detail"]
    ok = client.post(
        "/api/v2/superadmin/staff-roles", headers=h,
        json={"name": "Viewer", "grants": ["sa_stores.read"]},
    )
    assert ok.status_code == 201
    areas = client.get("/api/v2/superadmin/staff-areas", headers=h).get_json()
    assert "sa_billing.read" not in areas["mine"]
    assert areas["is_superadmin"] is False


def test_editing_keeps_the_boxes_the_editor_does_not_hold(client, sa):
    h, _ = _maker(client, sa)
    rid = _role(client, sa, "Billing", ["sa_billing.read", "sa_stores.read"])
    resp = client.put(
        f"/api/v2/superadmin/staff-roles/{rid}", headers=h,
        json={"name": "Billing team", "grants": []},
    )
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["role"]["grants"] == ["sa_billing.read"]
    assert resp.get_json()["role"]["name"] == "Billing team"


def test_nobody_edits_their_own_role(client, sa):
    h, rid = _maker(client, sa)
    resp = client.put(
        f"/api/v2/superadmin/staff-roles/{rid}", headers=h,
        json={"name": "Manager", "grants": []},
    )
    assert resp.status_code == 403


def test_a_staff_user_assigns_only_roles_inside_their_own(client, sa):
    h, _ = _maker(client, sa)
    big = _role(client, sa, "Billing", ["sa_billing.read"])
    resp = client.post(
        "/api/v2/superadmin/staff", headers=h,
        json={"full_name": "Ali", "email": "ali@staff.test", "password": PASSWORD,
              "role_id": big},
    )
    assert resp.status_code == 403


def test_a_staff_email_is_never_a_store_logins(client, sa):
    from api.Modules.Tenancy.Models import User
    email = "owner.shop@example.test"
    with db_session():
        db.session.query(User).filter_by(role="admin").first().email = email
        db.session.commit()
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    resp = client.post(
        "/api/v2/superadmin/staff", headers=sa,
        json={"full_name": "Dup", "email": email.upper(), "password": PASSWORD,
              "role_id": rid},
    )
    assert resp.status_code == 409


# ── Downward only ──────────────────────────────────────────────


def _tree(client, sa):
    """Superadmin → Sara → Ali → Zara."""
    h_sara, _ = _maker(client, sa)
    rid = client.post(
        "/api/v2/superadmin/staff-roles", headers=h_sara,
        json={"name": "Team", "grants": [
            "sa_staff.create", "sa_staff.read", "sa_staff.delete", "sa_stores.read",
            "sa_staff_roles.read",
        ]},
    ).get_json()["role"]["id"]
    ali = _staff(client, h_sara, "ali", rid)
    h_ali = _login(client, "ali")
    zara = _staff(client, h_ali, "zara", rid)
    return h_sara, h_ali, ali, zara


def test_staff_see_only_the_staff_below_them(client, sa):
    h_sara, h_ali, ali, zara = _tree(client, sa)
    seen = lambda h: {s["username"] for s in client.get("/api/v2/superadmin/staff", headers=h).get_json()["staff"]}  # noqa: E731
    assert seen(sa) == {_email("sara"), _email("ali"), _email("zara")}
    assert seen(h_sara) == {_email("ali"), _email("zara")}
    assert seen(h_ali) == {_email("zara")}
    sara = _user_id_named("sara")
    assert client.delete(f"/api/v2/superadmin/staff/{sara}", headers=h_ali).status_code == 404
    assert client.delete(f"/api/v2/superadmin/staff/{ali}", headers=h_ali).status_code == 403


def _user_id_named(name):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User).filter_by(username=_email(name)).first().id


def test_deleting_a_staff_login_takes_the_chain_below_it(client, sa):
    h_sara, _h_ali, ali, zara = _tree(client, sa)
    resp = client.delete(f"/api/v2/superadmin/staff/{ali}", headers=h_sara)
    assert resp.status_code == 200, resp.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        for uid in (ali, zara):
            u = db.session.get(User, uid)
            assert u.deleted_at is not None and not u.is_active and u.email == ""
    assert client.get("/api/v2/superadmin/staff", headers=h_sara).get_json()["staff"] == []
    # The audit log keeps who did it.
    from api.Modules.Audit.Models import SuperadminAuditLog
    with db_session():
        row = db.session.query(SuperadminAuditLog).filter_by(action="staff_deleted").one()
        assert "ali" in row.details and "zara" in row.details


def test_without_delete_a_staff_user_deletes_nothing(client, sa):
    rid = _role(client, sa, "Maker", ["sa_staff.create", "sa_announcements.create"])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    other = _role(client, sa, "Empty", [])
    resp = client.post(
        "/api/v2/superadmin/staff", headers=h,
        json={"full_name": "Zara", "email": "zara@staff.test", "password": PASSWORD,
              "role_id": other},
    )
    assert resp.status_code == 201
    zara = _user_id_named("zara")
    assert client.delete(f"/api/v2/superadmin/staff/{zara}", headers=h).status_code == 403


def test_delete_reaches_only_what_the_staff_user_made(client, sa):
    rid = _role(client, sa, "Banners", ["sa_announcements.create", "sa_announcements.delete"])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    made = {}
    for who, headers in (("sa", sa), ("ali", h)):
        r = client.post(
            "/api/v2/announcements", headers=headers,
            json={"message": f"Made by {who}", "level": "info"},
        )
        assert r.status_code in (200, 201), r.text
        made[who] = r.get_json()["announcement"]["id"]
    assert client.delete(f"/api/v2/announcements/{made['sa']}", headers=h).status_code == 403
    assert client.delete(f"/api/v2/announcements/{made['ali']}", headers=h).status_code in (200, 204)


def test_a_role_in_use_is_never_deleted(client, sa):
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    sid = _staff(client, sa, "ali", rid)
    assert client.delete(f"/api/v2/superadmin/staff-roles/{rid}", headers=sa).status_code == 409
    client.delete(f"/api/v2/superadmin/staff/{sid}", headers=sa)
    assert client.delete(f"/api/v2/superadmin/staff-roles/{rid}", headers=sa).status_code == 200


def test_staff_never_delete_the_superadmins_roles(client, sa):
    h, _ = _maker(client, sa)
    rid = _role(client, sa, "Unused", ["sa_stores.read"])
    assert client.delete(f"/api/v2/superadmin/staff-roles/{rid}", headers=h).status_code == 403


# ── The superadmin and store logins ────────────────────────────


def test_staff_never_touch_the_superadmin(client, sa):
    rid = _role(client, sa, "Users", [
        "sa_users.update", "sa_user_active.update", "sa_user_2fa.update",
        "sa_user_password.update", "sa_user_sessions.update",
        "sa_impersonate.update",
    ])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    me = _user_id("superadmin")
    for path in ("toggle-active", "reset-2fa", "force-password-reset", "revoke-sessions"):
        assert client.post(f"/api/v2/superadmin/users/{me}/{path}", headers=h).status_code == 403
    assert client.post(f"/api/v2/superadmin/impersonate/{me}", headers=h).status_code == 403
    rows = client.get("/api/v2/superadmin/users", headers=h).get_json()["rows"]
    assert {r["role"] for r in rows} <= {"admin", "employee", "owner", "accountant"}


def test_staff_act_only_on_store_logins(client, sa):
    rid = _role(client, sa, "Users", ["sa_user_active.update"])
    _staff(client, sa, "ali", rid)
    _staff(client, sa, "zara", rid)
    h = _login(client, "ali")
    zara = _user_id_named("zara")
    assert client.post(f"/api/v2/superadmin/users/{zara}/toggle-active", headers=h).status_code == 404


def test_sign_in_as_is_one_switch(client, sa, test_store_id):
    """One switch, no view-only session (owner, 2026-12-02)."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        target = db.session.query(User).filter_by(store_id=test_store_id, role="admin").first().id
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    _staff(client, sa, "zara", rid)
    without = client.post(
        f"/api/v2/superadmin/impersonate/{target}", headers=_login(client, "zara"),
    )
    assert without.status_code == 403
    rid = _role(client, sa, "Sign in", ["sa_impersonate.update"])
    _staff(client, sa, "ali", rid)
    resp = client.post(
        f"/api/v2/superadmin/impersonate/{target}", headers=_login(client, "ali"),
    )
    assert resp.status_code == 200, resp.text
    claims = jwt.decode(resp.get_json()["token"], options={"verify_signature": False})
    assert claims["impersonator_role"] == "staff"
    assert "impersonation_mode" not in claims
    # The old two switches are gone from the grid.
    areas = client.get("/api/v2/superadmin/staff-areas", headers=sa).get_json()
    keys = [a["area"] for g in areas["groups"] for a in g["areas"]]
    assert "sa_impersonate_view" not in keys and "sa_impersonate_change" not in keys
    assert keys[-1] == "sa_impersonate"


def test_tickets_view_only_cannot_claim(client, sa):
    rid = _role(client, sa, "Tickets", ["sa_tickets.read"])
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    assert client.get("/api/v2/tickets/all", headers=h).status_code == 200
    assert client.post("/api/v2/tickets/1/claim", headers=h).status_code == 403


def test_every_staff_write_is_audited(client, sa):
    rid = _role(client, sa, "Stores", ["sa_stores.read"])
    sid = _staff(client, sa, "ali", rid)
    client.patch(f"/api/v2/superadmin/staff/{sid}", headers=sa, json={"full_name": "Ali K"})
    from api.Modules.Audit.Models import SuperadminAuditLog
    with db_session():
        actions = {r.action for r in db.session.query(SuperadminAuditLog).all()}
    assert {"staff_role_created", "staff_created", "staff_updated"} <= actions


# ── The Store tab (owner, 2026-12-02) ──────────────────────────


def _role_both(client, headers, name, grants, store_grants):
    resp = client.post(
        "/api/v2/superadmin/staff-roles", headers=headers,
        json={"name": name, "grants": grants, "store_grants": store_grants},
    )
    return resp


def _store_login(test_store_id, role="admin"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User).filter_by(
            store_id=test_store_id, role=role,
        ).first().id


def _employee(test_store_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(
            username="store-tab-emp@x.test",
            role="employee", full_name="Emp", store_id=test_store_id,
            is_active=True,
        )
        u.set_password(PASSWORD)
        db.session.add(u)
        db.session.commit()
        return int(u.id)


def _sign_in_as(client, headers, user_id):
    resp = client.post(f"/api/v2/superadmin/impersonate/{user_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.get_json()['token']}"}


def _daily(client, headers, sid):
    return client.get(
        f"/api/v2/daily/{sid}/period?from=2026-01-01&to=2026-01-02", headers=headers,
    ).status_code


def test_store_tab_is_saved_with_view_implied(client, sa):
    resp = _role_both(client, sa, "Books", ["sa_impersonate.update"], ["daily_book.update"])
    assert resp.status_code == 201, resp.text
    role = resp.get_json()["role"]
    assert role["store_grants"] == ["daily_book.read", "daily_book.update"]
    assert role["grants"] == ["sa_impersonate.update"]
    areas = client.get("/api/v2/superadmin/staff-areas", headers=sa).get_json()
    assert [a["area"] for a in areas["store_areas"]][:2] == ["transfers", "customers"]
    assert "daily_book.read" in areas["mine_store"]
    bad = _role_both(client, sa, "Bad", [], ["sa_stores.read"])
    assert bad.status_code == 422
    # Leaving store_grants out keeps the Store tab as it is.
    rid = role["id"]
    kept = client.put(
        f"/api/v2/superadmin/staff-roles/{rid}", headers=sa,
        json={"name": "Books 2", "grants": ["sa_impersonate.update"]},
    ).get_json()["role"]
    assert kept["store_grants"] == ["daily_book.read", "daily_book.update"]


def test_store_tab_ceiling(client, sa):
    rid = _role_both(client, sa, "Makers", [
        "sa_staff_roles.create", "sa_staff_roles.update",
    ], ["daily_book.read"]).get_json()["role"]["id"]
    _staff(client, sa, "ali", rid)
    h = _login(client, "ali")
    over = _role_both(client, h, "Too much", [], ["transfers.read"])
    assert over.status_code == 403
    ok = _role_both(client, h, "Books only", [], ["daily_book.read"])
    assert ok.status_code == 201, ok.text
    # The superadmin's role with a box ali lacks: ali's edit keeps it.
    other = _role_both(client, sa, "Wide", [], ["transfers.read", "daily_book.read"])
    oid = other.get_json()["role"]["id"]
    after = client.put(
        f"/api/v2/superadmin/staff-roles/{oid}", headers=h,
        json={"name": "Wide", "grants": [], "store_grants": []},
    ).get_json()["role"]
    assert after["store_grants"] == ["transfers.read"]


def test_signed_in_staff_get_only_the_store_tab(client, sa, test_store_id):
    rid = _role_both(
        client, sa, "Books", ["sa_impersonate.update"], ["daily_book.read"],
    ).get_json()["role"]["id"]
    _staff(client, sa, "ali", rid)
    admin = _store_login(test_store_id)
    h = _sign_in_as(client, _login(client, "ali"), admin)
    assert _daily(client, h, test_store_id) == 200
    # The admin may change settings; the Store tab does not allow it.
    assert client.get("/api/v2/admin/store-info", headers=h).status_code == 403
    perms = client.get("/api/v2/auth/session-status", headers=h).get_json()["permissions"]
    store_perms = [p for p in perms if p.split(".")[0] in ("daily_book", "settings", "transfers")]
    assert store_perms == ["daily_book.read"]
    # The superadmin's own sign-in has no such limit.
    full = _sign_in_as(client, sa, admin)
    assert client.get("/api/v2/admin/store-info", headers=full).status_code == 200


def test_store_tab_is_read_live(client, sa, test_store_id):
    rid = _role_both(
        client, sa, "Books", ["sa_impersonate.update"], ["daily_book.read"],
    ).get_json()["role"]["id"]
    _staff(client, sa, "ali", rid)
    h = _sign_in_as(client, _login(client, "ali"), _store_login(test_store_id))
    assert _daily(client, h, test_store_id) == 200
    client.put(
        f"/api/v2/superadmin/staff-roles/{rid}", headers=sa,
        json={"name": "Books", "grants": ["sa_impersonate.update"], "store_grants": []},
    )
    assert _daily(client, h, test_store_id) == 403


def test_signed_in_staff_never_exceed_the_login(client, sa, test_store_id):
    """"Common": the Store tab allows Settings, but the employee may
    not, so neither may the staff user signed in as them."""
    rid = _role_both(
        client, sa, "Wide", ["sa_impersonate.update"],
        ["settings.read", "daily_book.read"],
    ).get_json()["role"]["id"]
    _staff(client, sa, "ali", rid)
    h = _sign_in_as(client, _login(client, "ali"), _employee(test_store_id))
    assert client.get("/api/v2/admin/store-info", headers=h).status_code == 403
    assert _daily(client, h, test_store_id) == 200
