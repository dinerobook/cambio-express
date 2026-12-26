"""Signing in to the Check Desk Windows app (``app: "check_desk"``),
which is check cashing only — ``api/Modules/Auth/Services/desk_login.py``,
Auth INVARIANTS "Signing in to Check Desk".

Pinned here: with check cashing off for the store the sign-in does not
go through and says so (no token, no cookie, no sign-in counted); on,
it does, for whoever holds ``check_cashing.read`` there; someone who
works at more stores lands in the one that has check cashing; a
platform login and a closed store are refused; a wrong password learns
nothing new; and the back office sign-in (no ``app``) is untouched.
"""
import pytest

from tests._app import db, db_session
from tests.conftest import _starlette_client
from tests.Modules.Auth.test_login_totp_flow import _make_enrolled_superadmin
from tests.Modules.CheckCashing.test_check_cashing import (
    _employee, _flag, _new_store,
)

LOGIN = "/api/v2/auth/login-cross-store"
AT_STORE = "/api/v2/auth/login"
PW = "testpass123!"
NOT_ON = "Check cashing is not available for this store. Contact DineroBook to add it."
NO_ACCESS = "Your login cannot use check cashing. Ask your store's Admin to give you access."
CASHIER = {"check_cashing": {"create": True, "read": True, "update": True}}


def _sign_in(client, username, password=PW, app="check_desk", **more):
    body = {"username": username, "password": password, **more}
    if app:
        body["app"] = app
    return client.post(AT_STORE if "store_id" in more else LOGIN, json=body)


def _member(user, store_id, role="admin"):
    from api.Modules.Auth.Services.members import add_member
    from api.Modules.Tenancy.Models import User
    with db_session():
        row = db.session.query(User).filter_by(username=user).one()
        add_member(db.session, row, store_id, role, added_by=None)
        db.session.commit()


def _same_login(store_id, username, role="employee"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, email=username,
                 role=role, is_active=True)
        u.set_password(PW)
        db.session.add(u)
        db.session.commit()


def _close(store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).is_active = False
        db.session.commit()


def _sign_ins():
    from api.Modules.Auth.Models import LoginEvent
    with db_session():
        return db.session.query(LoginEvent).count()


@pytest.fixture
def shop():
    return _new_store("desk")


ADMIN = "admin-desk@x.com"


def test_off_for_the_store_is_refused_with_the_reason(client, shop):
    before = _sign_ins()
    resp = _sign_in(client, ADMIN)
    assert resp.status_code == 403
    assert resp.get_json()["detail"] == NOT_ON
    assert _starlette_client.cookies.get("db_access_token") is None
    assert _sign_ins() == before


def test_off_at_the_chosen_store_is_refused_too(client, shop):
    resp = _sign_in(client, ADMIN, store_id=shop)
    assert (resp.status_code, resp.get_json()["detail"]) == (403, NOT_ON)


def test_the_back_office_sign_in_is_untouched(client, shop):
    resp = _sign_in(client, ADMIN, app=None)
    assert resp.status_code == 200
    assert resp.get_json()["store_id"] == shop


def test_on_for_the_store_signs_in(client, shop):
    _flag(shop)
    for more in ({}, {"store_id": shop}):
        resp = _sign_in(client, ADMIN, **more)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["store_id"] == shop
        assert "check_cashing.read" in resp.get_json()["permissions"]


def test_turned_off_again_is_refused_again(client, shop):
    _flag(shop)
    assert _sign_in(client, ADMIN).status_code == 200
    _flag(shop, False)
    assert _sign_in(client, ADMIN).status_code == 403


def test_a_wrong_password_learns_nothing(client, shop):
    resp = _sign_in(client, ADMIN, "wrong-password")
    assert resp.status_code == 401
    assert resp.get_json()["detail"] == "Invalid username or password"


def test_a_cashier_needs_check_cashing(client, shop):
    _flag(shop)
    _employee(client, shop, "yes@desk", CASHIER)
    _employee(client, shop, "no@desk", {"check_cashing": {}, "transfers": {"read": True}})
    assert _sign_in(client, "yes@desk", "emppass1234").status_code == 200
    resp = _sign_in(client, "no@desk", "emppass1234")
    assert (resp.status_code, resp.get_json()["detail"]) == (403, NO_ACCESS)


def test_a_platform_login_is_refused_before_its_code(client):
    username, password, _ = _make_enrolled_superadmin(slug="desk-sa")
    resp = _sign_in(client, username, password)
    assert resp.status_code == 403
    assert "store login" in resp.get_json()["detail"]
    # The back office still asks for the code.
    assert _sign_in(client, username, password, app=None).get_json()["requires_totp"] is True


def test_a_closed_store_says_it_is_closed(client, shop):
    _flag(shop)
    _close(shop)
    resp = _sign_in(client, ADMIN)
    assert resp.status_code == 403
    assert resp.get_json()["detail"] != NOT_ON


def test_a_person_with_more_stores_lands_where_check_cashing_is(client, shop):
    other = _new_store("desk-two")
    _flag(other)
    _member(ADMIN, other)
    resp = _sign_in(client, ADMIN)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["store_id"] == other
    # And the store list of the app has only that one.
    h = {"Authorization": f"Bearer {body['access_token']}"}
    stores = client.get("/api/v2/auth/my-stores?app=check_desk", headers=h).get_json()["stores"]
    assert [(s["store_id"], s["is_current"]) for s in stores] == [(other, True)]
    assert len(client.get("/api/v2/auth/my-stores", headers=h).get_json()["stores"]) == 2
    # Their own store comes first when it has check cashing as well.
    _flag(shop)
    assert _sign_in(client, ADMIN).get_json()["store_id"] == shop


def test_a_closed_further_store_does_not_count(client, shop):
    other = _new_store("desk-shut")
    _flag(other)
    _member(ADMIN, other)
    _close(other)
    resp = _sign_in(client, ADMIN)
    assert (resp.status_code, resp.get_json()["detail"]) == (403, NOT_ON)


def test_one_password_at_two_stores_asks_only_about_those_with_it(client, shop):
    second, third = _new_store("desk-b"), _new_store("desk-c")
    for store_id in (shop, second, third):
        _same_login(store_id, "twin@desk", role="admin")
    _flag(second)
    # One left: no question.
    assert _sign_in(client, "twin@desk").get_json()["store_id"] == second
    _flag(third)
    resp = _sign_in(client, "twin@desk")
    assert resp.status_code == 409
    choices = resp.get_json()["detail"]["stores"]
    assert sorted(c["store_id"] for c in choices) == sorted([second, third])
    assert {c["store_name"] for c in choices} == {"Store desk-b", "Store desk-c"}


def test_linked_logins_list_only_the_stores_with_it(client, shop):
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    second = _new_store("desk-linked")
    for store_id in (shop, second):
        _same_login(store_id, "linked@desk")
        with db_session():
            uid = db.session.query(User).filter_by(
                store_id=store_id, username="linked@desk").one().id
        set_user_permissions(store_id, uid, CASHIER)
    _flag(shop)
    body = _sign_in(client, "linked@desk", store_id=shop).get_json()
    h = {"Authorization": f"Bearer {body['access_token']}"}

    def listed(query=""):
        rows = client.get(f"/api/v2/auth/my-stores{query}", headers=h).get_json()["stores"]
        return {r["store_id"] for r in rows}

    assert listed() == {shop, second}
    assert listed("?app=check_desk") == {shop}
    _flag(second)
    assert listed("?app=check_desk") == {shop, second}


@pytest.mark.parametrize("path", [LOGIN, f"{AT_STORE}"])
def test_an_unknown_app_is_not_a_sign_in(client, path):
    resp = client.post(path, json={"username": ADMIN, "password": PW, "app": "other"})
    assert resp.status_code == 422
