"""The US address on stores and logins, and the Stores search.

The owner (2026-12-07): "address wala kardo jo usa ka standard ha dono
per karna user aur store dono per aur customer k ander store k ander jo
store ki listing ha us k search box per address se bhi search honga ab
woo zip ho k kuch bhi store email phone jo important ho aur support
wala easily nikal le."

* ``api/Core/Address.py``: line 1, line 2, city, state (USPS code),
  ZIP (5 digits or ZIP+4), every part optional, a filled part checked.
* Every place that saves a store's or a login's address takes the
  parts: Settings (store-info), the superadmin's store form and its
  first Admin, the store's user form, staff, sign-up.
* The superadmin's Stores search finds a store by any part of its
  address, its email or phone (by digits), its legal name, its Stripe
  customer, its number, or any of its logins' name, email or phone.
"""
import pytest

from tests._app import db, db_session


# ── The rules ────────────────────────────────────────────────


def test_clean_address_tidies_and_checks_each_part():
    from api.Core.Address import AddressError, clean_address
    a = clean_address(
        address="  123  Main St ", address_line2=" Ste 4", city=" Houston ",
        state="tx", zip_code="77001 1234",
    )
    assert (a.address, a.address_line2, a.city, a.state, a.zip_code) == (
        "123 Main St", "Ste 4", "Houston", "TX", "77001-1234",
    )
    assert clean_address(zip_code="770011234").zip_code == "77001-1234"
    assert clean_address().state == ""  # every part optional
    for bad, field in (
        ({"state": "ZZ"}, "state"),
        ({"zip_code": "7700"}, "zip_code"),
        ({"zip_code": "77001-12"}, "zip_code"),
        ({"zip_code": "ABCDE"}, "zip_code"),
        ({"city": "x" * 61}, "city"),
        ({"address": "x" * 256}, "address"),
    ):
        with pytest.raises(AddressError) as exc:
            clean_address(**bad)
        assert exc.value.field == field


def test_format_address_reads_like_an_envelope():
    from api.Core.Address import format_address
    assert format_address("123 Main St", "Ste 4", "Houston", "TX", "77001") == (
        "123 Main St, Ste 4, Houston, TX 77001"
    )
    # An address saved before the split is line 1 only.
    assert format_address("12 Elm St, Austin TX") == "12 Elm St, Austin TX"
    assert format_address("", "", "", "TX", "") == "TX"


def test_the_migration_matches_the_models():
    import pathlib
    import re
    src = pathlib.Path(
        "alembic/versions/c5d1a7e3b9f2_add_us_address_parts.py",
    ).read_text(encoding="utf-8")
    assert "from api" not in src and "import api" not in src
    from api.Modules.Tenancy.Models import Store, User
    for name, size in re.findall(r'\("(\w+)", (\d+)\)', src):
        for model in (Store, User):
            col = model.__table__.columns[name]
            assert col.type.length == int(size), (model, name)


# ── Where an address is saved ────────────────────────────────


def _admin_headers(client, store_id):
    resp = client.post("/api/v2/auth/login", json={
        "username": "admin@test.com", "password": "testpass123!",
        "store_id": store_id,
    })
    return {"Authorization": f"Bearer {resp.get_json()['access_token']}"}


def _sa(client):
    from tests.conftest import login_superadmin
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


_PARTS = {
    "address": "500 Commerce St", "address_line2": "Suite 210",
    "city": "Dallas", "state": "tx", "zip_code": "75202",
}


def test_store_settings_save_the_parts(client, test_store_id):
    h = _admin_headers(client, test_store_id)
    resp = client.put("/api/v2/admin/store-info", headers=h, json=_PARTS)
    assert resp.status_code == 200, resp.text
    row = resp.get_json()["store"]
    assert (row["address"], row["address_line2"], row["city"], row["state"],
            row["zip_code"]) == (
        "500 Commerce St", "Suite 210", "Dallas", "TX", "75202",
    )
    # One part alone changes only that part.
    row = client.put(
        "/api/v2/admin/store-info", headers=h, json={"zip_code": "752021234"},
    ).get_json()["store"]
    assert (row["city"], row["zip_code"]) == ("Dallas", "75202-1234")
    bad = client.put("/api/v2/admin/store-info", headers=h, json={"state": "QQ"})
    assert bad.status_code == 422
    assert "Pick a US state." in bad.text


def test_an_address_saved_before_the_split_still_saves(client, test_store_id):
    """A store with only the old one-line address can save its other
    settings: no part is required."""
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = db.session.get(Store, test_store_id)
        s.address = "12 Elm St, Austin TX 78701"
        db.session.commit()
    h = _admin_headers(client, test_store_id)
    resp = client.put("/api/v2/admin/store-info", headers=h, json={"name": "Renamed"})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["store"]["address"] == "12 Elm St, Austin TX 78701"


def test_superadmin_store_form_and_first_admin_take_the_parts(client):
    sa = _sa(client)
    resp = client.post("/api/v2/superadmin/stores", headers=sa, json={
        "name": "Addr Store", "slug": "addr-store", "plan": "trial",
        **_PARTS,
        "admin_name": "Ana Admin", "admin_email": "ana.addr@example.com",
        "admin_password": "anapass1234",
        "admin_address": "9 Oak Ln", "admin_city": "Plano",
        "admin_state": "TX", "admin_zip_code": "75024",
    })
    assert resp.status_code in (200, 201), resp.text
    store = resp.get_json()["store"]
    assert (store["city"], store["state"], store["zip_code"]) == ("Dallas", "TX", "75202")
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.query(User).filter_by(username="ana.addr@example.com").one()
        assert (u.address, u.city, u.state, u.zip_code) == ("9 Oak Ln", "Plano", "TX", "75024")
    sid = store["store_id"]
    upd = client.patch(f"/api/v2/superadmin/stores/{sid}", headers=sa, json={"state": "OK"})
    assert upd.status_code == 200, upd.text
    assert upd.get_json()["store"]["state"] == "OK"
    bad = client.post("/api/v2/superadmin/stores", headers=sa, json={
        "name": "Bad", "slug": "bad-addr", "zip_code": "123",
        "admin_name": "B", "admin_email": "b.addr@example.com",
        "admin_password": "bpass12345",
    })
    assert bad.status_code == 422
    assert bad.get_json()["detail"]["field"] == "zip_code"
    bad_admin = client.post("/api/v2/superadmin/stores", headers=sa, json={
        "name": "Bad2", "slug": "bad-addr2", "admin_state": "XX",
        "admin_name": "B", "admin_email": "b2.addr@example.com",
        "admin_password": "bpass12345",
    })
    assert bad_admin.status_code == 422
    assert bad_admin.get_json()["detail"]["field"] == "admin_state"


def test_store_user_form_takes_the_parts(client, test_store_id):
    h = _admin_headers(client, test_store_id)
    resp = client.post("/api/v2/admin/users", headers=h, json={
        "full_name": "Cara Cashier", "email": "cara.addr@example.com",
        "password": "carapass123", "role": "employee",
        "address": "1 Elm", "city": "Austin", "state": "TX", "zip_code": "78701",
    })
    assert resp.status_code in (200, 201), resp.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        uid = db.session.query(User).filter_by(username="cara.addr@example.com").one().id
    upd = client.patch(f"/api/v2/admin/users/{uid}", headers=h, json={"zip_code": "1"})
    assert upd.status_code == 422
    assert upd.get_json()["detail"]["field_errors"] == {
        "zip_code": "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).",
    }
    ok = client.patch(f"/api/v2/admin/users/{uid}", headers=h, json={"address_line2": "Apt 2"})
    assert ok.status_code == 200, ok.text
    with db_session():
        u = db.session.get(User, uid)
        assert (u.address, u.address_line2, u.zip_code) == ("1 Elm", "Apt 2", "78701")


def test_signup_takes_the_parts(client):
    resp = client.post("/api/v2/auth/signup", json={
        "store_name": "Sign Addr", "full_name": "Sid Signup",
        "email": "sid.addr@example.com", "password": "sidpass1234",
        "city": "Tulsa", "state": "OK", "zip_code": "74103",
    })
    assert resp.status_code in (200, 201), resp.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.query(User).filter_by(username="sid.addr@example.com").one()
        assert (u.city, u.state, u.zip_code) == ("Tulsa", "OK", "74103")
    bad = client.post("/api/v2/auth/signup", json={
        "store_name": "Sign Bad", "full_name": "Sal",
        "email": "sal.addr@example.com", "password": "salpass1234",
        "state": "ZZ",
    })
    assert bad.status_code == 422
    assert bad.get_json()["detail"]["field"] == "state"


# ── The Stores search ────────────────────────────────────────


def _search(client, sa, q):
    resp = client.get(f"/api/v2/superadmin/stores?q={q}", headers=sa)
    assert resp.status_code == 200, resp.text
    return {r["slug"] for r in resp.get_json()["rows"]}


def test_stores_search_finds_a_store_by_what_support_knows(client):
    from api.Modules.Tenancy.Models import Store, User
    with db_session():
        s = Store(
            name="Corner Mart", slug="corner-mart", email="owner@cornermart.test",
            phone="(469) 555-0142", address="77 Elm St", address_line2="Unit B",
            city="Garland", state="TX", zip_code="75040",
            legal_name="Corner Mart LLC", stripe_customer_id="cus_CORNER1",
        )
        db.session.add(s)
        db.session.flush()
        u = User(
            store_id=s.id, username="maria.corner@example.com",
            email="maria.corner@example.com", full_name="Maria Lopez",
            role="employee", is_active=True,
        )
        u.set_login_phone("214-555-0199")
        u.set_password("mariapass1")
        db.session.add(u)
        db.session.commit()
        sid = s.id
    sa = _sa(client)
    for q in (
        "75040", "garland", "Unit B", "77 elm", "cornermart.test",
        "469-555-0142", "4695550142", "corner mart llc", "cus_CORNER1",
        "maria.corner", "Maria Lopez", "2145550199", str(sid),
    ):
        assert "corner-mart" in _search(client, sa, q), q
    assert "corner-mart" not in _search(client, sa, "99999")
    # A deleted login no longer finds the store.
    from api.Core.Clock import utc_now
    with db_session():
        row = db.session.query(User).filter_by(username="maria.corner@example.com").one()
        row.deleted_at = utc_now()
        db.session.commit()
    assert "corner-mart" not in _search(client, sa, "Maria Lopez")


def test_stores_search_finds_a_member_login_and_a_plus_one_phone(client):
    """A person who works at the store through ``StoreMember`` finds it
    too; a phone typed with +1 finds the number stored without it."""
    from api.Modules.Tenancy.Models import Store, StoreMember, User
    with db_session():
        home = Store(name="Home Shop", slug="home-shop")
        other = Store(name="Second Shop", slug="second-shop", phone="+1 (972) 555-0177")
        db.session.add_all([home, other])
        db.session.flush()
        u = User(
            store_id=home.id, username="rosa.member@example.com",
            email="rosa.member@example.com", full_name="Rosa Member",
            role="admin", is_active=True,
        )
        u.set_password("rosapass12")
        db.session.add(u)
        db.session.flush()
        db.session.add(StoreMember(user_id=u.id, store_id=other.id, role="employee"))
        db.session.commit()
    sa = _sa(client)
    found = _search(client, sa, "rosa.member")
    assert {"home-shop", "second-shop"} <= found
    assert "second-shop" in _search(client, sa, "+1 972 555")
    assert "second-shop" in _search(client, sa, "972-555-0177")


def test_stores_search_never_fails_on_odd_input(client):
    sa = _sa(client)
    for q in ("\u00b2\u00b2", "1" * 25, "+", "((", "%_", "a'b"):
        # The test client takes the query in the URL (it ignores params=).
        from urllib.parse import urlencode
        resp = client.get(f"/api/v2/superadmin/stores?{urlencode({'q': q})}", headers=sa)
        assert resp.status_code == 200, (q, resp.text)


def test_saving_a_person_without_address_parts_leaves_the_address(client):
    """An old address (odd spacing) is never rewritten, nor audited, by a
    save that sent no address part."""
    from api.Modules.Tenancy.Models import User
    sa = _sa(client)
    roles = client.get("/api/v2/superadmin/staff-roles", headers=sa).get_json()["roles"]
    rid = roles[0]["id"] if roles else client.post(
        "/api/v2/superadmin/staff-roles", headers=sa,
        json={"name": "Desk", "grants": ["sa_tickets.read"]},
    ).get_json()["role"]["id"]
    made = client.post("/api/v2/superadmin/staff", headers=sa, json={
        "full_name": "Old Addr", "email": "old.addr@example.com",
        "password": "oldaddr123", "role_id": rid,
    })
    assert made.status_code == 201, made.text
    with db_session():
        u = db.session.query(User).filter_by(username="old.addr@example.com").one()
        u.address = "12  Elm\nSt"
        db.session.commit()
        uid = u.id
    resp = client.patch(f"/api/v2/superadmin/staff/{uid}", headers=sa,
                        json={"full_name": "Old Address"})
    assert resp.status_code == 200, resp.text
    with db_session():
        assert db.session.get(User, uid).address == "12  Elm\nSt"
        from api.Modules.Audit.Models import SuperadminAuditLog
        last = db.session.query(SuperadminAuditLog).order_by(
            SuperadminAuditLog.id.desc()).first()
        assert "address" not in (last.details or "")

