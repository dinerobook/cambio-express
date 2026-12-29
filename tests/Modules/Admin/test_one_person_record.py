"""One person, one record (owner, 2026-12-09: "User aur employee dono ek
hi ha toh dono ki field same hi kardo merge kardo").

Pinned (``api/Modules/Admin/Services/employees.py`` header):

* a linked person's name, email, phone and address are one set of
  fields: the record's edit reaches their login, the login's edits
  (the login form, Settings → Profile) reach the record;
* a pair saved before shows the email and phone that sign in;
* linking a login fills the record's empty fields from it;
* Add employee with "Can sign in" sends an invite for that record: the
  sign-up link starts from the record, and the login it makes IS that
  record's login (no second person);
* a person from another store who accepts keeps their own profile:
  nothing of theirs is written.

One line per person, whatever happens: ``test_people_once.py``.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _login_user(store_id, email, *, full_name="", phone="", address=""):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=email, email=email,
                 full_name=full_name, phone=phone, address=address,
                 role="employee", is_active=True)
        u.set_password("pw12345678")
        db.session.add(u)
        db.session.commit()
        return u.id


def _user(uid):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = db.session.get(User, uid)
        return {"full_name": u.full_name, "email": u.email, "phone": u.phone,
                "address": u.address, "address_line2": u.address_line2,
                "city": u.city, "state": u.state, "zip_code": u.zip_code}


def _record(emp_id):
    from api.Modules.Tenancy.Models import StoreEmployee
    with db_session():
        e = db.session.get(StoreEmployee, emp_id)
        return {"name": e.name, "email": e.email, "phone": e.phone,
                "address_line1": e.address_line1, "city": e.city,
                "state": e.state, "zip_code": e.zip_code, "user_id": e.user_id}


def _row(client, tok, emp_id):
    rows = client.get("/api/v2/admin/employees", headers=_h(tok)).get_json()["rows"]
    return next(r for r in rows if r["id"] == emp_id)


def _linked(client, tok, uid, **body):
    """A person added by hand, then joined with the login ``uid``."""
    made = client.post("/api/v2/admin/employees", headers=_h(tok), json=body)
    assert made.status_code == 201, made.text
    r = client.post(f"/api/v2/admin/employees/{made.get_json()['id']}/link",
                    headers=_h(tok), json={"user_id": uid})
    assert r.status_code == 200, r.text
    return r.get_json()


def _role(client, tok, name="Cashier"):
    r = client.post("/api/v2/admin/roles", headers=_h(tok),
                    json={"name": name, "matrix": {"reports": {"read": True}}})
    assert r.status_code == 201, r.text
    return r.get_json()["id"]


def test_the_record_and_its_login_share_name_and_address(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _login_user(test_store_id, "ana@x.com", full_name="Ana", phone="3055550100")
    made = _linked(client, tok, uid, name="Ana Lopez")
    # Linking filled the record's empty fields from the login and gave
    # the login the record's name.
    assert _record(made["id"])["email"] == "ana@x.com"
    assert _record(made["id"])["phone"] == "3055550100"
    assert _user(uid)["full_name"] == "Ana Lopez"

    # The record's edit reaches the login.
    r = client.patch(f"/api/v2/admin/employees/{made['id']}", headers=_h(tok),
                     json={"name": "Ana M. Lopez", "address_line1": "1 Main St",
                           "address_line2": "Apt 2"})
    assert r.status_code == 200, r.text
    assert _user(uid)["full_name"] == "Ana M. Lopez"
    assert _user(uid)["address"] == "1 Main St"
    assert _user(uid)["address_line2"] == "Apt 2"

    # The login form's edit reaches the record.
    r = client.patch(f"/api/v2/admin/users/{uid}", headers=_h(tok),
                     json={"full_name": "Ana Maria", "address": "9 Oak Ave"})
    assert r.status_code == 200, r.text
    rec = _record(made["id"])
    assert rec["name"] == "Ana Maria" and rec["address_line1"] == "9 Oak Ave"


def test_the_persons_own_profile_reaches_their_record(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _login_user(test_store_id, "luis@x.com", full_name="Luis")
    made = _linked(client, tok, uid, name="Luis")
    me = login_employee(client, test_store_id, "luis@x.com", password="pw12345678")
    r = client.put("/api/v2/auth/profile", headers=_h(me),
                   json={"full_name": "Luis Perez", "phone": "3055550111"})
    assert r.status_code == 200, r.text
    rec = _record(made["id"])
    assert rec["name"] == "Luis Perez" and rec["phone"] == "3055550111"


def test_a_pair_saved_before_shows_what_signs_them_in(
    client, test_store_id,
):
    from api.Modules.Tenancy.Models import StoreEmployee
    tok = login_admin(client, test_store_id)
    uid = _login_user(test_store_id, "old@x.com", full_name="Old",
                      phone="3055550122", address="5 Pine Rd")
    # Written the old way: linked, with only a phone of its own.
    with db_session():
        e = StoreEmployee(store_id=test_store_id, name="Old Pair",
                          user_id=uid, phone="3055550999")
        db.session.add(e)
        db.session.commit()
        emp_id = e.id
    row = _row(client, tok, emp_id)
    assert row["phone"] == "3055550122"          # what signs them in
    assert row["email"] == "old@x.com"
    assert row["address_line1"] == "5 Pine Rd"
    # Reading changed nothing.
    assert _record(emp_id)["email"] == ""


def test_add_with_sign_in_invites_for_the_record_and_the_link_makes_that_login(
    client, test_store_id, monkeypatch,
):
    sent = []

    def fake_enqueue(fn, *args, **kwargs):
        if fn.__name__ == "send_store_invite_email":
            sent.append(args)

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    tok = login_admin(client, test_store_id)
    rid = _role(client, tok)
    made = client.post("/api/v2/admin/employees", headers=_h(tok), json={
        "name": "Rosa Diaz", "email": "rosa@x.com", "phone": "3055550133",
        "address_line1": "7 Bay St",
    }).get_json()
    r = client.post("/api/v2/admin/invites", headers=_h(tok), json={
        "email": "rosa@x.com", "role": "employee", "store_role_id": rid,
        "store_employee_id": made["id"],
    })
    assert r.status_code == 201, r.text
    assert r.get_json()["store_employee_id"] == made["id"]
    token = sent[-1][1]

    # The sign-up link starts from the record.
    look = client.post("/api/v2/auth/invites/look-up", json={"token": token}).get_json()
    assert (look["full_name"], look["phone"], look["address_line1"]) == (
        "Rosa Diaz", "3055550133", "7 Bay St",
    )
    # Rosa corrects her phone while making her login.
    r = client.post("/api/v2/auth/invites/join", json={
        "token": token, "full_name": "Rosa Diaz", "phone": "3055550144",
        "password": "pw12345678", "confirm_password": "pw12345678",
        "address": "7 Bay St",
    })
    assert r.status_code == 201, r.text
    rec = _record(made["id"])
    assert rec["user_id"] is not None
    assert rec["phone"] == "3055550144"
    # One person: one row.
    listing = client.get("/api/v2/admin/employees", headers=_h(tok)).get_json()
    assert [r["name"] for r in listing["rows"]] == ["Rosa Diaz"]
    assert _row(client, tok, made["id"])["login"]["username"] == "rosa@x.com"


def test_an_invite_for_a_record_is_refused_when_it_cannot_be_that_person(
    client, test_store_id, monkeypatch,
):
    monkeypatch.setattr("api.Core.Jobs.enqueue", lambda *a, **k: None)
    from api.Modules.Tenancy.Models import Store, StoreEmployee
    tok = login_admin(client, test_store_id)
    with db_session():
        other = Store(name="Other", slug="other-rec", email="o@x.com", plan="basic")
        db.session.add(other)
        db.session.flush()
        theirs = StoreEmployee(store_id=other.id, name="Not yours")
        db.session.add(theirs)
        db.session.commit()
        theirs_id = theirs.id
    uid = _login_user(test_store_id, "has@x.com")
    linked = _linked(client, tok, uid, name="Has")

    def invite(emp_id):
        return client.post("/api/v2/admin/invites", headers=_h(tok), json={
            "email": "someone@x.com", "role": "admin", "store_employee_id": emp_id,
        })
    assert invite(theirs_id).status_code == 404
    assert invite(linked["id"]).status_code == 409
    # The platform's "Invite again" from the store page keeps the same
    # rules: a record with a sign-in already cannot take another.
    sa = login_superadmin(client)
    assert client.post(
        f"/api/v2/superadmin/stores/{test_store_id}/invites", headers=_h(sa),
        json={"email": "a@x.com", "role": "admin", "store_employee_id": linked["id"]},
    ).status_code == 409


def test_a_person_from_another_store_keeps_their_own_profile(
    client, test_store_id, monkeypatch,
):
    monkeypatch.setattr("api.Core.Jobs.enqueue", lambda *a, **k: None)
    from api.Modules.Tenancy.Models import Store
    tok = login_admin(client, test_store_id)
    with db_session():
        b = Store(name="Store B", slug="store-b-rec", email="b@x.com", plan="basic")
        db.session.add(b)
        db.session.commit()
        b_id = b.id
    bob = _login_user(b_id, "bob@b.com", full_name="Bob", phone="3055550155")
    made = client.post("/api/v2/admin/employees", headers=_h(tok), json={
        "name": "Robert", "email": "bob@b.com", "phone": "3055550000",
    }).get_json()
    invite = client.post("/api/v2/admin/invites", headers=_h(tok), json={
        "email": "bob@b.com", "role": "admin", "store_employee_id": made["id"],
    }).get_json()
    me = login_employee(client, b_id, "bob@b.com", password="pw12345678")
    assert client.post(f"/api/v2/auth/invites/{invite['id']}/accept",
                       headers=_h(me)).status_code == 200
    # He works here now, on the line made for him; his own profile is
    # untouched and what the store wrote about him stays the store's.
    assert _user(bob)["full_name"] == "Bob"
    assert _user(bob)["phone"] == "3055550155"
    rec = _record(made["id"])
    assert (rec["user_id"], rec["name"], rec["phone"]) == (
        bob, "Robert", "3055550000",
    )


def test_linking_keeps_how_the_login_signs_in_and_ends_the_records_invite(
    client, test_store_id, monkeypatch,
):
    """Seen on the QA store (2026-12-09): a record invited as
    nina@x.com was then linked to an existing login. The record must
    take the login's email (a later save would otherwise move how that
    person signs in) and its open invite must end (accepting it would
    make a second login)."""
    monkeypatch.setattr("api.Core.Jobs.enqueue", lambda *a, **k: None)
    tok = login_admin(client, test_store_id)
    made = client.post("/api/v2/admin/employees", headers=_h(tok), json={
        "name": "Nina Flores", "email": "nina@x.com", "phone": "3055550177",
    }).get_json()
    invite = client.post("/api/v2/admin/invites", headers=_h(tok), json={
        "email": "nina@x.com", "role": "admin", "store_employee_id": made["id"],
    }).get_json()
    uid = _login_user(test_store_id, "joined@x.com", full_name="Joined", phone="3055550188")
    r = client.post(f"/api/v2/admin/employees/{made['id']}/link", headers=_h(tok),
                    json={"user_id": uid})
    assert r.status_code == 200, r.text
    rec = _record(made["id"])
    assert (rec["email"], rec["phone"]) == ("joined@x.com", "3055550188")
    assert _user(uid)["full_name"] == "Nina Flores"
    open_ids = [i["id"] for i in client.get("/api/v2/admin/invites",
                                             headers=_h(tok)).get_json()["rows"]]
    assert invite["id"] not in open_ids
    # Saving the record as the form shows it moves nothing.
    r = client.patch(f"/api/v2/admin/employees/{made['id']}", headers=_h(tok),
                     json={"name": "Nina Flores", "email": rec["email"], "phone": rec["phone"]})
    assert r.status_code == 200, r.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        assert db.session.get(User, uid).username == "joined@x.com"


def test_the_whole_us_address_is_one_on_both_rows(client, test_store_id):
    """Owner, 2026-12-09: "baki zip state kon dalega jo usa mein standard
    ha ... user mein ushi ko follow karona". The record holds the same
    five parts as the login (line 1, line 2, city, state, ZIP), checked
    the same way, and they travel both ways."""
    tok = login_admin(client, test_store_id)
    uid = _login_user(test_store_id, "addr@x.com", full_name="Addr")
    made = _linked(client, tok, uid, name="Addr")
    r = client.patch(f"/api/v2/admin/employees/{made['id']}", headers=_h(tok), json={
        "address_line1": "1 Main St", "city": "Houston", "state": "tx",
        "zip_code": "770011234",
    })
    assert r.status_code == 200, r.text
    row = r.get_json()
    assert (row["city"], row["state"], row["zip_code"]) == ("Houston", "TX", "77001-1234")
    u = _user(uid)
    assert (u["address"], u["city"], u["state"], u["zip_code"]) == (
        "1 Main St", "Houston", "TX", "77001-1234",
    )
    # A part that is not the US standard is refused; nothing is written.
    bad = client.patch(f"/api/v2/admin/employees/{made['id']}", headers=_h(tok),
                       json={"state": "ZZ"})
    assert bad.status_code == 422
    assert _record(made["id"])["state"] == "TX"
    # The login form's address reaches the record.
    r = client.patch(f"/api/v2/admin/users/{uid}", headers=_h(tok),
                     json={"city": "Austin", "zip_code": "73301"})
    assert r.status_code == 200, r.text
    rec = _record(made["id"])
    assert (rec["city"], rec["zip_code"], rec["state"]) == ("Austin", "73301", "TX")


def test_a_record_with_no_address_shows_the_logins_whole_address(client, test_store_id):
    from api.Modules.Tenancy.Models import StoreEmployee, User
    tok = login_admin(client, test_store_id)
    uid = _login_user(test_store_id, "whole@x.com", full_name="Whole", address="5 Pine Rd")
    with db_session():
        u = db.session.get(User, uid)
        u.city, u.state, u.zip_code = "Dallas", "TX", "75201"
        e = StoreEmployee(store_id=test_store_id, name="Whole", user_id=uid)
        db.session.add(e)
        db.session.commit()
        emp_id = e.id
    row = _row(client, tok, emp_id)
    assert (row["address_line1"], row["city"], row["state"], row["zip_code"]) == (
        "5 Pine Rd", "Dallas", "TX", "75201",
    )
