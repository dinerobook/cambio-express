"""Store invites (owner, 2026-12-04 / 2026-12-08): a store brings
someone in by inviting their email with a role.

Pinned (``api/Modules/Auth/INVARIANTS.md``, "Store invites"):

* who may invite: Users Add, an Admin invite only from Admin rank, a
  saved role only within the inviter's own boxes; the answer never
  says whether the email has a login; a person already here is 409;
* a new invite to the same email replaces the open one; the store
  lists and cancels its open invites;
* an email with a login: the invite is in that person's bell (even
  where the store's bell is off, never dismissed) and on
  ``GET /auth/invites``; accepting makes them a member with the role's
  boxes at that store only; nobody else can answer it; a "Sign in as"
  session cannot answer it; declined / cancelled / expired / used
  invites cannot be accepted;
* any other email: the sign-up link looks the invite up and makes the
  login in the store with the role, signed in, once;
* roles: a member holding a saved role counts as holding it (no
  delete, edits reach them), deleting a role cancels its open invites;
* the store lists the people from other stores, changes their role
  (sessions end) and removes them, never the last Admin;
* the superadmin invites from the store's page (owner, 2026-12-09):
  the store's Admin or one of its saved roles, Users Edit, audited,
  from "DineroBook"; it lists and cancels the store's invites;
* an invite lasts three days.
"""
from datetime import timedelta

import jwt as _jwt
import pytest

from api.Core.Clock import utc_now
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sent(monkeypatch):
    """Capture the invite emails instead of queueing them."""
    calls: list[tuple] = []

    def fake_enqueue(fn, *args, **kwargs):
        if fn.__name__ == "send_store_invite_email":
            calls.append((fn.__name__, args))
        return None

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    return calls


def _make_store(slug, name):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=name, slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _make_login(store_id, email, role="employee"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=email, full_name=email,
                 email=email, role=role, is_active=True)
        u.set_password("x")
        db.session.add(u)
        db.session.commit()
        return u.id


def _role(client, tok, name, matrix):
    r = client.post("/api/v2/admin/roles", headers=_h(tok),
                    json={"name": name, "matrix": matrix})
    assert r.status_code == 201, r.text
    return r.get_json()["id"]


def _invite(client, tok, email, role="employee", store_role_id=None):
    return client.post(
        "/api/v2/admin/invites", headers=_h(tok),
        json={"email": email, "role": role, "store_role_id": store_role_id},
    )


def _token_of(sent):
    name, args = sent[-1]
    assert name == "send_store_invite_email"
    return args[1]


def _bob(other_store=None):
    """bob@b.com, an employee whose own store is another store."""
    sid = other_store or _make_store("store-b", "Store B")
    return sid, _make_login(sid, "bob@b.com")


# ── Sending ──────────────────────────────────────────────────────


def test_an_admin_invites_and_the_answer_hides_whether_the_email_has_a_login(
    client, test_store_id, sent,
):
    tok = login_admin(client, test_store_id)
    rid = _role(client, tok, "Viewer", {"reports": {"read": True}})
    _bob()
    known = _invite(client, tok, "BOB@b.com ", store_role_id=rid)
    unknown = _invite(client, tok, "new@x.com", store_role_id=rid)
    assert known.status_code == unknown.status_code == 201, known.text
    a, b = known.get_json(), unknown.get_json()
    assert a["email"] == "bob@b.com" and a["role_name"] == "Viewer"
    assert set(a) == set(b) and a["status"] == b["status"] == "pending"
    assert len(sent) == 2
    from api.Modules.Tenancy.Models import StoreInvite
    with db_session():
        row = db.session.query(StoreInvite).filter_by(email="bob@b.com").one()
        # Only the hash is kept.
        assert row.token_hash != _token_of(sent)
        assert len(row.token_hash) == 64
        # Three days (owner, 2026-12-09).
        assert (row.expires_at - row.created_at) == timedelta(days=3)


def test_invite_refusals(client, test_store_id, sent):
    tok = login_admin(client, test_store_id)
    assert _invite(client, tok, "not-an-email").status_code == 422
    # An employee invite needs a saved role.
    r = _invite(client, tok, "a@x.com")
    assert r.status_code == 422
    assert r.get_json()["detail"]["field_errors"]["role"]
    assert _invite(client, tok, "a@x.com", store_role_id=99999).status_code == 404
    # Someone already working here.
    assert _invite(client, tok, "admin@test.com", role="admin").status_code == 409
    assert sent == []


def test_an_employee_cannot_invite_an_admin_or_beyond_their_boxes(
    client, test_store_id, sent,
):
    from api.Core.Permissions import set_user_permissions
    admin = login_admin(client, test_store_id)
    wide = _role(client, admin, "Wide", {"transfers": {"read": True}})
    narrow = _role(client, admin, "Narrow", {"users": {"read": True}})
    uid = _make_login(test_store_id, "lead@x.com")
    set_user_permissions(test_store_id, uid, {
        "users": {"create": True, "read": True, "update": True},
    })
    tok = login_employee(client, test_store_id, "lead@x.com")
    assert _invite(client, tok, "z@x.com", role="admin").status_code == 403
    r = _invite(client, tok, "z@x.com", store_role_id=wide)
    assert r.status_code == 403 and "transfers.read" in r.get_json()["detail"]
    assert _invite(client, tok, "z@x.com", store_role_id=narrow).status_code == 201


def test_no_users_add_no_invite(client, test_store_id, sent):
    from api.Core.Permissions import set_user_permissions
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Viewer", {"reports": {"read": True}})
    uid = _make_login(test_store_id, "plain@x.com")
    set_user_permissions(test_store_id, uid, {"users": {"read": True}})
    tok = login_employee(client, test_store_id, "plain@x.com")
    assert _invite(client, tok, "z@x.com", store_role_id=rid).status_code == 403
    assert client.get("/api/v2/admin/invites", headers=_h(tok)).status_code == 200


def test_a_new_invite_replaces_the_open_one_and_the_store_cancels(
    client, test_store_id, sent,
):
    tok = login_admin(client, test_store_id)
    rid = _role(client, tok, "Viewer", {"reports": {"read": True}})
    first = _invite(client, tok, "new@x.com", store_role_id=rid).get_json()
    old_token = _token_of(sent)
    second = _invite(client, tok, "new@x.com", role="admin").get_json()
    rows = client.get("/api/v2/admin/invites", headers=_h(tok)).get_json()["rows"]
    assert [r["id"] for r in rows] == [second["id"]]
    assert rows[0]["role"] == "admin" and rows[0]["invited_by_name"]
    gone = client.post("/api/v2/auth/invites/look-up", json={"token": old_token})
    assert gone.get_json()["status"] == "cancelled"
    assert first["id"] != second["id"]
    assert client.delete(f"/api/v2/admin/invites/{second['id']}",
                         headers=_h(tok)).status_code == 200
    assert client.get("/api/v2/admin/invites",
                      headers=_h(tok)).get_json()["rows"] == []
    # Another store's invite is not ours to cancel.
    other = _make_store("store-c", "Store C")
    _make_login(other, "boss@c.com", role="admin")
    from api.Modules.Admin.Services.starter_roles import seed_starter_roles
    with db_session():
        seed_starter_roles(db.session, other)
        db.session.commit()
    boss = login_employee(client, other, "boss@c.com")
    theirs = _invite(client, boss, "q@x.com", role="admin").get_json()
    assert client.delete(f"/api/v2/admin/invites/{theirs['id']}",
                         headers=_h(tok)).status_code == 404


# ── An email that has a login ────────────────────────────────────


def test_an_existing_login_accepts_from_the_bell_and_works_there_with_the_role(
    client, test_store_id, sent,
):
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Viewer", {"reports": {"read": True}})
    b_store, bob_id = _bob()
    _invite(client, admin, "bob@b.com", store_role_id=rid)
    bob = login_employee(client, b_store, "bob@b.com")

    # The bell has it even though Store B never turned its bell on.
    bell = client.get("/api/v2/notifications/bell", headers=_h(bob)).get_json()
    assert bell["enabled"] is True
    assert [i["kind"] for i in bell["items"]] == ["store_invite.pending"]
    # It goes when answered, not by a dismiss.
    assert client.post(
        "/api/v2/notifications/bell/dismiss", headers=_h(bob),
        json={"key": "store_invite.pending"},
    ).status_code in (404, 422)

    mine = client.get("/api/v2/auth/invites", headers=_h(bob)).get_json()["rows"]
    assert len(mine) == 1
    assert mine[0]["store_name"] == "Test Store"
    assert mine[0]["role_name"] == "Viewer"
    ok = client.post(f"/api/v2/auth/invites/{mine[0]['id']}/accept",
                     headers=_h(bob))
    assert ok.status_code == 200, ok.text
    assert ok.get_json() == {"store_id": test_store_id, "store_name": "Test Store"}

    # Gone from the bell and the list; the store is on their list.
    assert client.get("/api/v2/auth/invites", headers=_h(bob)).get_json()["rows"] == []
    stores = client.get("/api/v2/auth/my-stores", headers=_h(bob)).get_json()["stores"]
    assert {s["store_id"] for s in stores} == {b_store, test_store_id}

    # At the new store they hold exactly the role's boxes.
    sw = client.post("/api/v2/auth/switch-store", headers=_h(bob),
                     json={"store_id": test_store_id})
    assert sw.status_code == 200, sw.text
    perms = set(sw.get_json()["permissions"])
    assert "reports.read" in perms
    assert "transfers.read" not in perms
    assert sw.get_json()["role"] == "employee"
    # Their own store is untouched.
    from api.Core.Permissions import user_has_custom_permissions
    assert not user_has_custom_permissions(bob_id, b_store)

    # The store sees them on Employees, like everybody else.
    login = _from_other_stores(client, admin)[bob_id]
    assert (login["role"], login["store_role_name"]) == ("employee", "Viewer")
    assert login["can_manage"] is True


def test_only_the_invited_person_can_answer(client, test_store_id, sent):
    admin = login_admin(client, test_store_id)
    b_store, _ = _bob()
    invite = _invite(client, admin, "bob@b.com", role="admin").get_json()
    eve_id = _make_login(b_store, "eve@b.com")
    eve = login_employee(client, b_store, "eve@b.com")
    assert client.get("/api/v2/auth/invites", headers=_h(eve)).get_json()["rows"] == []
    for verb in ("accept", "decline"):
        assert client.post(f"/api/v2/auth/invites/{invite['id']}/{verb}",
                           headers=_h(eve)).status_code == 404
    # A "Sign in as" session may look but not answer.
    sa = login_superadmin(client)
    from api.Modules.Tenancy.Models import User
    with db_session():
        bob_id = db.session.query(User).filter_by(username="bob@b.com").one().id
    imp = client.post(f"/api/v2/superadmin/impersonate/{bob_id}", headers=_h(sa))
    token = imp.get_json()["token"]
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(token)).status_code == 403
    assert eve_id


def test_declined_cancelled_and_expired_invites_cannot_be_accepted(
    client, test_store_id, sent,
):
    from api.Modules.Tenancy.Models import StoreInvite
    admin = login_admin(client, test_store_id)
    b_store, _ = _bob()
    first = _invite(client, admin, "bob@b.com", role="admin").get_json()
    bob = login_employee(client, b_store, "bob@b.com")
    assert client.post(f"/api/v2/auth/invites/{first['id']}/decline",
                       headers=_h(bob)).status_code == 200
    assert client.post(f"/api/v2/auth/invites/{first['id']}/accept",
                       headers=_h(bob)).status_code == 410
    second = _invite(client, admin, "bob@b.com", role="admin").get_json()
    with db_session():
        row = db.session.get(StoreInvite, second["id"])
        row.expires_at = utc_now() - timedelta(minutes=1)
        db.session.commit()
    assert client.get("/api/v2/auth/invites", headers=_h(bob)).get_json()["rows"] == []
    assert client.post(f"/api/v2/auth/invites/{second['id']}/accept",
                       headers=_h(bob)).status_code == 410
    rows = client.get("/api/v2/admin/invites", headers=_h(admin)).get_json()["rows"]
    assert rows[0]["status"] == "expired"
    third = _invite(client, admin, "bob@b.com", role="admin").get_json()
    client.delete(f"/api/v2/admin/invites/{third['id']}", headers=_h(admin))
    assert client.post(f"/api/v2/auth/invites/{third['id']}/accept",
                       headers=_h(bob)).status_code == 410


def test_an_admin_invite_makes_an_admin_member(client, test_store_id, sent):
    admin = login_admin(client, test_store_id)
    b_store, bob_id = _bob()
    invite = _invite(client, admin, "bob@b.com", role="admin").get_json()
    bob = login_employee(client, b_store, "bob@b.com")
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(bob)).status_code == 200
    from api.Modules.Auth.Services.members import store_admin_ids
    with db_session():
        assert bob_id in store_admin_ids(db.session, test_store_id)


# ── An email with no login: the sign-up link ─────────────────────


def test_the_sign_up_link_makes_the_login_in_the_store_once(
    client, test_store_id, sent,
):
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Viewer", {"reports": {"read": True}})
    _invite(client, admin, "new@x.com", store_role_id=rid)
    token = _token_of(sent)

    look = client.post("/api/v2/auth/invites/look-up", json={"token": token})
    assert look.status_code == 200
    assert look.get_json() == {
        "status": "pending", "store_name": "Test Store", "role": "employee",
        "role_name": "Viewer", "email": "new@x.com", "has_login": False,
        # No employee record named: nothing to start the form from.
        "full_name": "", "phone": "", "address_line1": "", "address_line2": "",
        "city": "", "state": "", "zip_code": "",
    }
    assert client.post("/api/v2/auth/invites/look-up",
                       json={"token": "nope"}).status_code == 404

    body = {"token": token, "full_name": "New Person", "phone": "",
            "password": "longpass1", "confirm_password": "longpass1"}
    bad = client.post("/api/v2/auth/invites/join",
                      json={**body, "confirm_password": "other-pass"})
    assert bad.status_code == 422
    assert client.post("/api/v2/auth/invites/join",
                       json={**body, "full_name": " "}).status_code == 422

    made = client.post("/api/v2/auth/invites/join", json=body)
    assert made.status_code == 201, made.text
    out = made.get_json()
    assert out["store_id"] == test_store_id and out["role"] == "employee"
    assert "reports.read" in out["permissions"]
    assert "transfers.read" not in out["permissions"]
    assert "db_access_token" in made.headers.get("set-cookie", "")
    claims = _jwt.decode(out["access_token"], options={"verify_signature": False})
    assert claims["sub"] == str(out["user_id"])

    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, out["user_id"])
        assert u.email == "new@x.com" and u.store_id == test_store_id
        assert u.store_role_id == rid
    # Single use.
    again = client.post("/api/v2/auth/invites/join", json=body)
    assert again.status_code == 410
    assert client.post("/api/v2/auth/invites/look-up",
                       json={"token": token}).get_json()["status"] == "accepted"
    # The new login signs in with the email.
    from tests.conftest import _starlette_client
    _starlette_client.cookies.clear()
    assert login_employee(client, test_store_id, "new@x.com", "longpass1")


def test_the_sign_up_link_refuses_an_email_that_has_a_login_by_now(
    client, test_store_id, sent,
):
    admin = login_admin(client, test_store_id)
    _invite(client, admin, "late@x.com", role="admin")
    token = _token_of(sent)
    other = _make_store("store-d", "Store D")
    _make_login(other, "late@x.com")
    look = client.post("/api/v2/auth/invites/look-up", json={"token": token})
    assert look.get_json()["has_login"] is True
    r = client.post("/api/v2/auth/invites/join", json={
        "token": token, "full_name": "Late", "password": "longpass1",
        "confirm_password": "longpass1",
    })
    assert r.status_code == 409
    assert r.get_json()["detail"]["field"] == "email"


# ── Roles and the people from other stores ───────────────────────


def _from_other_stores(client, tok):
    """``{user id: login}`` of the people whose own store is another."""
    r = client.get("/api/v2/admin/employees", headers=_h(tok))
    assert r.status_code == 200, r.text
    logins = [e["login"] for e in r.get_json()["rows"] if e["login"]]
    return {u["user_id"]: u for u in logins if u["from_other_store"]}


def _bob_member(client, admin, rid):
    b_store, bob_id = _bob()
    invite = _invite(client, admin, "bob@b.com", store_role_id=rid).get_json()
    bob = login_employee(client, b_store, "bob@b.com")
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(bob)).status_code == 200
    return b_store, bob_id


def test_a_member_holding_a_role_counts_and_follows_its_edits(
    client, test_store_id, sent,
):
    from api.Core.Permissions import resolve_user_grants
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Viewer", {"reports": {"read": True}})
    _, bob_id = _bob_member(client, admin, rid)
    roles = client.get("/api/v2/admin/roles", headers=_h(admin)).get_json()
    viewer = next(r for r in roles["roles"] if r["id"] == rid)
    assert viewer["member_count"] == 1
    names = client.get(f"/api/v2/admin/roles/{rid}/members",
                       headers=_h(admin)).get_json()["members"]
    assert [m["id"] for m in names] == [bob_id]
    assert client.delete(f"/api/v2/admin/roles/{rid}",
                         headers=_h(admin)).status_code == 409
    r = client.put(f"/api/v2/admin/roles/{rid}", headers=_h(admin),
                     json={"matrix": {"reports": {"read": True},
                                      "monthly": {"read": True}}})
    assert r.status_code == 200, r.text
    grants = resolve_user_grants(bob_id, "employee", test_store_id)
    assert ("monthly", "read") in grants


def test_deleting_a_role_cancels_its_open_invites(client, test_store_id, sent):
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Temp", {"reports": {"read": True}})
    _invite(client, admin, "new@x.com", store_role_id=rid)
    token = _token_of(sent)
    assert client.delete(f"/api/v2/admin/roles/{rid}",
                         headers=_h(admin)).status_code == 200
    assert client.post("/api/v2/auth/invites/look-up",
                       json={"token": token}).get_json()["status"] == "cancelled"


def test_the_store_changes_and_removes_a_member(client, test_store_id, sent):
    from api.Core.Permissions import resolve_user_grants
    admin = login_admin(client, test_store_id)
    viewer = _role(client, admin, "Viewer", {"reports": {"read": True}})
    teller = _role(client, admin, "Teller", {"transfers": {"read": True}})
    b_store, bob_id = _bob_member(client, admin, viewer)
    r = client.patch(f"/api/v2/admin/members/{bob_id}", headers=_h(admin),
                     json={"role": "employee", "store_role_id": teller})
    assert r.status_code == 200, r.text
    grants = resolve_user_grants(bob_id, "employee", test_store_id)
    assert ("transfers", "read") in grants and ("reports", "read") not in grants
    assert client.patch(f"/api/v2/admin/members/{bob_id}", headers=_h(admin),
                        json={"role": "employee"}).status_code == 422
    assert client.delete(f"/api/v2/admin/members/{bob_id}",
                         headers=_h(admin)).status_code == 200
    assert _from_other_stores(client, admin) == {}
    # Their own store still works; this one is off their list.
    bob = login_employee(client, b_store, "bob@b.com")
    stores = client.get("/api/v2/auth/my-stores", headers=_h(bob))
    assert stores.status_code in (200, 403)
    if stores.status_code == 200:
        assert test_store_id not in {
            s["store_id"] for s in stores.get_json()["stores"]
        }
    # A user who is not a member here is a 404.
    assert client.delete(f"/api/v2/admin/members/{bob_id}",
                         headers=_h(admin)).status_code == 404


def test_an_employee_cannot_change_a_member_beyond_their_boxes(
    client, test_store_id, sent,
):
    from api.Core.Permissions import set_user_permissions
    admin = login_admin(client, test_store_id)
    teller = _role(client, admin, "Teller", {"transfers": {"read": True}})
    _, bob_id = _bob_member(client, admin, teller)
    uid = _make_login(test_store_id, "lead@x.com")
    set_user_permissions(test_store_id, uid, {
        "users": {"create": True, "read": True, "update": True},
    })
    lead = login_employee(client, test_store_id, "lead@x.com")
    assert _from_other_stores(client, lead)[bob_id]["can_manage"] is False
    assert client.delete(f"/api/v2/admin/members/{bob_id}",
                         headers=_h(lead)).status_code == 403


def test_the_last_admin_from_another_store_cannot_be_removed_here(
    client, test_store_id, sent,
):
    """Store E's only Admin is a member (their own store is B): the
    store side cannot take that away."""
    e_store = _make_store("store-e", "Store E")
    b_store, bob_id = _bob()
    from api.Modules.Auth.Services.members import add_member
    from api.Modules.Tenancy.Models import User
    with db_session():
        bob = db.session.get(User, bob_id)
        add_member(db.session, bob, e_store, "admin", added_by=None)
        db.session.commit()
        from api.Modules.Admin.Services.people_at_start import (
            give_every_login_a_record,
        )
        give_every_login_a_record(db.session)
    _make_login(e_store, "clerk@e.com")
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User as U
    with db_session():
        clerk = db.session.query(U).filter_by(username="clerk@e.com").one().id
    set_user_permissions(e_store, clerk, {
        "users": {"create": True, "read": True, "update": True},
    })
    tok = login_employee(client, e_store, "clerk@e.com")
    assert _from_other_stores(client, tok)[bob_id]["is_last_admin"] is True
    r = client.delete(f"/api/v2/admin/members/{bob_id}", headers=_h(tok))
    assert r.status_code in (403, 409)
    assert b_store


def test_retention_lists_invites():
    from api.Modules.Billing.Services import STORE_OWNED_MODELS
    assert STORE_OWNED_MODELS.index("StoreInvite") < STORE_OWNED_MODELS.index("StoreRole")
    assert STORE_OWNED_MODELS.index("StoreInvite") < STORE_OWNED_MODELS.index("User")


# ── The email on a login is not proof: the bell needs the bound login ──


def _set_email(user_id, email):
    from api.Modules.Tenancy.Models import User
    with db_session():
        db.session.get(User, user_id).email = email
        db.session.commit()


def test_a_login_that_types_the_invited_address_later_does_not_get_it(
    client, test_store_id, sent,
):
    """The store invites new@x.com (no login yet). Someone at another
    store types that address on their profile: the invite is not in
    their bell or list and the id does not accept for them."""
    admin = login_admin(client, test_store_id)
    invite = _invite(client, admin, "new@x.com", role="admin").get_json()
    b_store, eve_id = _bob()
    _set_email(eve_id, "new@x.com")
    eve = login_employee(client, b_store, "bob@b.com")
    assert client.get("/api/v2/auth/invites", headers=_h(eve)).get_json()["rows"] == []
    bell = client.get("/api/v2/notifications/bell", headers=_h(eve)).get_json()
    assert bell["items"] == []
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(eve)).status_code == 404


def test_two_logins_with_the_address_means_only_the_link_accepts(
    client, test_store_id, sent,
):
    admin = login_admin(client, test_store_id)
    b_store, bob_id = _bob()
    other = _make_login(b_store, "twin@b.com")
    _set_email(other, "bob@b.com")
    invite = _invite(client, admin, "bob@b.com", role="admin").get_json()
    token = _token_of(sent)
    bob = login_employee(client, b_store, "bob@b.com")
    assert client.get("/api/v2/auth/invites", headers=_h(bob)).get_json()["rows"] == []
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(bob)).status_code == 404
    ok = client.post("/api/v2/auth/invites/accept-link", headers=_h(bob),
                     json={"token": token})
    assert ok.status_code == 200, ok.text
    from api.Modules.Auth.Services.members import store_admin_ids
    with db_session():
        assert bob_id in store_admin_ids(db.session, test_store_id)


def test_the_link_accepts_only_for_the_invited_email_and_only_the_person(
    client, test_store_id, sent,
):
    admin = login_admin(client, test_store_id)
    b_store, bob_id = _bob()
    _invite(client, admin, "bob@b.com", role="admin")
    token = _token_of(sent)
    _make_login(b_store, "eve@b.com")
    eve = login_employee(client, b_store, "eve@b.com")
    r = client.post("/api/v2/auth/invites/accept-link", headers=_h(eve),
                    json={"token": token})
    assert r.status_code == 403
    assert client.post("/api/v2/auth/invites/accept-link", headers=_h(eve),
                       json={"token": "nope"}).status_code == 404
    sa = login_superadmin(client)
    imp = client.post(f"/api/v2/superadmin/impersonate/{bob_id}", headers=_h(sa))
    assert client.post("/api/v2/auth/invites/accept-link",
                       headers=_h(imp.get_json()["token"]),
                       json={"token": token}).status_code == 403
    bob = login_employee(client, b_store, "bob@b.com")
    assert client.post("/api/v2/auth/invites/accept-link", headers=_h(bob),
                       json={"token": token}).status_code == 200
    # Single use.
    assert client.post("/api/v2/auth/invites/accept-link", headers=_h(bob),
                       json={"token": token}).status_code == 410


# ── From the superadmin's store page (owner, 2026-12-09) ─────────


def _sa_invite(client, tok, store_id, email, role="employee", store_role_id=None):
    return client.post(
        f"/api/v2/superadmin/stores/{store_id}/invites", headers=_h(tok),
        json={"email": email, "role": role, "store_role_id": store_role_id},
    )


def test_the_superadmin_invites_from_the_store_page_and_the_person_accepts(
    client, test_store_id, sent,
):
    from api.Modules.Audit.Models import SuperadminAuditLog
    admin = login_admin(client, test_store_id)
    rid = _role(client, admin, "Viewer", {"reports": {"read": True}})
    b_store, bob_id = _bob()
    sa = login_superadmin(client)

    r = _sa_invite(client, sa, test_store_id, "bob@b.com", store_role_id=rid)
    assert r.status_code == 201, r.text
    row = r.get_json()
    assert row["role_name"] == "Viewer"
    # From the platform, it says DineroBook, never a staff name.
    assert row["invited_by_name"] == "DineroBook"
    assert len(sent) == 1
    # The store and the superadmin see the same open invite.
    listed = client.get(f"/api/v2/superadmin/stores/{test_store_id}/invites",
                        headers=_h(sa)).get_json()["rows"]
    assert [i["id"] for i in listed] == [row["id"]]
    store_side = client.get("/api/v2/admin/invites", headers=_h(admin)).get_json()["rows"]
    assert [i["id"] for i in store_side] == [row["id"]]
    with db_session():
        assert db.session.query(SuperadminAuditLog).filter_by(
            action="store_invite_sent").count() == 1

    # Bob already has a login: it is in his bell; he approves it.
    bob = login_employee(client, b_store, "bob@b.com")
    mine = client.get("/api/v2/auth/invites", headers=_h(bob)).get_json()["rows"]
    assert [(m["id"], m["invited_by_name"]) for m in mine] == [(row["id"], "DineroBook")]
    assert client.post(f"/api/v2/auth/invites/{row['id']}/accept",
                       headers=_h(bob)).status_code == 200
    members = client.get(f"/api/v2/superadmin/stores/{test_store_id}/members",
                         headers=_h(sa)).get_json()["rows"]
    assert [(m["user_id"], m["store_role_name"]) for m in members] == [(bob_id, "Viewer")]


def test_superadmin_invite_refusals(client, test_store_id, sent):
    from api.Modules.Admin.Services.roles import create_role
    other = _make_store("store-sa-x", "Elsewhere")
    with db_session():
        foreign = create_role(db.session, other, name="Theirs",
                              matrix={"reports": {"read": True}}, created_by=None)
        db.session.commit()
        foreign_id = foreign.id
    sa = login_superadmin(client)
    # An employee needs one of THIS store's roles.
    no_role = _sa_invite(client, sa, test_store_id, "a@x.com")
    assert no_role.status_code == 422
    assert no_role.get_json()["detail"]["field_errors"]["role"]
    assert _sa_invite(client, sa, test_store_id, "a@x.com",
                      store_role_id=foreign_id).status_code == 404
    assert _sa_invite(client, sa, 999999, "a@x.com", role="admin").status_code == 404
    assert _sa_invite(client, sa, test_store_id, "bad", role="admin").status_code == 422
    # Someone already working there.
    assert _sa_invite(client, sa, test_store_id, "admin@test.com",
                      role="admin").status_code == 409
    # A store's own Admin cannot use the platform's route.
    admin = login_admin(client, test_store_id)
    assert _sa_invite(client, admin, test_store_id, "a@x.com",
                      role="admin").status_code == 403
    assert client.get(f"/api/v2/superadmin/stores/{test_store_id}/invites",
                      headers=_h(admin)).status_code == 403
    assert sent == []


def test_the_superadmin_cancels_a_store_invite(client, test_store_id, sent):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sa = login_superadmin(client)
    row = _sa_invite(client, sa, test_store_id, "new@x.com", role="admin").get_json()
    other = _make_store("store-sa-c", "Other")
    # Only through the store it belongs to.
    assert client.delete(f"/api/v2/superadmin/stores/{other}/invites/{row['id']}",
                         headers=_h(sa)).status_code == 404
    assert client.delete(
        f"/api/v2/superadmin/stores/{test_store_id}/invites/{row['id']}",
        headers=_h(sa),
    ).status_code == 200
    assert client.get(f"/api/v2/superadmin/stores/{test_store_id}/invites",
                      headers=_h(sa)).get_json()["rows"] == []
    with db_session():
        assert db.session.query(SuperadminAuditLog).filter_by(
            action="store_invite_cancelled").count() == 1
    # The link stops too.
    assert client.post("/api/v2/auth/invites/look-up",
                       json={"token": _token_of(sent)}).get_json()["status"] == "cancelled"


def test_inviter_label_says_dinerobook_for_the_platform():
    from types import SimpleNamespace
    from api.Modules.Auth.Services.invites import inviter_label
    assert inviter_label(SimpleNamespace(id=1, role="superadmin", full_name="P", username="p")) == "DineroBook"
    assert inviter_label(SimpleNamespace(id=2, role="staff", full_name="S", username="s")) == "DineroBook"
    assert inviter_label(SimpleNamespace(id=3, role="admin", full_name="Ana", username="a")) == "Ana"
    assert inviter_label(None) == ""
