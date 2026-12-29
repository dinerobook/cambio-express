"""Every person at a store once, and payroll on or off
(``api/Modules/Admin/SCENARIOS.md``; owner, 2026-12-28)."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin

PW = "pw12345678"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def links(monkeypatch):
    """The invite links that would have been emailed, newest last."""
    raw: list[str] = []

    def fake_enqueue(fn, *args, **kwargs):
        if fn.__name__ == "send_store_invite_email":
            raw.append(args[1])

    monkeypatch.setattr("api.Core.Jobs.enqueue", fake_enqueue)
    return raw


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
        db.session.add(s)
        db.session.commit()
        return s.id


def _login(store_id, username, *, email=None, name="", role="employee",
           phone="", address=""):
    """A login from before: a ``User`` row and nothing else."""
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, full_name=name,
                 email=username if email is None else email,
                 address=address, role=role, is_active=True)
        u.set_login_phone(phone)
        u.set_password(PW)
        db.session.add(u)
        db.session.commit()
        return u.id


def _line(store_id, name, **more):
    """An employee record from before, as the database has it."""
    from api.Modules.Tenancy.Models import StoreEmployee
    with db_session():
        e = StoreEmployee(store_id=store_id, name=name, is_active=True, **more)
        db.session.add(e)
        db.session.commit()
        return e.id


def _lines(store_id):
    from api.Modules.Tenancy.Models import StoreEmployee
    cols = ("id", "name", "email", "phone", "user_id", "is_active",
            "payroll_enabled", "hourly_rate", "address_line1")
    with db_session():
        return [
            {c: getattr(e, c) for c in cols}
            for e in db.session.query(StoreEmployee)
            .filter_by(store_id=store_id).order_by(StoreEmployee.id)
        ]


def _of(store_id, user_id):
    """The person's line; fails when they have none or two."""
    mine = [e for e in _lines(store_id) if e["user_id"] == user_id]
    assert len(mine) == 1, mine
    return mine[0]


def _user(uid):
    from api.Modules.Tenancy.Models import User
    cols = ("username", "email", "phone", "full_name", "address", "is_active")
    with db_session():
        u = db.session.get(User, uid)
        return {c: getattr(u, c) for c in cols}


def _hours(store_id, employee_id):
    """One finished shift of eight hours."""
    from api.Modules.TimeClock.Models import TimeClockEntry
    with db_session():
        t = TimeClockEntry(
            store_id=store_id, store_employee_id=employee_id,
            clock_in_at=datetime(2026, 12, 1, 14),
            clock_out_at=datetime(2026, 12, 1, 22), hours_worked=8.0,
        )
        db.session.add(t)
        db.session.commit()
        return t.id


def _start():
    """What every start of the server does to the employee list."""
    from api.Modules.Admin.Services.people_at_start import (
        give_every_login_a_record,
    )
    with db_session():
        give_every_login_a_record(db.session)


def _people(client, tok):
    r = client.get("/api/v2/admin/employees", headers=_h(tok))
    assert r.status_code == 200, r.text
    return r.get_json()["rows"]


def _add(client, tok, **body):
    return client.post("/api/v2/admin/employees", headers=_h(tok), json=body)


def _save(client, tok, employee_id, **body):
    return client.patch(f"/api/v2/admin/employees/{employee_id}",
                        headers=_h(tok), json=body)


def _link(client, tok, employee_id, user_id):
    return client.post(f"/api/v2/admin/employees/{employee_id}/link",
                       headers=_h(tok), json={"user_id": user_id})


def _role(client, tok, name="Viewer", **boxes):
    r = client.post("/api/v2/admin/roles", headers=_h(tok), json={
        "name": name, "matrix": boxes or {"reports": {"read": True}},
    })
    assert r.status_code == 201, r.text
    return r.get_json()["id"]


def _invite(client, tok, email, **more):
    r = client.post("/api/v2/admin/invites", headers=_h(tok),
                    json={"email": email, "role": "admin", **more})
    assert r.status_code == 201, r.text
    return r.get_json()


def _join(client, token, **more):
    r = client.post("/api/v2/auth/invites/join", json={
        "token": token, "full_name": "New Person", "phone": "3055550144",
        "password": PW, "confirm_password": PW, **more,
    })
    assert r.status_code == 201, r.text
    return r.get_json()


def _signs_in(client, store_id, typed, password=PW):
    """On the sign-in page, and after picking the store there."""
    said = {"username": typed, "password": password}
    page = client.post("/api/v2/auth/login-cross-store", json=said)
    picked = client.post("/api/v2/auth/login", json={**said, "store_id": store_id})
    assert page.status_code == picked.status_code, (page.text, picked.text)
    return picked.status_code == 200


def _bob_works_here(client, tok, links, store_id, **invite):
    """bob@b.com, whose own store is another one, accepts an invite."""
    b_id = _store("bobs-store")
    bob = _login(b_id, "bob@b.com", name="Bob", phone="3055550155",
                 address="9 Far St")
    made = _invite(client, tok, "bob@b.com", **invite)
    me = login_employee(client, b_id, "bob@b.com", password=PW)
    r = client.post(f"/api/v2/auth/invites/{made['id']}/accept", headers=_h(me))
    assert r.status_code == 200, r.text
    return b_id, bob


def _team_rights(store_id, username, **boxes):
    """A cashier's login holding Users, nothing else."""
    from api.Core.Permissions import set_user_permissions
    uid = _login(store_id, username, name=username)
    set_user_permissions(store_id, uid, {"users": boxes or {
        "create": True, "read": True, "update": True,
    }})
    return uid


# ── A login is made ──────────────────────────────────────────────


def test_a_new_stores_admin_is_on_employees(client):
    from api.Modules.Tenancy.Models import Store, User
    r = client.post("/api/v2/auth/signup", json={
        "store_name": "Corner Shop", "full_name": "Sara Khan",
        "email": "sara@corner.test", "password": "corner-pass-123!",
        "phone": "+1 512 555 0142", "address": "1 Main St",
        "city": "Austin", "state": "TX", "zip_code": "78701",
    })
    assert r.status_code == 201, r.text
    with db_session():
        sid = db.session.query(Store.id).filter_by(email="sara@corner.test").scalar()
        uid = db.session.query(User.id).filter_by(email="sara@corner.test").scalar()
    (sara,) = _lines(sid)
    assert (sara["user_id"], sara["name"], sara["email"]) == (
        uid, "Sara Khan", "sara@corner.test",
    )
    assert sara["phone"] == _user(uid)["phone"] != ""
    assert sara["address_line1"] == "1 Main St"
    assert sara["is_active"] is True and sara["payroll_enabled"] is False


def test_the_superadmins_new_store_has_its_admin_on_employees(client):
    from api.Modules.Tenancy.Models import Store
    sa = login_superadmin(client)
    r = client.post("/api/v2/superadmin/stores", headers=_h(sa), json={
        "name": "Made Here", "slug": "made-here", "admin_name": "Omar Ali",
        "admin_email": "omar@made.test", "admin_password": "made-pass-123!",
    })
    assert r.status_code == 201, r.text
    with db_session():
        sid = db.session.query(Store.id).filter_by(slug="made-here").scalar()
    (omar,) = _lines(sid)
    assert (omar["name"], omar["email"], omar["payroll_enabled"]) == (
        "Omar Ali", "omar@made.test", False,
    )
    assert omar["user_id"] is not None


def _make_user(client, tok, email, name):
    r = client.post("/api/v2/admin/users", headers=_h(tok), json={
        "full_name": name, "email": email, "password": PW, "role": "admin",
    })
    assert r.status_code == 201, r.text
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User.id).filter_by(
            username=email.lower()).scalar()


def test_a_login_made_at_the_store_is_one_line(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    mine = _of(test_store_id, uid)
    assert (mine["name"], mine["email"], mine["payroll_enabled"]) == (
        "Ali", "ali@x.com", False,
    )


def test_a_login_with_a_persons_email_is_that_person(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali Raza", email="ali@x.com",
               hourly_rate=14).get_json()["id"]
    uid = _make_user(client, tok, "ALI@x.com", "A. Raza")
    mine = _of(test_store_id, uid)
    # His pay stays; his name on the list is his name everywhere.
    assert (mine["id"], mine["hourly_rate"], mine["payroll_enabled"]) == (
        ali, 14, True,
    )
    assert _user(uid)["full_name"] == mine["name"] == "Ali Raza"
    assert len([e for e in _lines(test_store_id) if e["name"]]) == 1


def test_a_login_is_never_put_on_somebody_else(client, test_store_id):
    tok = login_admin(client, test_store_id)
    maria = _add(client, tok, name="Maria", email="shop@x.com",
                 phone="3055550001").get_json()["id"]
    before = _lines(test_store_id)
    r = client.post("/api/v2/admin/users", headers=_h(tok), json={
        "full_name": "Omar Khan", "email": "Shop@x.com", "password": PW,
        "role": "admin",
    })
    assert r.status_code == 409, r.text
    assert r.get_json()["detail"]["employee_id"] == maria
    assert _lines(test_store_id) == before


def test_joining_by_an_invite_makes_one_line(client, test_store_id, links):
    tok = login_admin(client, test_store_id)
    _invite(client, tok, "new@x.com")
    out = _join(client, links[-1])
    mine = _of(test_store_id, out["user_id"])
    assert (mine["name"], mine["email"], mine["payroll_enabled"]) == (
        "New Person", "new@x.com", False,
    )
    assert mine["phone"] == _user(out["user_id"])["phone"] != ""


def test_an_invite_to_a_persons_email_is_that_persons(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    rosa = _add(client, tok, name="Rosa", email="rosa@x.com").get_json()["id"]
    made = _invite(client, tok, "Rosa@X.com")
    assert made["store_employee_id"] == rosa
    out = _join(client, links[-1], full_name="Rosa Diaz")
    mine = _of(test_store_id, out["user_id"])
    # The person's own answers on the form are the record's now.
    assert (mine["id"], mine["name"]) == (rosa, "Rosa Diaz")
    assert mine["payroll_enabled"] is True


def test_an_invite_to_a_shared_email_is_nobodys_line(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    lines = [_line(test_store_id, name, email="shop@x.com")
             for name in ("Maria", "Jose")]
    assert _invite(client, tok, "shop@x.com")["store_employee_id"] is None
    out = _join(client, links[-1], full_name="Omar Khan")
    mine = _of(test_store_id, out["user_id"])
    assert mine["id"] not in lines and mine["name"] == "Omar Khan"


def test_a_person_from_another_store_is_one_line_here_too(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    viewer = _role(client, tok)
    b_id, bob = _bob_works_here(client, tok, links, test_store_id,
                                role="employee", store_role_id=viewer)
    here = _of(test_store_id, bob)
    assert (here["name"], here["email"], here["payroll_enabled"]) == (
        "Bob", "bob@b.com", False,
    )
    # His phone and address are his own store's to know.
    assert (here["phone"], here["address_line1"]) == ("", "")
    row = next(r for r in _people(client, tok) if r["id"] == here["id"])
    assert row["login"]["from_other_store"] is True
    assert (row["login"]["role"], row["login"]["store_role_name"],
            row["login"]["store_role_id"]) == ("employee", "Viewer", viewer)
    assert (row["phone"], row["address_line1"]) == ("", "")
    assert _lines(b_id) == []       # nothing written at his own store
    assert _user(bob)["phone"] == "3055550155"


def test_a_person_from_another_store_takes_the_line_the_invite_was_for(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    made = _add(client, tok, name="Robert", email="bobby@other.com",
                hourly_rate=12).get_json()["id"]
    _, bob = _bob_works_here(client, tok, links, test_store_id,
                             store_employee_id=made)
    here = _of(test_store_id, bob)
    assert (here["id"], here["name"], here["hourly_rate"]) == (made, "Robert", 12)
    # The email they sign in with; their own profile is not touched.
    assert here["email"] == "bob@b.com"
    assert _user(bob)["full_name"] == "Bob"


# ── Logins from before ───────────────────────────────────────────


def test_start_gives_every_old_login_its_line(client, test_store_id, test_admin_id):
    from api.Modules.Tenancy.Models import StoreMember
    ali = _login(test_store_id, "ali@x.com", name="Ali", phone="3055550101")
    b_id = _store("b-store")
    bob = _login(b_id, "bob@b.com", name="Bob", role="admin")
    with db_session():
        db.session.add(StoreMember(user_id=bob, store_id=test_store_id, role="admin"))
        db.session.commit()
    _start()
    assert _of(test_store_id, test_admin_id)["name"] == "Test Admin"
    assert _of(test_store_id, ali)["phone"] == "3055550101"
    assert _of(test_store_id, bob)["phone"] == ""
    assert _of(b_id, bob)["name"] == "Bob"
    assert not any(e["payroll_enabled"] for e in _lines(test_store_id))


def test_start_joins_the_same_email(client, test_store_id):
    ali = _line(test_store_id, "Ali R.", email="Ali@X.com ", hourly_rate=15)
    uid = _login(test_store_id, "ali@x.com", name="Ali Raza", address="5 Oak Ave")
    _start()
    mine = _of(test_store_id, uid)
    assert (mine["id"], mine["name"], mine["hourly_rate"]) == (ali, "Ali R.", 15)
    # Nothing is written on a login while nobody is looking.
    assert _user(uid)["full_name"] == "Ali Raza"
    assert _user(uid)["address"] == "5 Oak Ave"


def test_start_does_not_join_a_shared_email(client, test_store_id):
    """A family's email typed on two people, and the Admin's login with
    it: whose it is cannot be told."""
    shop = "shop@x.com"
    maria = _line(test_store_id, "Maria Khan", email=shop, phone="3055550001")
    jose = _line(test_store_id, "Jose Khan", email=shop)
    omar = _login(test_store_id, shop, name="Omar Khan", role="admin")
    _start()
    assert _of(test_store_id, omar)["name"] == "Omar Khan"
    left = {e["id"]: e for e in _lines(test_store_id)}
    assert left[maria]["user_id"] is None and left[jose]["user_id"] is None
    assert left[maria]["phone"] == "3055550001"


def test_start_gives_two_logins_of_one_email_a_line_each(client, test_store_id):
    """Old usernames beside one email: the second never takes the first
    one's line, whatever the names have in common."""
    line = _line(test_store_id, "Ana Ruiz", email="family@x.com", hourly_rate=9)
    one, two = [
        _login(test_store_id, username, email="family@x.com", name=name)
        for username, name in (("ana_r", "Ana Ruiz"), ("ana_d", "Ana Diaz"))
    ]
    _start()
    assert _of(test_store_id, one)["id"] == line
    assert _of(test_store_id, two)["name"] == "Ana Diaz"


def test_start_puts_the_right_one_of_a_family_on_the_line(client, test_store_id):
    """The Admin's older login has the family's email too, and the same
    last name: the line is hers by her whole name, and he keeps his own."""
    line = _line(test_store_id, "María Khan", email="shop@x.com", hourly_rate=9)
    omar = _login(test_store_id, "shop@x.com", name="Omar Khan", role="admin")
    maria = _login(test_store_id, "maria", email="shop@x.com", name="Maria Khan")
    _start()
    assert _of(test_store_id, maria)["id"] == line
    assert _of(test_store_id, omar)["name"] == "Omar Khan"
    assert _user(omar)["full_name"] == "Omar Khan"


def test_start_joins_no_email_that_two_share(client, test_store_id):
    """The names could be one person's, but nobody can say whose the
    email is: two logins with one line, and two lines with one login."""
    line = _line(test_store_id, "Ana Maria Ruiz", email="ruiz@x.com")
    ana = _login(test_store_id, "ruiz@x.com", name="Ana")
    omar = _login(test_store_id, "omar", email="ruiz@x.com", name="Omar Khan")
    first = _line(test_store_id, "Ali Raza", email="shop@x.com")
    second = _line(test_store_id, "Ali Khan", email="shop@x.com")
    ali = _login(test_store_id, "shop@x.com", name="Ali")
    _start()
    for uid in (ana, omar, ali):
        assert _of(test_store_id, uid)["id"] not in (line, first, second)


def test_start_takes_an_accepted_invites_word_first(
    client, test_store_id, test_admin_id,
):
    from api.Modules.Tenancy.Models import StoreInvite
    line = _line(test_store_id, "Robert", email="old@x.com")
    bob = _login(test_store_id, "bob@x.com", name="Bob")
    robert = _login(test_store_id, "robert@x.com", name="Robert")
    with db_session():
        db.session.add(StoreInvite(
            store_id=test_store_id, email="bob@x.com", role="admin",
            token_hash="t" * 64, invited_by=test_admin_id,
            store_employee_id=line, accepted_by=bob,
            accepted_at=datetime(2026, 12, 20),
            expires_at=datetime(2026, 12, 22),
        ))
        db.session.commit()
    _start()
    assert _of(test_store_id, bob)["id"] == line
    assert _of(test_store_id, robert)["id"] != line


def test_start_leaves_a_line_two_logins_could_be_on(client, test_store_id):
    """Hers by the name, his by the email; and a login that is one line's
    by its name, another's by its email."""
    from_both = _line(test_store_id, "Ana Ruiz", email="ruiz@x.com")
    by_name = _login(test_store_id, "ana@x.com", name="Ana Ruiz")
    by_email = _login(test_store_id, "ruiz@x.com", name="Ruiz")
    old = _line(test_store_id, "Ali Raza", email="old@x.com")
    new = _line(test_store_id, "Ali", email="ali@x.com")
    ali = _login(test_store_id, "ali@x.com", name="Ali Raza")
    _start()
    for uid in (by_name, by_email, ali):
        assert _of(test_store_id, uid)["id"] not in (from_both, old, new)


@pytest.mark.parametrize("line, login, one_person", [
    ("Maria", "Omar Khan", False),
    ("Maria Khan", "Omar Khan", False),
    ("Maria de Leon", "Jose de la Rosa", False),
    ("Ana", "Ana Ruiz", True),
    ("José M. Ruiz", "Jose Ruiz", True),
    ("A. Raza", "Ali Raza", True),
    ("Maria", "", True),
])
def test_start_reads_the_names_beside_one_email(
    client, test_store_id, line, login, one_person,
):
    made = _line(test_store_id, line, email="shop@x.com")
    uid = _login(test_store_id, "shop@x.com", name=login)
    _start()
    assert (_of(test_store_id, uid)["id"] == made) is one_person
    assert len(_lines(test_store_id)) == (2 if one_person else 3)


def test_start_writes_a_join_in_the_log(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    ali = _line(test_store_id, "Ali", email="ali.home@x.com", phone="3055550001")
    same = _line(test_store_id, "Rosa", email="rosa@x.com", phone="305-555-0003")
    _login(test_store_id, "ali@x.com", name="Ali", phone="3055550002")
    _login(test_store_id, "rosa@x.com", name="Rosa", phone="3055550003")
    _start()
    with db_session():
        told = {
            row.target_id: row.summary
            for row in db.session.query(OperatorAuditLog).filter_by(
                store_id=test_store_id, action="link_employee_login")
        }
    assert set(told) == {str(ali), str(same)}
    # The email and the number that are not shown any more are not lost.
    assert "ali.home@x.com" in told[str(ali)] and "3055550001" in told[str(ali)]
    assert "Here before" not in told[str(same)]


def test_start_leaves_a_switched_off_person_off(client, test_store_id):
    from api.Modules.Tenancy.Models import StoreEmployee
    ali = _line(test_store_id, "Ali", email="ali@x.com")
    with db_session():
        db.session.get(StoreEmployee, ali).is_active = False
        db.session.commit()
    uid = _login(test_store_id, "ali@x.com", name="Ali")
    _start()
    mine = _of(test_store_id, uid)
    assert (mine["id"], mine["is_active"]) == (ali, False)


@pytest.mark.parametrize("worked", [False, True])
def test_start_lets_go_of_people_the_old_release_removed(
    client, test_store_id, links, worked,
):
    """In the minutes of a deploy the release before took a person off,
    and knew nothing of their line."""
    from api.Modules.Tenancy.Models import StoreMember
    tok = login_admin(client, test_store_id)
    _, bob = _bob_works_here(client, tok, links, test_store_id)
    if worked:
        _hours(test_store_id, _of(test_store_id, bob)["id"])
    with db_session():
        db.session.query(StoreMember).filter_by(user_id=bob).delete()
        db.session.commit()
    _start()
    left = [(e["name"], e["user_id"], e["is_active"])
            for e in _lines(test_store_id) if e["name"] != "Test Admin"]
    assert left == ([("Bob", None, False)] if worked else [])


def test_the_other_worker_finds_the_logins_done(client, test_store_id):
    """Both web workers start at once: the second one's list of logins is
    from before the first was through."""
    from api.Modules.Admin.Services.people_at_start import _give_records
    from api.Modules.Audit.Models import OperatorAuditLog
    _line(test_store_id, "Ali", email="ali@x.com")
    ali = _login(test_store_id, "ali@x.com", name="Ali")
    _start()
    _line(test_store_id, "Ali", email="ali@x.com")
    before = _lines(test_store_id)
    with db_session():
        _give_records(db.session, test_store_id, [ali])
        db.session.commit()
        assert db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, action="link_employee_login").count() == 1
    assert _lines(test_store_id) == before


def test_start_joins_the_same_name_when_there_is_one_of_each(
    client, test_store_id,
):
    from api.Modules.Audit.Models import OperatorAuditLog
    ali = _line(test_store_id, "ali  raza", email="ali.old@x.com", hourly_rate=15)
    uid = _login(test_store_id, "ali@x.com", name="Ali Raza")
    _start()
    mine = _of(test_store_id, uid)
    assert (mine["id"], mine["email"], mine["hourly_rate"]) == (ali, "ali@x.com", 15)
    with db_session():
        told = db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, action="link_employee_login",
        ).one()
        assert told.target_id == str(ali) and "ali@x.com" in told.summary


def test_start_does_not_guess_between_two_of_a_name(client, test_store_id):
    from api.Modules.Tenancy.Models import User
    # Two logins and one line of a name; two lines and one login of another;
    # and a line whose namesake with a login stopped working here.
    ali = _line(test_store_id, "Ali")
    logins = [_login(test_store_id, f"ali{n}@x.com", name="Ali") for n in (1, 2)]
    sams = [_line(test_store_id, "Sam"), _line(test_store_id, "Sam")]
    sam = _login(test_store_id, "sam@x.com", name="Sam")
    _start()
    for uid in (*logins, sam):
        assert _of(test_store_id, uid)["id"] not in (ali, *sams)
    # Nor on the next start, when one of the two is gone.
    with db_session():
        db.session.get(User, logins[0]).full_name = "Somebody"
        db.session.commit()
    _start()
    assert next(e for e in _lines(test_store_id) if e["id"] == ali)["user_id"] is None


@pytest.mark.parametrize("from_before", [False, True])
def test_start_counts_every_login_of_a_name(client, test_store_id, from_before):
    """One of the two John Smiths is on a line by his email, now or since
    long: the line called John Smith may still be either's."""
    one = _login(test_store_id, "john1@x.com", name="John Smith")
    first = _line(test_store_id, "John", email="john1@x.com",
                  user_id=one if from_before else None)
    second = _line(test_store_id, "John Smith")
    two = _login(test_store_id, "john2@x.com", name="John Smith")
    _start()
    assert _of(test_store_id, one)["id"] == first
    assert _of(test_store_id, two)["id"] not in (first, second)


def test_start_takes_nobody_off_their_line(client, test_store_id):
    """The line's name is the new login's, and the line is another's."""
    alicia = _login(test_store_id, "alicia@x.com", name="Alicia Gomez")
    hers = _line(test_store_id, "Ali", user_id=alicia)
    ali = _login(test_store_id, "ali@x.com", name="Ali")
    _start()
    assert _of(test_store_id, alicia)["id"] == hers
    assert _of(test_store_id, ali)["id"] != hers


def test_start_leaves_deleted_and_platform_logins_out(client, test_store_id):
    from api.Modules.Tenancy.Models import User
    gone = _login(test_store_id, "gone@x.com", name="Gone")
    old = _login(test_store_id, "cpa@x.com", name="Old Books", role="accountant")
    with db_session():
        db.session.get(User, gone).deleted_at = datetime(2026, 12, 1)
        db.session.commit()
    _start()
    held = {e["user_id"] for e in _lines(test_store_id)}
    assert gone not in held and old not in held


def test_a_second_start_changes_nothing(client, test_store_id):
    _login(test_store_id, "ali@x.com", name="Ali")
    _line(test_store_id, "Ali")
    _line(test_store_id, "Rosa", email="rosa@x.com")
    _start()
    before = _lines(test_store_id)
    _start()
    assert _lines(test_store_id) == before


def test_the_page_shows_the_email_they_sign_in_with(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _login(test_store_id, "new@x.com", name="Ali", phone="3055550101")
    ali = _line(test_store_id, "Ali", email="old@x.com", phone="3055550999",
                user_id=uid)
    row = next(r for r in _people(client, tok) if r["id"] == ali)
    assert (row["email"], row["phone"]) == ("new@x.com", "3055550101")
    _start()
    assert _of(test_store_id, uid)["email"] == "new@x.com"


# ── Adding and changing ──────────────────────────────────────────


@pytest.mark.parametrize("typed", ["ali@x.com", "ALI@X.com", "  Ali@x.com "])
@pytest.mark.parametrize("held", ["on the line", "by the login",
                                  "as the login's sign-in name"])
def test_adding_an_email_that_is_here_names_that_person(
    client, test_store_id, typed, held,
):
    tok = login_admin(client, test_store_id)
    uid = None if held == "on the line" else _login(
        test_store_id, "ali@x.com", name="Ali",
        email="ali@x.com" if held == "by the login" else "",
    )
    ali = _line(test_store_id, "Ali", user_id=uid,
                email="" if uid else "ali@x.com")
    before = _lines(test_store_id)
    r = _add(client, tok, name="Ali Two", email=typed)
    assert r.status_code == 409, r.text
    told = r.get_json()["detail"]
    assert told["employee_id"] == ali
    assert "Ali already uses this email" in told["field_errors"]["email"]
    assert _lines(test_store_id) == before


def test_an_email_of_another_store_is_not_given_away(client, test_store_id):
    tok = login_admin(client, test_store_id)
    b_id = _store("b-store")
    uid = _login(b_id, "bob@b.com", name="Bob")
    _line(b_id, "Bob", email="bob@b.com", user_id=uid)
    r = _add(client, tok, name="Robert", email="bob@b.com")
    assert r.status_code == 201, r.text
    assert "Bob" not in r.text.replace("bob@b.com", "")
    assert r.get_json()["login"] is None


def test_people_without_an_email_are_added(client, test_store_id):
    tok = login_admin(client, test_store_id)
    for name in ("Ali", "Rosa"):
        assert _add(client, tok, name=name).status_code == 201
        assert _add(client, tok, name=name, email="  ").status_code == 201


def test_changing_an_email_to_somebody_elses_is_refused(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali", email="ali@x.com").get_json()["id"]
    rosa = _add(client, tok, name="Rosa", email="rosa@x.com").get_json()["id"]
    before = _lines(test_store_id)
    r = _save(client, tok, rosa, name="Rosa D.", email="Ali@x.com")
    assert r.status_code == 409, r.text
    assert r.get_json()["detail"]["employee_id"] == ali
    assert _lines(test_store_id) == before


def test_saving_a_person_again_changes_nothing_about_their_login(
    client, test_store_id,
):
    tok = login_admin(client, test_store_id)
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    mine = _of(test_store_id, uid)
    before = _user(uid)
    r = _save(client, tok, mine["id"], name="Ali", email="ali@x.com",
              phone=mine["phone"], hourly_rate=11)
    assert r.status_code == 200, r.text
    assert _user(uid) == before
    assert _of(test_store_id, uid)["hourly_rate"] == 11


def test_an_old_username_login_can_be_saved(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _login(test_store_id, "ali_1", email="", name="Ali")
    _start()
    mine = _of(test_store_id, uid)
    r = _save(client, tok, mine["id"], name="Ali Raza", email="", phone="")
    assert r.status_code == 200, r.text
    assert _user(uid)["username"] == "ali_1"
    assert _user(uid)["full_name"] == "Ali Raza"
    assert _signs_in(client, test_store_id, "ali_1")


def test_an_old_username_keeps_working_beside_an_email(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _login(test_store_id, "ali_1", email="", name="Ali")
    _start()
    mine = _of(test_store_id, uid)
    r = _save(client, tok, mine["id"], email="ali@x.com", phone="3055550101")
    assert r.status_code == 200, r.text
    assert (_user(uid)["username"], _user(uid)["email"]) == ("ali_1", "ali@x.com")
    for typed in ("ali_1", "ali@x.com", "305-555-0101"):
        assert _signs_in(client, test_store_id, typed)
        assert not _signs_in(client, test_store_id, typed, password="wrong-one")


def test_an_email_signs_in_at_its_own_store_only(client, test_store_id):
    """The store picked beside an email or a phone is where it is looked
    for: a login of another store never opens."""
    b_id = _store("b-store")
    _login(b_id, "bob_1", email="bob@b.com", name="Bob", phone="3055550155")
    for typed in ("bob_1", "bob@b.com", "3055550155"):
        said = {"username": typed, "password": PW}
        here = client.post("/api/v2/auth/login",
                           json={**said, "store_id": test_store_id})
        assert here.status_code == 401, (typed, here.text)
        there = client.post("/api/v2/auth/login", json={**said, "store_id": b_id})
        assert there.status_code == 200, (typed, there.text)


def test_the_email_of_a_person_from_another_store_is_theirs(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    b_id, bob = _bob_works_here(client, tok, links, test_store_id)
    here = _of(test_store_id, bob)["id"]
    before = _user(bob)
    refused = _save(client, tok, here, email="other@x.com")
    assert refused.status_code == 422, refused.text
    assert "at their own store" in refused.text
    # What this store keeps about him is this store's.
    saved = _save(client, tok, here, name="Bob Here", email="bob@b.com",
                  phone="3055550000", payroll_enabled=True, hourly_rate=13)
    assert saved.status_code == 200, saved.text
    assert _user(bob) == before
    assert _of(test_store_id, bob)["phone"] == "3055550000"
    # He changes it himself: it is the new one here as well, and nothing
    # else of his profile comes along.
    me = login_employee(client, b_id, "bob@b.com", password=PW)
    r = client.put("/api/v2/auth/profile", headers=_h(me), json={
        "full_name": "Bobby", "email": "bobby@b.com", "phone": "3055550166",
    })
    assert r.status_code == 200, r.text
    after = _of(test_store_id, bob)
    assert (after["email"], after["name"], after["phone"]) == (
        "bobby@b.com", "Bob Here", "3055550000",
    )


def test_a_phone_signs_in_one_person(client, test_store_id):
    """Two people with one phone and one password: neither is opened,
    and nobody new gets a colleague's phone."""
    tok = login_admin(client, test_store_id)
    _login(test_store_id, "ana@x.com", name="Ana", phone="3055550101")
    ben = _login(test_store_id, "ben@x.com", name="Ben")
    _start()
    line = _of(test_store_id, ben)["id"]
    r = _save(client, tok, line, phone="(305) 555-0101")
    assert r.status_code == 422 and "already signs in" in r.text, r.text
    assert _user(ben)["phone"] == _of(test_store_id, ben)["phone"] == ""
    assert _save(client, tok, line, phone="3055550102").status_code == 200
    # His own again, written another way, is his.
    assert _save(client, tok, line, phone="305 555 0102").status_code == 200


def test_a_colleagues_phone_from_before_does_not_stop_a_save(
    client, test_store_id,
):
    """The shop's phone, the Admin's sign-in, was typed on Ana's line."""
    tok = login_admin(client, test_store_id)
    _login(test_store_id, "boss@x.com", name="Boss", phone="3055550101")
    ana = _login(test_store_id, "ana@x.com", name="Ana")
    line = _line(test_store_id, "Ana", phone="305-555-0101", user_id=ana)
    r = _save(client, tok, line, name="Ana R.", email="ana@x.com",
              phone="305-555-0101", hourly_rate=12)
    assert r.status_code == 200, r.text
    mine = _of(test_store_id, ana)
    assert (mine["hourly_rate"], mine["phone"]) == (12, "305-555-0101")
    # It is not hers to sign in with.
    assert _user(ana)["phone"] == ""
    assert _signs_in(client, test_store_id, "ana@x.com")


def test_two_who_share_a_phone_are_not_guessed_between(client, test_store_id):
    # From before it was checked.
    ana, _ = [
        _login(test_store_id, f"{name}@x.com", name=name, phone="3055550101")
        for name in ("ana", "ben")
    ]
    said = {"username": "3055550101", "password": PW, "store_id": test_store_id}
    r = client.post("/api/v2/auth/login", json=said)
    assert r.status_code == 401, r.text
    # A save that leaves the shared phone as it is goes through.
    _start()
    tok = login_admin(client, test_store_id)
    line = _of(test_store_id, ana)
    r = _save(client, tok, line["id"], name="Ana R.", phone=line["phone"])
    assert r.status_code == 200, r.text
    assert _signs_in(client, test_store_id, "ana@x.com")


def test_a_profile_takes_no_colleagues_email(client, test_store_id):
    tok = login_admin(client, test_store_id)
    _add(client, tok, name="Ann", email="ann@x.com")
    ben = _make_user(client, tok, "ben@x.com", "Ben")
    me = login_employee(client, test_store_id, "ben@x.com", password=PW)

    def put(**body):
        return client.put("/api/v2/auth/profile", headers=_h(me), json=body)
    r = put(email="Ann@x.com")
    assert r.status_code == 422, r.text
    assert "already uses this email" in (
        r.get_json()["detail"]["field_errors"]["email"])
    assert _user(ben)["email"] == _of(test_store_id, ben)["email"] == "ben@x.com"
    assert put(email="ben@x.com", full_name="Ben S.").status_code == 200
    assert put(email="ben.s@x.com").status_code == 200
    assert _of(test_store_id, ben)["email"] == "ben.s@x.com"


# ── Two lines that are one person ────────────────────────────────


def test_linking_a_login_leaves_one_line(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali Raza", email="ali.home@x.com",
               hourly_rate=15).get_json()["id"]
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    assert _of(test_store_id, uid)["id"] != ali
    r = _link(client, tok, ali, uid)
    assert r.status_code == 200, r.text
    mine = _of(test_store_id, uid)
    assert (mine["id"], mine["email"], mine["hourly_rate"]) == (ali, "ali@x.com", 15)
    assert [e["name"] for e in _lines(test_store_id)] == ["Ali Raza"]
    # A second click is the same answer.
    assert _link(client, tok, ali, uid).status_code == 200
    assert len(_lines(test_store_id)) == 1


@pytest.mark.parametrize("what", [
    "hours", "shift", "passkey", "transfer", "history", "payroll", "rate",
    "hired", "birthday", "schedule",
])
def test_linking_never_deletes_a_line_with_something_on_it(
    client, test_store_id, what,
):
    from api.Modules.Audit.Models import TransferAudit
    from api.Modules.Tenancy.Models import StoreEmployee
    from api.Modules.TimeClock.Models import StoreEmployeePasskey, TimeClockShift
    from api.Modules.Transfers.Models import Transfer
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali Raza").get_json()["id"]
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    own = _of(test_store_id, uid)["id"]
    with db_session():
        e = db.session.get(StoreEmployee, own)
        if what == "hours":
            pass
        elif what == "shift":
            db.session.add(TimeClockShift(
                store_id=test_store_id, store_employee_id=own,
                shift_date=date(2026, 12, 30), start_time=time(9),
                end_time=time(17),
            ))
        elif what == "passkey":
            db.session.add(StoreEmployeePasskey(
                store_id=test_store_id, store_employee_id=own,
                credential_id=b"c1", public_key=b"k1",
            ))
        elif what in ("transfer", "history"):
            t = Transfer(store_id=test_store_id, created_by=uid,
                         send_date=date(2026, 12, 1), company="Intermex",
                         sender_name="S", send_amount=10,
                         employee_id=own if what == "transfer" else None)
            db.session.add(t)
            db.session.flush()
            if what == "history":
                db.session.add(TransferAudit(
                    store_id=test_store_id, transfer_id=t.id,
                    employee_id=own, action="created",
                ))
        elif what == "payroll":
            e.payroll_enabled = True
        elif what == "rate":
            e.hourly_rate = 9
        elif what == "hired":
            e.hired_on = date(2026, 1, 5)
        elif what == "birthday":
            e.date_of_birth = date(1990, 1, 5)
        elif what == "schedule":
            e.payroll_schedule = "weekly"
        db.session.commit()
    if what == "hours":
        _hours(test_store_id, own)
    before = _lines(test_store_id)
    r = _link(client, tok, ali, uid)
    assert r.status_code == 422, r.text
    assert "Ali has payroll, hours or transfers" in r.text
    assert _lines(test_store_id) == before


def test_a_person_with_a_login_takes_no_second(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _of(test_store_id, _make_user(client, tok, "ali@x.com", "Ali"))
    rosa = _make_user(client, tok, "rosa@x.com", "Rosa")
    before = _lines(test_store_id)
    r = _link(client, tok, ali["id"], rosa)
    assert r.status_code == 422 and "already has a login" in r.text
    assert _lines(test_store_id) == before


def test_unlinking_makes_two_people_each_once(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali Raza", hourly_rate=15).get_json()["id"]
    uid = _make_user(client, tok, "sam@x.com", "Sam")
    assert _link(client, tok, ali, uid).status_code == 200
    r = client.delete(f"/api/v2/admin/employees/{ali}/link", headers=_h(tok))
    assert r.status_code == 200, r.text
    assert (r.get_json()["login"], r.get_json()["email"]) == (None, "")
    mine = _of(test_store_id, uid)
    assert mine["id"] != ali and mine["email"] == "sam@x.com"
    assert mine["payroll_enabled"] is False
    assert len(_lines(test_store_id)) == 2
    assert _signs_in(client, test_store_id, "sam@x.com")


def test_unlinking_never_puts_the_login_on_a_third_person(client, test_store_id):
    from api.Modules.Tenancy.Models import StoreEmployee
    tok = login_admin(client, test_store_id)
    ana = _login(test_store_id, "family@x.com", name="Ana Ruiz")
    hers = _line(test_store_id, "Ana Ruiz", email="family@x.com", user_id=ana)
    his = _line(test_store_id, "Ana", email="family@x.com")
    with db_session():
        db.session.get(StoreEmployee, his).is_active = False
        db.session.commit()
    r = client.delete(f"/api/v2/admin/employees/{hers}/link", headers=_h(tok))
    assert r.status_code == 200, r.text
    assert _of(test_store_id, ana)["id"] not in (hers, his)
    other = next(e for e in _lines(test_store_id) if e["id"] == his)
    assert (other["user_id"], other["is_active"]) == (None, False)


# ── A login goes ─────────────────────────────────────────────────


def _delete_login(client, store_id, uid):
    sa = login_superadmin(client)
    r = client.delete(f"/api/v2/superadmin/stores/{store_id}/users/{uid}",
                      headers=_h(sa))
    assert r.status_code == 200, r.text


def test_deleting_a_login_takes_its_empty_line(client, test_store_id):
    tok = login_admin(client, test_store_id)
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    _delete_login(client, test_store_id, uid)
    assert _lines(test_store_id) == []
    _start()
    assert uid not in {e["user_id"] for e in _lines(test_store_id)}


def test_deleting_a_login_keeps_a_person_with_hours(
    client, test_store_id, links,
):
    tok = login_admin(client, test_store_id)
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    ali = _of(test_store_id, uid)["id"]
    _hours(test_store_id, ali)
    _delete_login(client, test_store_id, uid)
    (left,) = _lines(test_store_id)
    assert (left["id"], left["user_id"], left["is_active"]) == (ali, None, True)


@pytest.mark.parametrize("worked", [False, True])
def test_removing_a_person_from_another_store(
    client, test_store_id, links, worked,
):
    tok = login_admin(client, test_store_id)
    _, bob = _bob_works_here(client, tok, links, test_store_id)
    here = _of(test_store_id, bob)["id"]
    if worked:
        _hours(test_store_id, here)
    # Unlinking is not how somebody from another store leaves.
    assert client.delete(f"/api/v2/admin/employees/{here}/link",
                         headers=_h(tok)).status_code == 422
    r = client.delete(f"/api/v2/admin/members/{bob}", headers=_h(tok))
    assert r.status_code == 200, r.text
    left = _lines(test_store_id)
    if not worked:
        assert left == []
        return
    ((line),) = left
    assert (line["id"], line["user_id"], line["is_active"]) == (here, None, False)
    _start()
    assert _lines(test_store_id)[0] == line


def test_a_person_who_comes_back_is_active_again(client, test_store_id, links):
    from api.Modules.Tenancy.Models import StoreEmployee
    tok = login_admin(client, test_store_id)
    b_id, bob = _bob_works_here(client, tok, links, test_store_id)
    here = _of(test_store_id, bob)["id"]
    _hours(test_store_id, here)
    assert client.delete(f"/api/v2/admin/members/{bob}",
                         headers=_h(tok)).status_code == 200
    made = _invite(client, tok, "bob@b.com", store_employee_id=here)
    me = login_employee(client, b_id, "bob@b.com", password=PW)
    assert client.post(f"/api/v2/auth/invites/{made['id']}/accept",
                       headers=_h(me)).status_code == 200
    assert (_of(test_store_id, bob)["id"], _of(test_store_id, bob)["is_active"]
            ) == (here, True)
    # The same for a login made for somebody who was switched off.
    ali = _add(client, tok, name="Ali", email="ali@x.com").get_json()["id"]
    assert _save(client, tok, ali, is_active=False).status_code == 200
    uid = _make_user(client, tok, "ali@x.com", "Ali")
    with db_session():
        assert db.session.get(StoreEmployee, ali).user_id == uid
        assert db.session.get(StoreEmployee, ali).is_active is True


def test_cleaning_up_their_own_store_leaves_the_line_here(
    client, test_store_id, links,
):
    from api.Modules.Billing.Services.retention import purge_expired_stores
    from api.Modules.Tenancy.Models import Store, User
    tok = login_admin(client, test_store_id)
    b_id, bob = _bob_works_here(client, tok, links, test_store_id)
    here = _of(test_store_id, bob)["id"]
    _hours(test_store_id, here)
    with db_session():
        s = db.session.get(Store, b_id)
        s.plan = "inactive"
        s.canceled_at = datetime(2025, 1, 1)
        s.data_retention_until = datetime(2025, 7, 1)
        db.session.commit()
        assert purge_expired_stores(db.session) == 1
        db.session.commit()
        assert db.session.get(User, bob) is None
    (line,) = _lines(test_store_id)
    assert (line["id"], line["user_id"], line["is_active"]) == (here, None, False)


# ── Who may ──────────────────────────────────────────────────────


def test_a_person_above_you_is_not_yours_to_change(client, test_store_id, links):
    tok = login_admin(client, test_store_id)
    _, bob = _bob_works_here(client, tok, links, test_store_id)
    _start()
    _team_rights(test_store_id, "lead@x.com")
    lead = login_employee(client, test_store_id, "lead@x.com", password=PW)
    rows = {r["name"]: r for r in _people(client, lead)}
    assert rows["Bob"]["login"]["can_manage"] is False
    assert rows["Test Admin"]["login"]["can_manage"] is False
    before = _lines(test_store_id)
    for name in ("Bob", "Test Admin"):
        for body in ({"name": "Renamed"}, {"phone": "3055550000"},
                     {"is_active": False}, {"hourly_rate": 99},
                     {"payroll_enabled": True}, {"hired_on": "2026-01-05"}):
            r = _save(client, lead, rows[name]["id"], **body)
            assert r.status_code == 403, (name, body, r.text)
        assert client.delete(
            f"/api/v2/admin/employees/{rows[name]['id']}/link", headers=_h(lead),
        ).status_code == 403
    assert _lines(test_store_id) == before
    assert _user(bob)["full_name"] == "Bob"


def test_another_stores_people_stay_theirs(client, test_store_id, links):
    tok = login_admin(client, test_store_id)
    b_id, bob = _bob_works_here(client, tok, links, test_store_id)
    _start()
    theirs = _of(b_id, bob)["id"]
    assert theirs not in {r["id"] for r in _people(client, tok)}
    assert _save(client, tok, theirs, name="X").status_code == 404
    mine = _add(client, tok, name="Ali").get_json()["id"]
    assert _link(client, tok, mine, bob).status_code == 422
    # Another store's Admin sees that store's lines, not this one's.
    _login(b_id, "boss@b.com", name="Boss", role="admin")
    boss = login_employee(client, b_id, "boss@b.com", password=PW)
    assert "Test Admin" not in {r["name"] for r in _people(client, boss)}


# ── Payroll on and off ───────────────────────────────────────────


def test_people_from_before_have_payroll_on(tmp_path, monkeypatch):
    """The migration itself, over a table with people in it."""
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from importlib import util
    from pathlib import Path
    path = next(Path("alembic/versions").glob("b9d3f6a1c8e5_*.py"))
    spec = util.spec_from_file_location("one_line_per_store", path)
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine(f"sqlite:///{tmp_path}/before.db")
    with engine.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE tenancy_store_employee (id INTEGER PRIMARY KEY, "
            "store_id INTEGER NOT NULL, name VARCHAR(120), user_id INTEGER)"))
        conn.execute(sa.text(
            "CREATE UNIQUE INDEX ix_tenancy_store_employee_user_id "
            "ON tenancy_store_employee (user_id)"))
        conn.execute(sa.text(
            "INSERT INTO tenancy_store_employee VALUES "
            "(1, 1, 'Ali', 7), (2, 1, 'Rosa', NULL), (3, 1, 'Sam', NULL)"))
        with Operations.context(MigrationContext.configure(conn)):
            for _ in range(2):      # a second run does nothing
                module.upgrade()
            on = conn.execute(sa.text(
                "SELECT payroll_enabled FROM tenancy_store_employee")).scalars()
            assert [bool(v) for v in on] == [True] * 3
            conn.execute(sa.text(
                "INSERT INTO tenancy_store_employee (id, store_id, name, user_id)"
                " VALUES (4, 2, 'Ali', 7)"))       # the same login elsewhere
            with pytest.raises(sa.exc.IntegrityError):
                conn.execute(sa.text(
                    "INSERT INTO tenancy_store_employee "
                    "(id, store_id, name, user_id) VALUES (5, 1, 'Ali', 7)"))
            module.downgrade()
    with engine.connect() as conn:
        cols = {c["name"] for c in sa.inspect(conn).get_columns("tenancy_store_employee")}
        assert "payroll_enabled" not in cols


def test_payroll_is_what_the_form_said(client, test_store_id):
    tok = login_admin(client, test_store_id)
    assert _add(client, tok, name="Ali").get_json()["payroll_enabled"] is True
    off = _add(client, tok, name="Rosa", payroll_enabled=False).get_json()
    assert off["payroll_enabled"] is False
    on = _save(client, tok, off["id"], payroll_enabled=True).get_json()
    assert on["payroll_enabled"] is True
    # A save that does not name it leaves it.
    assert _save(client, tok, off["id"],
                 name="Rosa D.").get_json()["payroll_enabled"] is True


def test_switching_payroll_off_keeps_what_was_typed(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali", hourly_rate=15, hired_on="2026-01-05",
               payroll_schedule="weekly").get_json()["id"]
    for on in (False, True):
        row = _save(client, tok, ali, payroll_enabled=on).get_json()
        assert row["payroll_enabled"] is on
        assert (row["hourly_rate"], row["hired_on"], row["payroll_schedule"]) == (
            15, "2026-01-05", "weekly",
        )


def _new_entry(client, tok, employee_id):
    return client.post("/api/v2/admin/timeclock", headers=_h(tok), json={
        "store_employee_id": employee_id,
        "clock_in_at": "2026-12-01T14:00:00Z",
        "clock_out_at": "2026-12-01T22:00:00Z",
    })


def test_no_new_entry_for_a_person_with_payroll_off(client, test_store_id):
    from api.Modules.TimeClock.Models import TimeClockEntry
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali").get_json()["id"]
    rosa = _add(client, tok, name="Rosa", payroll_enabled=False).get_json()["id"]
    roster = client.get("/api/v2/timeclock/roster", headers=_h(tok)).get_json()
    assert {e["name"]: e["payroll_enabled"] for e in roster["employees"]} == {
        "Ali": True, "Rosa": False,
    }
    assert _new_entry(client, tok, ali).status_code == 201
    r = _new_entry(client, tok, rosa)
    assert r.status_code == 422, r.text
    assert "Payroll is off for Rosa" in r.text
    with db_session():
        assert db.session.query(TimeClockEntry).filter_by(
            store_employee_id=rosa).count() == 0


def _punch(client, tok, what, employee_id):
    return client.post(f"/api/v2/timeclock/{what}", headers=_h(tok),
                       json={"store_employee_id": employee_id})


def test_no_clock_in_with_payroll_off(client, test_store_id):
    from api.Modules.TimeClock.Models import TimeClockEntry
    tok = login_admin(client, test_store_id)
    rosa = _add(client, tok, name="Rosa", payroll_enabled=False).get_json()["id"]
    r = _punch(client, tok, "clock-in", rosa)
    assert r.status_code == 409, r.text
    assert "Payroll is off for Rosa" in r.text
    with db_session():
        assert db.session.query(TimeClockEntry).filter_by(
            store_employee_id=rosa).count() == 0
    assert _save(client, tok, rosa, payroll_enabled=True).status_code == 200
    assert _punch(client, tok, "clock-in", rosa).status_code in (200, 201)


def test_a_shift_that_is_open_can_be_finished_with_payroll_off(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali").get_json()["id"]
    assert _punch(client, tok, "clock-in", ali).status_code in (200, 201)
    assert _save(client, tok, ali, payroll_enabled=False).status_code == 200
    on_the_clock = client.get("/api/v2/timeclock/status", headers=_h(tok)).get_json()
    assert [e["store_employee_id"] for e in on_the_clock["open_entries"]] == [ali]
    for step in ("break/start", "break/stop", "clock-out"):
        r = _punch(client, tok, step, ali)
        assert r.status_code == 200, (step, r.text)
    assert r.get_json()["entry"]["clock_out_at"]
    assert _punch(client, tok, "clock-in", ali).status_code == 409


def test_punch_credentials_list_who_punches(client, test_store_id):
    from api.Modules.TimeClock.Models import StoreEmployeePasskey
    tok = login_admin(client, test_store_id)
    ids = {n: _add(client, tok, name=n).get_json()["id"]
           for n in ("Ali", "Luis", "Mona", "Rosa")}
    assert _punch(client, tok, "clock-in", ids["Luis"]).status_code == 201
    with db_session():
        db.session.add(StoreEmployeePasskey(
            store_id=test_store_id, store_employee_id=ids["Mona"],
            credential_id=b"mona", public_key=b"k", sign_count=0, name="Mona"))
        db.session.commit()
    for name in ("Luis", "Mona", "Rosa"):
        assert _save(client, tok, ids[name], payroll_enabled=False).status_code == 200
    rows = client.get("/api/v2/admin/timeclock/credentials",
                      headers=_h(tok)).get_json()["rows"]
    # Rosa has nothing from before; the Admin's own line is off too.
    assert [r["employee_name"] for r in rows] == ["Ali", "Luis", "Mona"]


def _plan(client, tok, employee_id):
    return client.post("/api/v2/admin/timeclock/shifts", headers=_h(tok), json={
        "store_employee_id": employee_id, "shift_date": "2026-12-07",
        "start_time": "09:00", "end_time": "17:00", "notes": "",
    })


def _planned(client, tok):
    r = client.get("/api/v2/admin/timeclock/shifts?from=2026-12-07&to=2026-12-14",
                   headers=_h(tok))
    assert r.status_code == 200, r.text
    return [(s["employee_name"], s["end_time"][:5]) for s in r.get_json()["rows"]]


def test_no_new_shift_for_a_person_with_payroll_off(client, test_store_id):
    tok = login_admin(client, test_store_id)
    rosa = _add(client, tok, name="Rosa", payroll_enabled=False).get_json()["id"]
    r = _plan(client, tok, rosa)
    assert r.status_code == 422, r.text
    assert "Payroll is off for Rosa" in r.text
    assert _planned(client, tok) == []


def test_a_planned_shift_stays_when_payroll_is_switched_off(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali").get_json()["id"]
    rosa = _add(client, tok, name="Rosa", payroll_enabled=False).get_json()["id"]
    shift = _plan(client, tok, ali).get_json()["id"]
    assert _save(client, tok, ali, payroll_enabled=False).status_code == 200
    assert _planned(client, tok) == [("Ali", "17:00")]

    def change(**body):
        return client.patch(f"/api/v2/admin/timeclock/shifts/{shift}",
                            headers=_h(tok), json=body)

    # The page sends the person with every save.
    assert change(store_employee_id=ali, end_time="15:00").status_code == 200
    assert _planned(client, tok) == [("Ali", "15:00")]
    r = change(store_employee_id=rosa)
    assert r.status_code == 422, r.text
    assert "Payroll is off for Rosa" in r.text
    assert _planned(client, tok) == [("Ali", "15:00")]
    gone = client.delete(f"/api/v2/admin/timeclock/shifts/{shift}", headers=_h(tok))
    assert gone.status_code == 204
    assert _planned(client, tok) == []


def test_no_missed_shift_for_a_person_with_payroll_off(client, test_store_id):
    """They cannot clock in, so the email does not say they did not."""
    from datetime import date

    from api.Modules.Notifications.Services.missed_shifts import find_missed_shifts
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali").get_json()["id"]
    rosa = _add(client, tok, name="Rosa").get_json()["id"]
    luis = _add(client, tok, name="Luis").get_json()["id"]
    for person in (ali, rosa, luis):
        assert _plan(client, tok, person).status_code == 201
    assert _save(client, tok, rosa, payroll_enabled=False).status_code == 200
    assert _save(client, tok, luis, is_active=False).status_code == 200
    with db_session():
        missed = find_missed_shifts(
            db.session, store_id=test_store_id, on_date=date(2026, 12, 7))
        assert [s.store_employee_id for s in missed] == [ali]


def test_old_hours_stay_when_payroll_is_switched_off(client, test_store_id):
    tok = login_admin(client, test_store_id)
    ali = _add(client, tok, name="Ali").get_json()["id"]
    entry = _new_entry(client, tok, ali).get_json()["entry"]["id"]
    assert _save(client, tok, ali, payroll_enabled=False).status_code == 200
    listed = client.get(
        "/api/v2/admin/timeclock?from=2026-11-30&to=2026-12-02", headers=_h(tok))
    assert listed.status_code == 200, listed.text
    assert entry in [e["id"] for e in listed.get_json()["rows"]]
    fixed = client.put(f"/api/v2/admin/timeclock/{entry}", headers=_h(tok),
                       json={"clock_out_at": "2026-12-01T21:00:00Z"})
    assert fixed.status_code == 200, fixed.text
    assert fixed.get_json()["entry"]["hours_worked"] == 7
