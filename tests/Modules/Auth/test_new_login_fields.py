"""Every new login is made with the same five fields, wherever it is
made (owner, 2026-12-06: "users jo ban rae Kahi per bhi sub ki form
field same rakho AUR address ko option rakhna. email toh lazmi required
ho"): full name and email required, phone and address optional,
password of 8 or more. The email is the sign-in name, and no other
login may already use it (as its email or as its username).

The four routes that make a login are pinned here: a store Admin
adding a user, the superadmin adding a staff login, the superadmin
adding a store (its first Admin), and public sign-up. The rules live
in ``api/Modules/Auth/Services/new_login.py``.
"""
from __future__ import annotations

import pytest

from api.Modules.Auth.Services.new_login import (
    NewLoginError, clean_new_login, email_in_use,
)
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

PASSWORD = "newlogin-pass-1"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


def _legacy_username_login(store_id, username):
    """An older login whose sign-in name is ``username`` and whose
    email column is blank (it predates email logins)."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(
            store_id=store_id, username=username, email="",
            full_name="Old Login", role="employee", is_active=True,
        )
        u.set_password(PASSWORD)
        db.session.add(u)
        db.session.commit()
        return int(u.id)


def _user(user_id):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, user_id)
        db.session.expunge(u)
        return u


def _user_by_username(username):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.query(User).filter_by(username=username).one()
        db.session.expunge(u)
        return u


# ── The rule itself ────────────────────────────────────────────


def test_clean_new_login_names_the_first_wrong_field(test_store_id):
    with db_session():
        cases = [
            (dict(full_name="  ", email="a@b.test"), 422, "full_name"),
            (dict(full_name="A" * 121, email="a@b.test"), 422, "full_name"),
            (dict(full_name="Amy", email="  "), 422, "email"),
            (dict(full_name="Amy", email=None), 422, "email"),
            (dict(full_name="Amy", email="not-an-email"), 422, "email"),
            (dict(full_name="Amy", email="ADMIN@test.com"), 409, "email"),
            (dict(full_name="Amy", email="a@b.test", phone="123"), 422, "phone"),
            (dict(full_name="Amy", email="a@b.test", address="x" * 256),
             422, "address"),
        ]
        for kwargs, status, field in cases:
            with pytest.raises(NewLoginError) as exc:
                clean_new_login(db.session, **kwargs)
            assert (exc.value.status, exc.value.field) == (status, field), kwargs
            assert isinstance(exc.value, ValueError)


def test_clean_new_login_trims_and_lowers(test_store_id):
    with db_session():
        who = clean_new_login(
            db.session, full_name="  Amy Lee ", email=" Amy@Shop.TEST ",
            phone=" (555) 123-4567 ", address=" 1 Main St ",
        )
    assert who.full_name == "Amy Lee"
    assert who.email == "amy@shop.test"
    assert who.phone == "(555) 123-4567"
    assert who.addr.address == "1 Main St"


def test_an_email_used_only_as_a_username_is_in_use(test_store_id):
    _legacy_username_login(test_store_id, "Old.Name@Shop.test")
    with db_session():
        assert email_in_use(db.session, "old.name@shop.test")
        assert not email_in_use(db.session, "")
        assert not email_in_use(db.session, "free@shop.test")


def test_a_deleted_logins_email_is_free_again(test_store_id):
    from api.Core.Clock import utc_now
    from api.Modules.Tenancy.Models import User
    uid = _legacy_username_login(test_store_id, "gone@shop.test")
    with db_session():
        db.session.get(User, uid).deleted_at = utc_now()
        db.session.commit()
        assert not email_in_use(db.session, "gone@shop.test")


# ── Store Admin adds a user: POST /admin/users ─────────────────


def _add_user(client, store_id, **body):
    payload = {
        "full_name": "New Cashier", "email": "new.cashier@shop.test",
        "password": PASSWORD, "role": "employee",
    }
    payload.update(body)
    return client.post(
        "/api/v2/admin/users", json=payload,
        headers=_h(login_admin(client, store_id)),
    )


@pytest.mark.parametrize("body,status,field", [
    ({"full_name": "   "}, 422, "full_name"),
    ({"email": "   "}, 422, "email"),
    ({"email": "admin@test.com"}, 409, "email"),   # the seeded admin's
    ({"phone": "12"}, 422, "phone"),
])
def test_store_user_form_refusals(client, test_store_id, body, status, field):
    resp = _add_user(client, test_store_id, **body)
    assert resp.status_code == status, resp.text
    assert field in resp.get_json()["detail"]["field_errors"]


def test_store_user_form_needs_name_email_and_8_char_password(
    client, test_store_id,
):
    token = login_admin(client, test_store_id)
    resp = client.post(
        "/api/v2/admin/users", headers=_h(token),
        json={"phone": "555-123-4567", "password": "short"},
    )
    assert resp.status_code == 422
    missing = {e["loc"][-1] for e in resp.get_json()["detail"]}
    assert {"full_name", "email", "password"} <= missing


def test_store_user_email_used_only_as_a_username_is_refused(
    client, test_store_id,
):
    _legacy_username_login(test_store_id, "legacy.name@shop.test")
    resp = _add_user(client, test_store_id, email="LEGACY.name@shop.test")
    assert resp.status_code == 409, resp.text
    assert resp.get_json()["detail"]["field_errors"]["email"] == (
        "Another login already uses this email."
    )


def test_store_user_phone_and_address_are_optional_and_saved(
    client, test_store_id,
):
    bare = _add_user(client, test_store_id, email="bare@shop.test")
    assert bare.status_code == 201, bare.text
    assert bare.get_json()["username"] == "bare@shop.test"
    assert (bare.get_json()["phone"], bare.get_json()["address"]) == ("", "")

    full = _add_user(
        client, test_store_id, email="full@shop.test",
        phone="(555) 765-4321", address="12 Elm St, Austin TX",
    )
    assert full.status_code == 201, full.text
    row = full.get_json()
    assert row["username"] == "full@shop.test"
    assert row["address"] == "12 Elm St, Austin TX"
    u = _user(row["id"])
    assert u.email == "full@shop.test"
    assert u.address == "12 Elm St, Austin TX"
    assert u.login_phone == "5557654321"

    # The address can be changed afterwards too.
    resp = client.patch(
        f"/api/v2/admin/users/{row['id']}", json={"address": "3 Oak Ave"},
        headers=_h(login_admin(client, test_store_id)),
    )
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["address"] == "3 Oak Ave"
    assert _user(row["id"]).address == "3 Oak Ave"


def test_two_logins_at_one_store_never_share_a_phone(client, test_store_id):
    """A phone also signs a store login in, so a second login at the
    same store with the same number (any formatting) is refused."""
    first = _add_user(
        client, test_store_id, email="ph.one@shop.test", phone="555-246-8101",
    )
    assert first.status_code == 201, first.text
    again = _add_user(
        client, test_store_id, email="ph.two@shop.test", phone="(555) 246 8101",
    )
    assert again.status_code == 409, again.text
    assert "phone" in again.get_json()["detail"]["field_errors"]


def test_create_store_user_service_raises_new_login_error(test_store_id):
    from api.Modules.Admin.Services.users import create_store_user
    with db_session():
        for kwargs, field in (
            (dict(full_name="", email="svc@shop.test"), "full_name"),
            (dict(full_name="Svc", email=""), "email"),
            (dict(full_name="Svc", email="", phone="555-123-4567"), "email"),
        ):
            with pytest.raises(NewLoginError) as exc:
                create_store_user(
                    db.session, store_id=test_store_id, password=PASSWORD,
                    **kwargs,
                )
            assert exc.value.field == field
        db.session.rollback()


# ── Superadmin adds a staff login: POST /superadmin/staff ──────


def _staff_role(client, sa):
    resp = client.post(
        "/api/v2/superadmin/staff-roles", headers=sa,
        json={"name": "Stores", "grants": ["sa_stores.read"]},
    )
    assert resp.status_code == 201, resp.text
    return resp.get_json()["role"]["id"]


def _add_staff(client, sa, role_id, **body):
    payload = {
        "full_name": "Sam Staff", "email": "sam@staff.test",
        "password": PASSWORD, "role_id": role_id,
    }
    payload.update(body)
    return client.post("/api/v2/superadmin/staff", headers=sa, json=payload)


@pytest.mark.parametrize("body,status,field", [
    ({"full_name": "   "}, 422, "full_name"),
    ({"email": "   "}, 422, "email"),
    ({"email": "Admin@Test.com"}, 409, "email"),   # a store login's
    ({"phone": "12"}, 422, "phone"),
])
def test_staff_form_refusals(client, sa, body, status, field):
    resp = _add_staff(client, sa, _staff_role(client, sa), **body)
    assert resp.status_code == status, resp.text
    assert field in resp.get_json()["detail"]["field_errors"]


def test_staff_form_has_no_username(client, sa):
    resp = _add_staff(client, sa, _staff_role(client, sa), username="sam")
    assert resp.status_code == 422
    assert any(e["loc"][-1] == "username" for e in resp.get_json()["detail"])


def test_staff_email_used_only_as_a_username_is_refused(
    client, sa, test_store_id,
):
    _legacy_username_login(test_store_id, "taken.name@staff.test")
    resp = _add_staff(
        client, sa, _staff_role(client, sa), email="taken.name@staff.test",
    )
    assert resp.status_code == 409, resp.text
    assert "email" in resp.get_json()["detail"]["field_errors"]


def test_staff_username_is_the_email_and_phone_address_are_saved(client, sa):
    rid = _staff_role(client, sa)
    resp = _add_staff(
        client, sa, rid, email=" Sam@Staff.TEST ",
        phone="555-222-3333", address="7 Pine Rd",
    )
    assert resp.status_code == 201, resp.text
    u = _user_by_username("sam@staff.test")
    assert u.email == "sam@staff.test"
    assert u.full_name == "Sam Staff"
    assert (u.phone, u.address) == ("555-222-3333", "7 Pine Rd")
    # Phone and address are optional.
    resp = _add_staff(client, sa, rid, email="bare@staff.test")
    assert resp.status_code == 201, resp.text
    bare = _user_by_username("bare@staff.test")
    assert (bare.phone or "", bare.address or "") == ("", "")


def test_create_staff_service_takes_no_username(client, sa):
    from api.Modules.Staff.Services import create_staff
    from api.Modules.Tenancy.Models import User
    rid = _staff_role(client, sa)
    with db_session():
        actor = db.session.query(User).filter_by(role="superadmin").first()
        with pytest.raises(TypeError):
            create_staff(  # type: ignore[call-arg]
                db.session, actor, username="sam", full_name="Sam",
                email="svc@staff.test", password=PASSWORD, role_id=rid,
            )
        user = create_staff(
            db.session, actor, full_name="Svc Staff",
            email="svc@staff.test", password=PASSWORD, role_id=rid,
        )
        assert user.username == "svc@staff.test"
        db.session.rollback()


# ── Superadmin adds a store: POST /superadmin/stores ───────────


def _add_store(client, sa, slug="five-fields", **body):
    payload = {
        "name": "Five Fields Mart", "slug": slug,
        "admin_name": "First Admin", "admin_email": f"admin@{slug}.test",
        "admin_password": PASSWORD,
    }
    payload.update(body)
    return client.post("/api/v2/superadmin/stores", headers=sa, json=payload)


@pytest.mark.parametrize("body,status,field", [
    ({"admin_name": "   "}, 422, "admin_name"),
    ({"admin_email": "   "}, 422, "admin_email"),
    ({"admin_email": "admin@test.com"}, 409, "admin_email"),
    ({"admin_phone": "12"}, 422, "admin_phone"),
])
def test_store_form_admin_refusals(client, sa, body, status, field):
    resp = _add_store(client, sa, **body)
    assert resp.status_code == status, resp.text
    assert resp.get_json()["detail"]["field"] == field
    from api.Modules.Tenancy.Models import Store
    with db_session():
        assert db.session.query(Store).filter_by(slug="five-fields").first() is None


def test_store_form_admin_email_used_only_as_a_username_is_refused(
    client, sa, test_store_id,
):
    _legacy_username_login(test_store_id, "old.admin@five.test")
    resp = _add_store(client, sa, admin_email="old.admin@five.test")
    assert resp.status_code == 409, resp.text
    assert resp.get_json()["detail"]["field"] == "admin_email"


def test_store_form_needs_admin_name_email_and_8_char_password(client, sa):
    resp = client.post("/api/v2/superadmin/stores", headers=sa, json={
        "name": "Bare", "slug": "bare-store", "admin_password": "short",
    })
    assert resp.status_code == 422
    missing = {e["loc"][-1] for e in resp.get_json()["detail"]}
    assert {"admin_name", "admin_email", "admin_password"} <= missing
    resp = _add_store(client, sa, admin_username="admin")
    assert resp.status_code == 422


def test_store_admin_username_is_the_email_and_phone_address_are_saved(
    client, sa,
):
    resp = _add_store(
        client, sa, admin_email="Boss@Five-Fields.test",
        admin_phone="(555) 444-1111", admin_address="9 Cedar Ln",
    )
    assert resp.status_code == 201, resp.text
    u = _user_by_username("boss@five-fields.test")
    assert u.email == "boss@five-fields.test"
    assert u.full_name == "First Admin"
    assert u.role == "admin"
    assert u.address == "9 Cedar Ln"
    assert u.login_phone == "5554441111"
    assert u.check_password(PASSWORD)
    # Phone and address are optional.
    resp = _add_store(client, sa, slug="bare-fields")
    assert resp.status_code == 201, resp.text
    bare = _user_by_username("admin@bare-fields.test")
    assert (bare.phone or "", bare.address or "") == ("", "")


# ── Public sign-up: POST /auth/signup ──────────────────────────


def _signup(client, **body):
    payload = {
        "store_name": "Signup Mart", "full_name": "Sign Up Owner",
        "email": "signup@mart.test", "password": PASSWORD,
    }
    payload.update(body)
    return client.post("/api/v2/auth/signup", json=payload)


@pytest.mark.parametrize("body,status,field", [
    ({"full_name": "   "}, 422, "full_name"),
    ({"email": "   "}, 422, "email"),
    ({"email": "Admin@test.com"}, 409, "email"),
    ({"phone": "12"}, 422, "phone"),
])
def test_signup_refusals(client, test_store_id, body, status, field):
    resp = _signup(client, **body)
    assert resp.status_code == status, resp.text
    assert resp.get_json()["detail"]["field"] == field


def test_signup_needs_a_full_name(client):
    payload = {
        "store_name": "Signup Mart", "email": "signup@mart.test",
        "password": PASSWORD,
    }
    resp = client.post("/api/v2/auth/signup", json=payload)
    assert resp.status_code == 422
    assert any(e["loc"][-1] == "full_name" for e in resp.get_json()["detail"])


def test_signup_email_used_only_as_a_username_is_refused(client, test_store_id):
    _legacy_username_login(test_store_id, "legacy.owner@mart.test")
    resp = _signup(client, email="legacy.owner@mart.test")
    assert resp.status_code == 409, resp.text
    assert resp.get_json()["detail"]["field"] == "email"


def test_signup_saves_the_name_phone_and_address(client):
    resp = _signup(
        client, phone="555-888-9999", address="4 Birch Way",
    )
    assert resp.status_code == 201, resp.text
    assert resp.get_json()["username"] == "signup@mart.test"
    u = _user_by_username("signup@mart.test")
    assert u.full_name == "Sign Up Owner"
    assert u.address == "4 Birch Way"
    assert u.login_phone == "5558889999"


def test_signup_phone_and_address_are_optional(client):
    resp = _signup(client, email="bare.signup@mart.test")
    assert resp.status_code == 201, resp.text
    u = _user_by_username("bare.signup@mart.test")
    assert (u.phone or "", u.address or "") == ("", "")
