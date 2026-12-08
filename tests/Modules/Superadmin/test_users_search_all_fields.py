"""The superadmin's Users list: one search over every field, no role or
store filter (owner, 2026-12-08: "search mein jab search karu toh sari
field se search ho store aur role filter k dropdown hata do").

``user_search_filter`` (Superadmin Repositories) matches a login's
name, sign-in name, email, phone (also by digits, +1 dropped), role,
every address part and ZIP, its store's name or slug, and its number.
"""
from urllib.parse import urlencode

from tests._app import db, db_session


def _sa(client):
    from tests.conftest import login_superadmin
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


def _usernames(client, sa, **params):
    # The test client takes the query in the URL (it ignores params=).
    resp = client.get(f"/api/v2/superadmin/users?{urlencode(params)}", headers=sa)
    assert resp.status_code == 200, resp.text
    return {r["username"] for r in resp.json()["rows"]}


def _seed():
    from api.Modules.Tenancy.Models import Store, User
    with db_session():
        store = Store(name="Lakeside Fuel", slug="lakeside-fuel")
        db.session.add(store)
        db.session.flush()
        u = User(
            store_id=store.id, username="rosa.search@example.com",
            email="rosa.search@example.com", full_name="Rosa Mendez",
            role="accountant", is_active=True,
            address="88 Pine Rd", address_line2="Apt 9", city="Irving",
            state="TX", zip_code="75061",
        )
        u.set_login_phone("(972) 555-0155")
        u.set_password("rosapass12")
        db.session.add(u)
        db.session.commit()
        return int(u.id)


def test_one_search_finds_a_login_by_any_field(client):
    uid = _seed()
    sa = _sa(client)
    for q in (
        "Rosa Mendez", "rosa.search", "example.com", "972-555", "+1 972 555 0155",
        "9725550155", "accountant", "88 Pine", "Apt 9", "Irving", "75061",
        "Lakeside Fuel", "lakeside-fuel", str(uid),
    ):
        assert "rosa.search@example.com" in _usernames(client, sa, q=q), q
    assert "rosa.search@example.com" not in _usernames(client, sa, q="Houston")


def test_role_and_store_filters_are_gone(client):
    """A role= or store_id= sent by an old page no longer narrows."""
    _seed()
    sa = _sa(client)
    every = _usernames(client, sa, per_page=200)
    assert _usernames(client, sa, role="admin", per_page=200) == every
    assert _usernames(client, sa, store_id=999999, per_page=200) == every


def test_odd_input_never_fails(client):
    sa = _sa(client)
    for q in ("²", "1" * 25, "+", "%_", "a'b", "(("):
        resp = client.get(f"/api/v2/superadmin/users?{urlencode({'q': q})}", headers=sa)
        assert resp.status_code == 200, (q, resp.text)


def test_a_deleted_or_platform_login_never_shows(client):
    from api.Core.Clock import utc_now
    from api.Modules.Tenancy.Models import User
    uid = _seed()
    sa = _sa(client)
    assert "superadmin" not in _usernames(client, sa, q="superadmin")
    with db_session():
        db.session.get(User, uid).deleted_at = utc_now()
        db.session.commit()
    assert "rosa.search@example.com" not in _usernames(client, sa, q="Rosa")
