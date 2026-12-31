"""Custom fields (Chart of accounts, Custom fields): the lines a store
adds to its Daily book, behind a box of their own that no store holds
until the platform turns it on (owner, 2026-12-29: "store walay ko add
line ki permission nahi do").

Each test is a row of ``api/Modules/StoreBook/SCENARIOS.md``.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from api.Core.Permissions import check_permission
from api.Modules.RetailPL.Services import retail_pl
from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import PosMerchandiseMap
from api.Modules.StoreBook.Models import (
    StoreBookAccount, StoreBookLine, StoreDailyEntry, StoreDailyLineValue,
    StorePaymentType,
)
from api.Modules.StoreBook.Services import apply_import
from api.Modules.StoreBook.Services.register_day import IMPORT_SOURCE
from api.Modules.StoreBook.Services.register_day import REGISTER_DAY_FLAG
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules, turn_on_retail
from tests.conftest import (
    login_admin, login_employee, login_superadmin, make_employee_client,
)
from tests.Modules.StoreBook.test_register_day import (
    DAY, DAY_ISO, _header, _ready_store, _store,
)

BOOK = "/api/v2/storebook"
URL = f"{BOOK}/lines"
UPDATE, DELETE = "custom_fields.update", "custom_fields.delete"
ICE = {"name": "Ice bags", "column": "sales", "category": "revenue"}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _retail(test_store_id):
    turn_on_retail(test_store_id)


@pytest.fixture
def admin(client, test_store_id):
    """The store's Admin while the platform sets the store up."""
    give_admin_boxes(test_store_id, UPDATE)
    return _h(login_admin(client, test_store_id))


def _add(client, h, **over):
    r = client.post(URL, headers=h, json={**ICE, **over})
    assert r.status_code == 200, r.text
    name = over.get("name", ICE["name"])
    return next(x["key"] for x in r.json()["lines"]
                if x["custom"] and not x["hidden"] and x["name"] == name)


def _day(client, h, day=DAY_ISO):
    return client.get(f"{BOOK}/{day}", headers=h).json()


def _shown(sheet, column):
    layout = next((c for c in sheet["layout"] if c["column"] == column), {"sections": []})
    return [f["key"] for s in layout["sections"] for f in s["fields"]]


def _type(client, h, key, cents, day=DAY_ISO):
    r = client.patch(f"{BOOK}/{day}", headers=h, json={"values": {key: cents}})
    assert r.status_code == 200, r.text
    return r.json()


# ── Who ────────────────────────────────────────────────────────


def _ask(client, h, what):
    if what == "see":
        return client.get(URL, headers=h)
    if what == "add":
        return client.post(URL, headers=h, json=ICE)
    if what == "switch":
        return client.patch(f"{URL}/cards", headers=h, json={"hidden": True})
    return client.delete(f"{URL}/line:987654", headers=h)


# 404: allowed, and there is no such field.
OPEN = {"see": 200, "add": 200, "switch": 200, "delete": 403}
SHUT = {"see": 403, "add": 403, "switch": 403, "delete": 403}
PEOPLE = {
    "admin": SHUT,
    "admin with the box": OPEN,
    "admin with both boxes": {**OPEN, "delete": 404},
    "admin with Delete alone": {**SHUT, "delete": 404},
    "no box": SHUT,
    "daily book": SHUT,
    "chart of accounts": SHUT,
    # A box a person holds opens nothing while the store's Admin lacks it.
    "custom fields": SHUT,
    "custom fields + delete": SHUT,
    "custom fields, the admin too": OPEN,
    "custom fields + delete, the admin too": {**OPEN, "delete": 404},
    "custom fields + delete, the admin Edit alone": OPEN,
}
ADMINS = {
    "admin": (), "admin with the box": (UPDATE,),
    "admin with both boxes": (UPDATE, DELETE),
    "admin with Delete alone": (DELETE,),
}
OTHERS = {
    "no box": {},
    "daily book": {"day_close": {"read": True, "update": True}},
    "chart of accounts": {"chart_of_accounts": {"update": True, "delete": True}},
    "custom fields": {"custom_fields": {"update": True}},
    "custom fields + delete": {"custom_fields": {"update": True, "delete": True}},
}
THE_ADMIN_TOO = {
    "": (), "the admin too": (UPDATE, DELETE), "the admin Edit alone": (UPDATE,),
}


def _person(client, sid, who):
    boxes, _, too = who.partition(", ")
    if boxes in OTHERS:
        give_admin_boxes(sid, *THE_ADMIN_TOO[too])
        c, jwt = make_employee_client(sid, permissions=OTHERS[boxes])
        return c, _h(jwt)
    if ADMINS[who]:
        give_admin_boxes(sid, *ADMINS[who])
    return client, _h(login_admin(client, sid))


@pytest.mark.parametrize("feed", [False, True], ids=["by hand", "register"])
@pytest.mark.parametrize("who", PEOPLE)
def test_who_may_do_what_with_custom_fields(client, test_store_id, who, feed):
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=feed)
    c, h = _person(client, test_store_id, who)
    assert {what: _ask(c, h, what).status_code for what in SHUT} == PEOPLE[who]
    with db_session():
        made = db.session.query(StoreBookLine).filter_by(store_id=test_store_id).count()
    assert (made > 0) == (PEOPLE[who]["add"] == 200)


@pytest.mark.parametrize("who", [
    "admin with both boxes", "custom fields + delete, the admin too",
])
def test_the_retail_module_off_closes_custom_fields(client, test_store_id, who):
    c, h = _person(client, test_store_id, who)
    set_store_modules(test_store_id, "module_day_close", enabled=False)
    assert {what: _ask(c, h, what).status_code for what in SHUT} == SHUT


def test_the_platform_turns_it_on_for_one_store_and_off_again(client, test_store_id):
    """A store is set up with the box on, then it is taken away: what was
    made stays, with its money, and nobody there adds another."""
    sa = _h(login_superadmin(client))
    role = f"/api/v2/superadmin/stores/{test_store_id}/admin-role"
    held = client.get(role, headers=sa).json()["held"]
    assert not {UPDATE, DELETE} & set(held)
    r = client.put(role, headers=sa, json={"grants": sorted({*held, UPDATE})})
    assert r.status_code == 200, r.text
    assert check_permission("admin", test_store_id, "custom_fields", "update")
    assert not check_permission("admin", test_store_id, "custom_fields", "delete")

    h = _h(login_admin(client, test_store_id))
    key = _add(client, h)
    before = _type(client, h, key, 1_500)

    client.put(role, headers=sa, json={"grants": sorted(held)})
    after = _day(client, h)
    assert after["values"] == before["values"] and after["totals"] == before["totals"]
    assert key in _shown(after, "sales")
    assert client.post(URL, headers=h, json={**ICE, "name": "Propane"}).status_code == 403
    assert client.patch(f"{URL}/{key}", headers=h, json={"name": "Ice"}).status_code == 403
    # The amount is still theirs to type.
    assert _type(client, h, key, 2_000)["values"][key] == 2_000


def test_an_admin_without_the_box_gives_it_to_nobody(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    role = {"name": "Shift lead", "matrix": {
        "day_close": {"read": True}, "custom_fields": {"update": True}}}
    r = client.post("/api/v2/admin/roles", headers=h, json=role)
    assert r.status_code == 403 and "custom_fields.update" in r.json()["detail"]
    # With the box they may.
    give_admin_boxes(test_store_id, UPDATE)
    r = client.post("/api/v2/admin/roles", headers=h, json={**role, "name": "Setup"})
    assert r.status_code < 300, r.text


def test_taken_back_from_the_admin_nobody_there_keeps_it(client, test_store_id):
    """Set up with the box on, and a role made with it then. Off again:
    whoever wears that role, or is given it later, opens nothing; on
    again for the next change, the role has it as before."""
    from api.Modules.Tenancy.Models import User
    sa, sid = _h(login_superadmin(client)), test_store_id
    store = f"/api/v2/superadmin/stores/{sid}"
    held = client.get(f"{store}/admin-role", headers=sa).json()["held"]

    def admin_holds(*boxes):
        r = client.put(f"{store}/admin-role", headers=sa,
                       json={"grants": sorted({*held, *boxes})})
        assert r.status_code == 200, r.text

    admin_holds(UPDATE, DELETE)
    h = _h(login_admin(client, sid))
    r = client.post("/api/v2/admin/roles", headers=h, json={
        "name": "Setup", "matrix": {
            "day_close": {"read": True, "update": True},
            "custom_fields": {"update": True, "delete": True}}})
    assert r.status_code < 300, r.text
    people = []
    for _ in range(2):
        c, _jwt = make_employee_client(sid)
        with db_session():
            user = db.session.query(User).filter_by(
                store_id=sid, role="employee").order_by(User.id.desc()).first()
            people.append((c, int(user.id), str(user.username)))

    def wears(person):
        c, uid, username = person
        r = client.put(f"{store}/users/{uid}/role", headers=sa,
                       json={"role_id": _setup_role(sid)})
        assert r.status_code == 200, r.text
        return c, _h(login_employee(c, sid, username))

    first = wears(people[0])
    assert {what: _ask(*first, what).status_code for what in SHUT} == {
        **OPEN, "delete": 404}
    admin_holds()
    second = wears(people[1])
    for person in (first, second):
        assert {what: _ask(*person, what).status_code for what in SHUT} == SHUT
        # The day is still theirs to fill.
        assert client.get(f"{BOOK}/{DAY_ISO}", headers=person[1]).status_code == 200
    admin_holds(UPDATE)
    assert {what: _ask(*first, what).status_code for what in SHUT} == {
        **OPEN, "add": 422}


def _setup_role(sid):
    from api.Modules.Tenancy.Models import StoreRole
    with db_session():
        return int(db.session.query(StoreRole).filter_by(
            store_id=sid, name="Setup").one().id)


def test_a_role_saved_before_the_box_does_not_hold_it(test_store_id):
    from api.Core.Permissions import set_store_permissions
    set_store_permissions(test_store_id, "employee", {
        "day_close": {"read": True, "update": True},
        "chart_of_accounts": {"update": True, "delete": True},
    })
    assert check_permission("employee", test_store_id, "chart_of_accounts", "update")
    for action in ("update", "delete"):
        assert not check_permission("employee", test_store_id, "custom_fields", action)


def test_in_or_out_for_a_department_needs_no_custom_fields_box(client, test_store_id):
    """In / Out on the Departments tab still makes the department's own
    line: that is the register's money, not a field somebody typed."""
    from api.Modules.DayClose.Models import Department
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    with db_session():
        dept = Department(
            store_id=test_store_id, name="Propane", department_type="service",
            is_active=True,
        )
        db.session.add(dept)
        db.session.commit()
        dept_id = int(dept.id)
    h = _h(login_admin(client, test_store_id))
    r = client.put(f"{BOOK}/accounts", headers=h, json={
        "departments": [{"department_id": dept_id, "line": "in"}]})
    assert r.status_code == 200, r.text
    assert "Propane" in [x["name"] for x in r.json()["lines"] if x["custom"]]
    assert client.get(URL, headers=h).status_code == 403


# ── What a field does ──────────────────────────────────────────


def test_a_field_is_on_its_card_and_in_the_days_count(client, test_store_id, admin):
    ice = _add(client, admin)
    rent = _add(client, admin, name="Rent paid", column="tenders", category="expense")
    sheet = _day(client, admin)
    assert ice in _shown(sheet, "sales") and rent in _shown(sheet, "tenders")
    _type(client, admin, ice, 5_000)
    sheet = _type(client, admin, rent, 3_000)
    assert sheet["totals"]["sales_cents"] == 5_000
    assert sheet["totals"]["tenders_cents"] == 3_000
    assert sheet["totals"]["over_short_cents"] == -2_000


def test_minus_money_in_out_lowers_what_went_out(client, test_store_id, admin):
    """A refund from a repair man: typed with a minus in the field it was
    paid from."""
    rent = _add(client, admin, name="Repairs", column="tenders", category="expense")
    sheet = _type(client, admin, rent, -3_000)
    assert sheet["totals"]["tenders_cents"] == -3_000
    assert sheet["totals"]["over_short_cents"] == -3_000
    assert _pl(test_store_id) == (0, -3_000)


@pytest.mark.parametrize("column,category,sales,expenses", [
    ("sales", "revenue", 5_000, 0), ("sales", "liability", 0, 0),
    ("tenders", "expense", 0, 5_000), ("tenders", "tender", 0, 0),
])
def test_the_tick_decides_what_the_retail_pl_counts(
    client, test_store_id, admin, column, category, sales, expenses,
):
    key = _add(client, admin, column=column, category=category)
    _type(client, admin, key, 5_000)
    assert _pl(test_store_id) == (sales, expenses)


def _pl(store_id):
    with db_session():
        pl = retail_pl(db.session, store_id, DAY.replace(day=1), DAY)
        return tuple(
            sum(x.amount_cents for x in lines if x.key.startswith("line:"))
            for lines in (pl.sales, pl.expenses)
        )


@pytest.mark.parametrize("ticked,not_ticked,column", [
    ("revenue", "liability", "sales"), ("expense", "tender", "tenders"),
])
def test_the_tick_never_moves_the_drawer(
    client, admin, ticked, not_ticked, column,
):
    """The Retail P&L is the tick's; over / short counts the money."""
    key = _add(client, admin, column=column, category=ticked)
    before = _type(client, admin, key, 10_000)["totals"]
    client.patch(f"{URL}/{key}", headers=admin, json={"category": not_ticked})
    after = _day(client, admin)["totals"]
    assert before == after and abs(after["over_short_cents"]) == 10_000


def test_a_changed_tick_reaches_the_months_before(client, test_store_id, admin):
    """The form says so: what a field is, is asked on every read."""
    key = _add(client, admin)
    _type(client, admin, key, 5_000)
    assert _pl(test_store_id) == (5_000, 0)
    r = client.patch(f"{URL}/{key}", headers=admin, json={"category": "liability"})
    assert r.status_code == 200, r.text
    assert _pl(test_store_id) == (0, 0)
    assert _day(client, admin)["values"][key] == 5_000


def test_the_same_field_sent_twice_is_one(client, test_store_id, admin):
    _add(client, admin)
    for name in ("Ice bags", " ice  BAGS "):
        r = client.post(URL, headers=admin, json={**ICE, "name": name})
        assert r.status_code == 422
        assert r.json()["detail"] == "There is already a field named 'Ice bags'."
    with db_session():
        assert db.session.query(StoreBookLine).filter_by(
            store_id=test_store_id, builtin_key=None).count() == 1


def _row(client, h, key):
    return next((x for x in client.get(URL, headers=h).json()["lines"] if x["key"] == key), None)


def _delete(client, h, key):
    r = client.delete(f"{URL}/{key}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def platform(test_store_id, admin):
    """The Admin with Delete as well."""
    give_admin_boxes(test_store_id, DELETE)
    return admin


OLD_DAY = "2020-01-02"


@pytest.mark.parametrize("name", ["Ice bags", " ice  BAGS "])
def test_a_deleted_name_comes_back_with_its_days(client, test_store_id, platform, name):
    """The same row, so its old days and its tick are there; a page that
    did not know it was deleted sends its own tick, and no month before
    moves for that."""
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    r = client.post(URL, headers=platform, json={**ICE, "name": name, "category": "liability"})
    assert r.status_code == 200, r.text
    row = _row(client, platform, key)
    assert (row["name"], row["hidden"], row["category"]) == ("Ice bags", False, "revenue")
    assert key in _shown(_day(client, platform, OLD_DAY), "sales")
    assert _day(client, platform)["values"][key] == 1_500
    assert _pl(test_store_id) == (1_500, 0)
    with db_session():
        assert db.session.query(StoreBookLine).filter_by(
            store_id=test_store_id, builtin_key=None).count() == 1


def test_one_that_comes_back_may_take_another_tick(client, test_store_id, platform):
    """The form knows it was there: what the person ticks comes along."""
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    r = client.patch(f"{URL}/{key}", headers=platform,
                     json={"hidden": False, "category": "liability"})
    assert r.status_code == 200, r.text
    row = _row(client, platform, key)
    assert (row["hidden"], row["category"]) == (False, "liability")
    assert _pl(test_store_id) == (0, 0)


def test_a_deleted_name_on_the_other_card_is_a_new_field(client, platform):
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    r = client.post(URL, headers=platform, json={
        "name": "Ice bags", "column": "tenders", "category": "expense"})
    assert r.status_code == 200, r.text
    mine = {x["key"]: x for x in r.json()["lines"] if x["custom"]}
    new = next(k for k in mine if k != key)
    assert mine[key]["hidden"] and not mine[new]["hidden"]
    old = _day(client, platform)
    assert key in _shown(old, "sales") and new in _shown(old, "tenders")
    assert old["values"][key] == 1_500 and old["values"][new] == 0
    # The one there has the name now: the deleted one waits for it.
    assert client.post(URL, headers=platform, json=ICE).status_code == 422
    assert _switch(client, platform, key).status_code == 422


def test_a_deleted_name_is_not_given_to_another_field(client, platform):
    """Its old days would show two of one name."""
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    other = _add(client, platform, name="Ice")

    def refused(line, **change):
        r = client.patch(f"{URL}/{line}", headers=platform, json=change)
        return r.status_code == 422 and r.json()["detail"] == (
            "A deleted field is named 'Ice bags'. To have it back, add it "
            "again with Add field.")

    assert refused(other, name="ICE bags")
    # On the other side it is free, but not to come over with.
    out = _add(client, platform, name="Ice bags", column="tenders")
    assert refused(out, column="sales")
    assert _row(client, platform, other)["name"] == "Ice"


def test_a_deleted_ready_made_field_is_offered_again(client, platform):
    from api.Modules.StoreBook.Services.starter_lines import create_starter
    one = {"name": "Bank deposit", "column": "tenders", "category": "asset"}
    with db_session():
        create_starter(db.session, level="basic", note="", **one)
        db.session.commit()
    key = _add(client, platform, **one)
    _type(client, platform, key, 700)

    def offered():
        return [r["name"] for r in client.get(URL, headers=platform).json()["ready"]] == [
            "Bank deposit"]

    assert not offered()
    _delete(client, platform, key)
    assert offered()
    assert _add(client, platform, **one) == key
    assert not offered()


@pytest.mark.parametrize("money", [0, 1_500], ids=["empty", "with money"])
def test_a_deleted_field_is_not_there_to_change(client, platform, money):
    key = _add(client, platform)
    _type(client, platform, key, money)
    _delete(client, platform, key)
    for change in ({"name": "Ice"}, {"category": "liability"}, {"column": "tenders"}):
        r = client.patch(f"{URL}/{key}", headers=platform, json=change)
        assert r.status_code == 404, r.text
    assert client.delete(f"{URL}/{key}", headers=platform).status_code == 404
    row = _row(client, platform, key)
    assert row is None if not money else row["hidden"]


@pytest.mark.parametrize("name,column", [
    ("fuel SALES", "sales"), ("Taxable", "sales"), ("Opening balance", "sales"),
    ("closing CASH", "tenders"), ("Cash purchases", "tenders"), ("Cards", "tenders"),
])
def test_a_built_in_name_is_not_used_twice(client, admin, name, column):
    """Two rows of one name on one side: the same money typed twice."""
    r = client.post(URL, headers=admin, json={"name": name, "column": column})
    assert r.status_code == 422 and "There is already a field" in r.json()["detail"]
    key = _add(client, admin, column=column)
    r = client.patch(f"{URL}/{key}", headers=admin, json={"name": name})
    assert r.status_code == 422


@pytest.mark.parametrize("name,column", [
    # Off in this store, or the other side's: other money.
    ("Safe drop", "tenders"), ("Cards", "sales"), ("Fuel sales", "tenders"),
])
def test_a_name_that_is_not_shown_there_is_free(client, admin, name, column):
    _add(client, admin, name=name, column=column)


def _switch(client, h, key, **change):
    return client.patch(f"{URL}/{key}", headers=h, json=change or {"hidden": False})


def test_two_of_one_name_are_never_on_together(client, platform):
    """The built-in Safe drop starts off, so the store may have a field
    called so. Only one of the two shows, or the same money would be
    typed twice."""
    mine = _add(client, platform, name="safe DROP", column="tenders")
    r = _switch(client, platform, "safe_drop")
    assert r.status_code == 422 and r.json()["detail"] == (
        "Your store has added a field named 'Safe drop'. Delete it first: "
        "Chart of accounts, Custom fields."), r.text
    _type(client, platform, mine, 300)
    _delete(client, platform, mine)
    # Theirs deleted: the built-in one goes on, and theirs stays deleted.
    assert _switch(client, platform, "safe_drop").status_code == 200
    r = _switch(client, platform, mine)
    assert r.status_code == 422 and r.json()["detail"] == (
        "A field named 'Safe drop' is on already. Switch that one off "
        "first: Chart of accounts, Custom fields."), r.text
    r = client.post(URL, headers=platform, json={"name": "Safe drop", "column": "tenders"})
    assert r.status_code == 422
    # What is on already is not asked again, nor is switching off.
    assert _switch(client, platform, "safe_drop").status_code == 200
    # Another name frees it.
    assert _switch(client, platform, mine, hidden=False, name="Vault").status_code == 200
    assert {"safe_drop", mine} <= set(_shown(_day(client, platform), "tenders"))


def test_one_of_that_name_on_the_other_side_is_no_hindrance(client, admin):
    _add(client, admin, name="Safe drop", column="sales")
    assert _switch(client, admin, "safe_drop").status_code == 200


@pytest.mark.parametrize("place,key,name", [
    ("house", "house_account", "House account"),
    ("loyalty", "loyalty_rewards", "Loyalty rewards"),
    ("ebt", "ebt", "EBT"),
])
def test_a_payment_type_does_not_switch_on_a_second_one_of_its_name(
    client, test_store_id, platform, place, key, name,
):
    """The store types its house accounts on a field of its own; then the
    register's number 9 is said to be the house account. The register
    would fill the built-in one, a person types the same money on
    theirs: Out would hold it twice. The day names the money instead,
    until theirs is deleted."""
    sid = test_store_id
    set_store_modules(sid, REGISTER_DAY_FLAG)
    with db_session():
        db.session.query(StorePaymentType).delete()
        db.session.commit()
    # EBT is there while number 8 is: off for this store.
    assert _switch(client, platform, key, hidden=True).status_code == 200
    mine = _add(client, platform, name=name, column="tenders")
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "9", "place": place, "name": "Nine", "add": True}]})
    assert r.status_code == 200, r.text
    out = _shown(_day(client, platform), "tenders")
    assert mine in out and key not in out
    assert _switch(client, platform, key).status_code == 422
    # Theirs deleted, the built-in one is there.
    _delete(client, platform, mine)
    assert _switch(client, platform, key).status_code == 200
    out = _shown(_day(client, platform), "tenders")
    assert key in out and mine not in out
    # With none of theirs in the way a number switches it on, as before.
    assert _switch(client, platform, key, hidden=True).status_code == 200
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "11", "place": place, "name": "Eleven", "add": True}]})
    assert r.status_code == 200, r.text
    assert key in _shown(_day(client, platform), "tenders")


@pytest.mark.parametrize("place,key,name", [
    ("house", "house_account", "House account"),
    ("loyalty", "loyalty_rewards", "Loyalty rewards"),
    ("ebt", "ebt", "EBT"),
    (None, "safe_drop", "Safe drop"),
    (None, "paid_out_purchases", "Cash purchases"),
])
def test_money_typed_on_a_deleted_field_is_not_filled_beside_it(
    client, test_store_id, platform, place, key, name,
):
    """The store typed this money on a field of its own; that one is
    deleted and the built-in one of its name comes on. The day it was
    typed on keeps it there, and its register sends the same money: it
    would be in Out twice."""
    _ready_store(test_store_id)
    # What the register says: number 6 is 5.00, paid out 200.00.
    rung = {"safe_drop": 0, "paid_out_purchases": 20_000}.get(key, 500)
    if key == "paid_out_purchases":
        assert _switch(client, platform, key, hidden=True).status_code == 200
    mine = _add(client, platform, name=name, column="tenders", category="tender")
    _type(client, platform, mine, rung or 700)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    if key == "safe_drop":
        from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
        from api.Modules.StoreBook.Services.register_day import REGISTER_EXTRAS
        from tests.Modules.StoreBook.test_register_day import _header
        code, sub, more = REGISTER_EXTRAS[key]
        with db_session():
            db.session.add(Msm(
                **_header(test_store_id, 99), summary_code=code, summary_sub_code=sub,
                summary_sub_code_modifier=more, summary_amount_cents=700))
            db.session.commit()
    if place:
        r = client.put(f"{BOOK}/accounts", headers=platform, json={
            "payment_types": [{"code": "6", "place": place, "name": "Six", "add": True}]})
        assert r.status_code == 200, r.text

    def take():
        r = client.post(f"{BOOK}/{DAY_ISO}/register", headers=platform)
        assert r.status_code == 200, r.text
        return _day(client, platform)

    before = take()
    assert key not in _shown(before, "tenders")
    _delete(client, platform, mine)
    if not place:
        assert _switch(client, platform, key).status_code == 200
    for sheet in (_day(client, platform), take()):
        assert sheet["totals"] == before["totals"]
        assert sheet["values"][key] == 0
        out, register = _shown(sheet, "tenders"), sheet["register_day"]
        assert mine in out and key not in out
        assert mine in register["lines"] and key not in register["lines"]
        # Nothing is said to be missing: it is on the sheet.
        assert not [x for x in register["unplaced"]
                    if x["code"] == key or (place and x["code"] == "6")]
    # What the register says for the line stands under it.
    assert sheet["originals"][mine] == (rung or 700)
    assert key not in sheet["originals"] and not sheet["register_day"]["pending"]
    # Any other day has the built-in one.
    assert key in _shown(_day(client, platform, OLD_DAY), "tenders")


def _house_account_typed(client, h, sid, cents, *, on=True):
    """5.00 of house account from the register (number 6), and ``cents``
    typed on a field of the store's own of that name, deleted since. The
    day has taken the register's figures. ``on``: the built-in line is."""
    _ready_store(sid)
    set_store_modules(sid, REGISTER_DAY_FLAG)
    mine = _add(client, h, name="House account", column="tenders", category="tender")
    _type(client, h, mine, cents)
    r = client.put(f"{BOOK}/accounts", headers=h, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    if not on:
        assert _switch(client, h, "house_account", hidden=True).status_code == 200
        _add_built_in_row(sid, "house_account", hidden=True)
    _delete(client, h, mine)
    return mine, _take(client, h)


def _add_built_in_row(sid, key, *, hidden):
    """The store's own word on a built-in line, whatever its default."""
    with db_session():
        row = db.session.query(StoreBookLine).filter_by(
            store_id=sid, builtin_key=key).first()
        if row is None:
            row = StoreBookLine(store_id=sid, builtin_key=key)
            db.session.add(row)
        row.hidden = hidden
        db.session.commit()


def _sent_again(sid, cents):
    """The register's row for payment number 6, once more."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    with db_session():
        db.session.query(Msm).filter_by(
            store_id=sid, summary_sub_code="MOP", summary_sub_code_modifier="6",
        ).update({"summary_amount_cents": cents})
        db.session.commit()


def _take(client, h):
    r = client.post(f"{BOOK}/{DAY_ISO}/register", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_another_amount_shows_under_the_deleted_field(client, test_store_id, platform):
    """1.00 typed, 5.00 rung: as under any box, with Use."""
    mine, sheet = _house_account_typed(client, platform, test_store_id, 100)
    assert (sheet["values"][mine], sheet["originals"][mine]) == (100, 500)
    assert mine in sheet["register_day"]["lines"]
    assert not sheet["register_day"]["pending"]
    r = client.post(f"{BOOK}/{DAY_ISO}/restore", headers=platform, json={"field_key": mine})
    assert r.status_code == 200, r.text
    assert (r.json()["values"][mine], r.json()["values"]["house_account"]) == (500, 0)


@pytest.mark.parametrize("said,stays", [(None, 500), (0, 0)], ids=["emptied", "0 typed"])
def test_the_money_taken_off_a_deleted_field_is_the_built_in_ones(
    client, test_store_id, platform, said, stays,
):
    mine, _ = _house_account_typed(client, platform, test_store_id, 700)
    for sheet in (_type(client, platform, mine, said), _take(client, platform)):
        out = _shown(sheet, "tenders")
        assert "house_account" in out and mine not in out
        assert (sheet["values"]["house_account"], sheet["values"][mine]) == (stays, 0)
        assert sheet["originals"]["house_account"] == 500 and mine not in sheet["originals"]
        assert sheet["typed_zeros"] == ([] if said is None else ["house_account"])
        assert not sheet["register_day"]["pending"]


def test_the_registers_0_used_on_a_deleted_field_gives_the_day_back(
    client, test_store_id, platform,
):
    mine, _ = _house_account_typed(client, platform, test_store_id, 700)
    _sent_again(test_store_id, 0)
    assert _take(client, platform)["originals"][mine] == 0
    r = client.post(f"{BOOK}/{DAY_ISO}/restore", headers=platform, json={"field_key": mine})
    assert r.status_code == 200, r.text
    sheet = r.json()
    assert (sheet["values"]["house_account"], sheet["values"][mine]) == (0, 0)
    assert "house_account" in _shown(sheet, "tenders") and sheet["typed_zeros"] == []


@pytest.mark.parametrize("emptied", ["the built-in one", "the deleted one"])
def test_a_day_with_money_on_both_keeps_both_until_one_is_emptied(
    client, test_store_id, platform, emptied,
):
    """The register filled the built-in one; it was switched off, the
    same money typed on a field of the store's own, that one deleted."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    assert _take(client, platform)["values"]["house_account"] == 500
    assert _switch(client, platform, "house_account", hidden=True).status_code == 200
    mine = _add(client, platform, name="House account", column="tenders", category="tender")
    _type(client, platform, mine, 500)
    before = _day(client, platform)["totals"]
    _delete(client, platform, mine)
    assert _switch(client, platform, "house_account").status_code == 200
    for sheet in (_day(client, platform), _take(client, platform)):
        assert (sheet["values"]["house_account"], sheet["values"][mine]) == (500, 500)
        assert sheet["totals"] == before
    # A 0 typed on the built-in one is a person's word: it stays there.
    _sent_again(test_store_id, 600)
    for sheet in (_type(client, platform, "house_account", 0), _take(client, platform)):
        assert (sheet["values"]["house_account"], sheet["values"][mine]) == (0, 500)
        assert "house_account" in _shown(sheet, "tenders")
        assert sheet["typed_zeros"] == ["house_account"]
    _sent_again(test_store_id, 500)
    _take(client, platform)
    if emptied == "the deleted one":
        _type(client, platform, "house_account", 500)
    gone, stays = "house_account", mine
    if emptied == "the deleted one":
        gone, stays = stays, gone
    for sheet in (_type(client, platform, gone, None), _take(client, platform)):
        assert (sheet["values"][gone], sheet["values"][stays]) == (0, 500)
        out = _shown(sheet, "tenders")
        assert stays in out and gone not in out and sheet["typed_zeros"] == []
        assert sheet["originals"][stays] == 500 and gone not in sheet["originals"]


def test_a_deleted_field_stands_in_for_a_line_that_is_off_too(
    client, test_store_id, platform,
):
    mine, sheet = _house_account_typed(client, platform, test_store_id, 700, on=False)
    named = [x["code"] for x in sheet["register_day"]["unplaced"]]
    assert "house_account" not in named and sheet["originals"][mine] == 500
    # Emptied: the line is off, so the money is on none, and the day says so.
    for sheet in (_type(client, platform, mine, None), _take(client, platform)):
        assert "house_account" in [x["code"] for x in sheet["register_day"]["unplaced"]]
        assert (sheet["values"]["house_account"], sheet["values"][mine]) == (0, 0)
        assert not {"house_account", mine} & {*_shown(sheet, "tenders"), *sheet["originals"]}


def _number_on(sid, code, line):
    """A payment type number on a line of the store's own."""
    with db_session():
        db.session.add(StorePaymentType(
            store_id=sid, code=code, place="own", name=f"Number {code}", line=line))
        db.session.commit()


def _still_filled(client, h, sid):
    """Payment number 6 (5.00) fills the store's own House account, which
    was switched off before 2026-12-30; the built-in one is on."""
    _ready_store(sid)
    set_store_modules(sid, REGISTER_DAY_FLAG)
    mine = _add(client, h, name="House account", column="tenders", category="tender")
    _number_on(sid, "6", mine)
    assert _take(client, h)["values"][mine] == 500
    _hide(mine)
    _add_built_in_row(sid, "house_account", hidden=False)
    return mine


def test_one_the_register_still_fills_is_a_line_of_its_own(client, test_store_id, platform):
    """Number 6 on the store's own and number 55 (4.00) on the built-in
    House account: two lines, each with its own figure of the register,
    whatever is typed on either."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    mine = _still_filled(client, platform, test_store_id)
    with db_session():
        db.session.add(Msm(
            **_header(test_store_id, 444, day=DAY), summary_code="sales",
            summary_sub_code="MOP", summary_sub_code_modifier="55",
            summary_amount_cents=400))
        db.session.commit()
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "55", "place": "house", "name": "Fleet"}]})
    assert r.status_code == 200, r.text
    _take(client, platform)
    for key, cents, built_in, own in (
        (mine, 700, 400, 700), ("house_account", None, 400, 700),
        ("house_account", 900, 900, 700), (mine, None, 900, 500),
        (mine, 0, 900, 0), ("house_account", None, 400, 0),
    ):
        for sheet in (_type(client, platform, key, cents), _take(client, platform)):
            assert (sheet["values"]["house_account"], sheet["values"][mine]) == (built_in, own)
            assert {mine, "house_account"} <= {*_shown(sheet, "tenders")}
            assert (sheet["originals"]["house_account"], sheet["originals"][mine]) == (400, 500)
            assert not sheet["register_day"]["pending"]


def _dropped(sid, cents):
    """The register's safe drops of the day."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    with db_session():
        db.session.add(Msm(
            **_header(sid, 333, day=DAY), summary_code="safeDrop",
            summary_sub_code="total", summary_sub_code_modifier=None,
            summary_amount_cents=cents))
        db.session.commit()


def test_a_deleted_field_stands_in_with_the_feed_off_and_on(
    client, test_store_id, platform,
):
    """Safe drops (3.00) typed on the store's own field, deleted while the
    register did not fill the book. The register's day arrives, nobody
    opens it: the 3.00 is there once."""
    from api.Modules.StoreBook.Services.register_day import take_register_days
    _ready_store(test_store_id)
    _dropped(test_store_id, 300)
    mine = _add(client, platform, name="Safe drop", column="tenders", category="tender")
    _type(client, platform, mine, 300)
    _delete(client, platform, mine)
    assert _switch(client, platform, "safe_drop").status_code == 200
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    with db_session():
        assert take_register_days(db.session, test_store_id, [DAY]) == [DAY]
        db.session.commit()
    sheet = _day(client, platform)
    assert (sheet["values"]["safe_drop"], sheet["values"][mine]) == (0, 300)
    assert "safe_drop" not in _shown(sheet, "tenders")
    assert sheet["originals"][mine] == 300
    assert not sheet["register_day"]["pending"]


def test_a_locked_day_with_a_deleted_field_has_nothing_to_take(
    client, test_store_id, platform,
):
    """The register had filled the built-in one; emptied, the money typed
    on the store's own instead, that one deleted, the day locked."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    assert _take(client, platform)["values"]["house_account"] == 500
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    assert _switch(client, platform, "house_account", hidden=True).status_code == 200
    mine = _add(client, platform, name="House account", column="tenders", category="tender")
    _type(client, platform, mine, 700)
    _type(client, platform, "house_account", None)
    _delete(client, platform, mine)
    assert _switch(client, platform, "house_account").status_code == 200
    r = client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": True})
    assert r.status_code == 200, r.text
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    sheet = _day(client, platform)
    assert not sheet["register_day"]["pending"]
    assert (sheet["values"][mine], sheet["originals"][mine]) == (700, 500)


def test_a_deleted_field_that_is_only_shown_holds_other_money(
    client, test_store_id, platform,
):
    """Not in the total of Out: nothing there counts it, so the built-in
    line has to."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    mine = _add(client, platform, name="House account", column="tenders",
                category="tender", in_total=False)
    _type(client, platform, mine, 500)
    _delete(client, platform, mine)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    sheet = _take(client, platform)
    assert (sheet["values"]["house_account"], sheet["values"][mine]) == (500, 500)


def test_a_deleted_field_of_the_other_side_holds_other_money(client, test_store_id, platform):
    """House account in In is not the built-in one in Out."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    mine = _add(client, platform, name="House account", column="sales")
    _type(client, platform, mine, 700)
    _delete(client, platform, mine)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    sheet = client.post(f"{BOOK}/{DAY_ISO}/register", headers=platform).json()
    assert (sheet["values"]["house_account"], sheet["values"][mine]) == (500, 700)


def test_the_registers_own_figure_on_a_deleted_field_hides_nothing(
    client, test_store_id, platform,
):
    """The register filled the store's field, not a person: its money
    leaves with the next take and goes on the built-in one at once."""
    _ready_store(test_store_id)
    mine = _add(client, platform, name="House account", column="tenders", category="tender")
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    with db_session():
        db.session.add(StorePaymentType(
            store_id=test_store_id, code="6", place="own", name="Six", line=mine))
        db.session.commit()
    url = f"{BOOK}/{DAY_ISO}/register"
    assert client.post(url, headers=platform).json()["values"][mine] == 500
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "cash", "name": "Six"}]})
    assert r.status_code == 200, r.text
    # As a page left open would have it: still on the day.
    with db_session():
        line_id = int(mine.partition(":")[2])
        entry = db.session.query(StoreDailyEntry).filter_by(
            store_id=test_store_id, entry_date=DAY).one()
        apply_import(db.session, entry, {mine: 500}, source=IMPORT_SOURCE)
        assert db.session.get(StoreBookLine, line_id) is not None
        db.session.commit()
    _delete(client, platform, mine)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "6", "place": "house", "name": "Six"}]})
    assert r.status_code == 200, r.text
    sheet = client.post(url, headers=platform).json()
    assert (sheet["values"]["house_account"], sheet["values"][mine]) == (500, 0)


def test_a_line_the_register_makes_takes_another_name(client, test_store_id, admin):
    """A payment type of its own kind and a department put on Out get a
    line of their name. Beside a built-in line of that name it would be
    two rows nobody can tell apart."""
    sid = test_store_id
    set_store_modules(sid, REGISTER_DAY_FLAG)
    assert "paid_out_purchases" in _shown(_day(client, admin), "tenders")
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "payment_types": [{"code": "9", "place": "own", "name": "Cash purchases", "add": True}]})
    assert r.status_code == 200, r.text
    with db_session():
        db.session.query(Department).filter_by(store_id=sid).delete()
        dept = Department(
            store_id=sid, name="Closing cash", department_type="other")
        db.session.add(dept)
        db.session.commit()
        dept_id = int(dept.id)
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "departments": [{"department_id": dept_id, "line": "out"}]})
    assert r.status_code == 200, r.text
    names = [x["name"] for x in client.get(URL, headers=admin).json()["lines"] if x["custom"]]
    assert sorted(names) == ["Cash purchases payments", "Closing cash 2"]
    # Saved again, a second number of that name: the same line.
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "payment_types": [{"code": "10", "place": "own", "name": "Cash purchases", "add": True}]})
    assert r.status_code == 200, r.text
    assert len([x for x in client.get(URL, headers=admin).json()["lines"] if x["custom"]]) == 2


def test_a_deleted_one_does_not_come_back_beside_a_built_in_one(
    client, test_store_id, platform,
):
    """Theirs is deleted and the built-in one on; a payment type of its
    own kind takes that name."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    mine = _add(client, platform, name="Safe drop", column="tenders")
    _type(client, platform, mine, 300)
    _delete(client, platform, mine)
    assert _switch(client, platform, "safe_drop").status_code == 200
    r = client.put(f"{BOOK}/accounts", headers=platform, json={
        "payment_types": [{"code": "9", "place": "own", "name": "Safe drop", "add": True}]})
    assert r.status_code == 200, r.text
    on = {x["name"] for x in client.get(URL, headers=platform).json()["lines"]
          if x["custom"] and not x["hidden"]}
    assert on == {"Safe drop payments"}


def test_a_payment_type_brings_its_deleted_line_back(client, test_store_id, platform):
    """Its line was deleted once the number went elsewhere; the number is
    said to be a line of its own again: the same line, with its days."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)

    def put(place, **over):
        r = client.put(f"{BOOK}/accounts", headers=platform, json={"payment_types": [
            {"code": "9", "place": place, "name": "Gift cards", **over}]})
        assert r.status_code == 200, r.text
        return next(p["line"] for p in r.json()["payment_types"] if p["code"] == "9")

    key = put("own", add=True)
    _type(client, platform, key, 900)
    # While the number is on it, it is not deleted.
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409 and r.json()["detail"] == (
        "Payment types on 'Gift cards': Gift cards. Put them somewhere else "
        "first: Chart of accounts, Payment types."), r.text
    assert _row(client, platform, key)["payment_types"] == ["Gift cards"]
    put("cash")
    _delete(client, platform, key)
    assert _row(client, platform, key)["hidden"]
    assert put("own") == key
    row = _row(client, platform, key)
    assert (row["hidden"], row["payment_types"]) == (False, ["Gift cards"])
    assert _day(client, platform)["values"][key] == 900


def test_a_field_does_not_move_beside_a_built_in_one_of_its_name(client, admin):
    key = _add(client, admin, name="Cards", column="sales")
    assert _switch(client, admin, key, column="tenders").status_code == 422
    assert _switch(client, admin, key, column="tenders", name="Card slips").status_code == 200


def test_two_of_one_name_from_before_still_take_another_tick(client, test_store_id, platform):
    """A store that had both before the rule: its other changes are not
    refused for the name."""
    with db_session():
        line = StoreBookLine(
            store_id=test_store_id, name="Cards", column="tenders",
            category="tender", code="CARDS_OLD", source="entry", in_total=True,
        )
        db.session.add(line)
        db.session.commit()
        key = f"line:{line.id}"
    _type(client, platform, key, 300)
    assert _switch(client, platform, key, name="Cards", category="expense").status_code == 200
    assert _switch(client, platform, "cards").status_code == 200
    # Both are the store's own doing: a day shows them as before.
    assert {"cards", key} <= set(_shown(_day(client, platform), "tenders"))
    _delete(client, platform, key)
    assert _switch(client, platform, key).status_code == 422


def test_a_field_of_the_stores_own_has_no_switch(client, admin):
    """What a page open since before sends; the Delete box is not gone
    round with it either."""
    key = _add(client, admin)
    r = client.patch(f"{URL}/{key}", headers=admin, json={"hidden": True, "name": "Ice"})
    assert r.status_code == 422
    assert r.json()["detail"] == "A field your store added has no switch. Delete it instead."
    row = _row(client, admin, key)
    assert (row["hidden"], row["name"]) == (False, "Ice bags")


@pytest.mark.parametrize("days", [
    {DAY_ISO: 1_500}, {DAY_ISO: -1_500}, {DAY_ISO: -2_500, OLD_DAY: 2_500},
], ids=["money", "minus", "adds up to nothing"])
def test_a_deleted_field_keeps_the_days_that_have_money(client, platform, days):
    key = _add(client, platform)
    for day, cents in days.items():
        _type(client, platform, key, cents, day)
    _delete(client, platform, key)
    for day, cents in days.items():
        # Another box typed on that day leaves its money alone.
        sheet = _type(client, platform, "taxable_sales", 500, day)
        assert key in _shown(sheet, "sales")
        assert sheet["values"][key] == cents
        assert sheet["totals"]["sales_cents"] == 500 + cents
    assert key not in _shown(_day(client, platform, "2020-02-02"), "sales")


@pytest.mark.parametrize("column,category", [
    ("sales", "revenue"), ("sales", "liability"), ("tenders", "expense"),
])
def test_deleting_a_field_moves_no_figure(client, test_store_id, platform, column, category):
    """The day, the month and the Retail P&L, name and amount."""
    key = _add(client, platform, column=column, category=category)
    _add(client, platform, name="Propane")
    _type(client, platform, key, 5_000)

    def figures():
        with db_session():
            pl = retail_pl(db.session, test_store_id, DAY.replace(day=1), DAY)
            named = [(x.name, x.amount_cents) for x in (*pl.sales, *pl.expenses)
                     if x.key == key]
        month = client.get(f"{BOOK}/month", headers=platform, params={
            "year": DAY.year, "month": DAY.month}).json()
        return _day(client, platform)["totals"], named, _pl(test_store_id), month

    before = figures()
    _delete(client, platform, key)
    assert figures() == before


def test_a_deleted_field_is_offered_nowhere(client, test_store_id, platform):
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    chart = client.get(f"{BOOK}/accounts", headers=platform).json()
    assert key in chart["targets"]
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    chart = client.get(f"{BOOK}/accounts", headers=platform).json()
    assert key not in chart["targets"]
    assert next(x for x in chart["lines"] if x["key"] == key)["hidden"]
    assert _row(client, platform, key)["hidden"]


def test_a_deleted_field_leaves_a_day_with_its_money(client, platform):
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _type(client, platform, key, 700, OLD_DAY)
    _delete(client, platform, key)
    assert key not in _shown(_type(client, platform, key, 0), "sales")
    assert key in _shown(_day(client, platform, OLD_DAY), "sales")


def test_a_locked_day_keeps_a_deleted_field(client, platform):
    key = _add(client, platform)
    _type(client, platform, key, 1_500)

    def lock(on):
        r = client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": on})
        assert r.status_code == 200, r.text

    lock(True)
    before = _day(client, platform)
    _delete(client, platform, key)
    after = _day(client, platform)
    assert (after["values"], after["totals"]) == (before["values"], before["totals"])
    assert key in _shown(after, "sales")
    lock(False)
    assert _day(client, platform)["totals"] == before["totals"]


def _departments(sid, *names, line=None):
    """Service departments of the store, on ``line`` when one is said."""
    with db_session():
        out = []
        for name in names:
            dept = Department(
                store_id=sid, name=name, department_type="service", is_active=True)
            db.session.add(dept)
            db.session.flush()
            if line:
                db.session.add(StoreBookAccount(
                    store_id=sid, department_id=dept.id, line=line, effect=1))
            out.append(int(dept.id))
        db.session.commit()
        return out


def _place(client, h, dept_id, line, **over):
    r = client.put(f"{BOOK}/accounts", headers=h, json={
        "departments": [{"department_id": dept_id, "line": line, **over}]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("where", ["line", "discount_line", "refund_line"])
def test_a_field_the_register_fills_is_not_deleted(client, test_store_id, platform, where):
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    one, two = _departments(test_store_id, "Bait", "Air pump")
    for dept in (one, two):
        _place(client, platform, dept, key if where == "line" else "none",
               **({where: key} if where != "line" else {}))
    assert _row(client, platform, key)["departments"] == ["Air pump", "Bait"]
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409 and r.json()["detail"] == (
        "Departments on 'Ice bags': Air pump, Bait. Put them somewhere else "
        "first: Chart of accounts, Departments."), r.text
    assert not _row(client, platform, key)["hidden"]
    for dept in (one, two):
        _place(client, platform, dept, "none",
               **({where: None} if where != "line" else {}))
    _delete(client, platform, key)
    assert _row(client, platform, key) is None


def test_a_department_put_on_a_field_while_its_delete_waits(
    client, test_store_id, platform, monkeypatch,
):
    """The other person's save lands first: the delete looks after that."""
    from api.Modules.StoreBook import Controllers
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    dept, = _departments(test_store_id, "Bait")
    real = Controllers.lock_store

    def other_first(session, store_id):
        real(session, store_id)
        session.add(StoreBookAccount(
            store_id=store_id, department_id=dept, line=key, effect=1))
        session.flush()

    monkeypatch.setattr(Controllers, "lock_store", other_first)
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409 and "Bait" in r.json()["detail"], r.text


@pytest.mark.parametrize("money", [0, 900], ids=["empty", "with money"])
@pytest.mark.parametrize("on_it", [
    "line", "discount_line", "refund_line", "payment type", "old department"])
def test_with_the_register_switched_off_a_filled_field_is_not_deleted(
    client, test_store_id, platform, on_it, money,
):
    """The tabs that would free it are not there, so it says who switches
    the register on. Nothing moved. On again, it is freed and goes."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    dept, = _departments(test_store_id, "Bait")
    if on_it == "payment type":
        _number_on(test_store_id, "9", key)
    else:
        _place(client, platform, dept, *(
            [key] if on_it in ("line", "old department") else ["none"]),
            **({on_it: key} if on_it.endswith("_line") else {}))
    if on_it == "old department":
        with db_session():
            db.session.get(Department, dept).is_active = False
            db.session.add(PosMerchandiseMap(
                store_id=test_store_id, merchandise_code="77", department_id=dept))
            db.session.commit()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    if money:
        _type(client, platform, key, money)
    was = _day(client, platform)
    assert _row(client, platform, key)["in_use"] == bool(money)
    r = client.delete(f"{URL}/{key}", headers=platform)
    name = "Number 9" if on_it == "payment type" else "Bait"
    assert r.status_code == 409 and r.json()["detail"] == (
        f"The register fills 'Ice bags' from: {name}. Its day close is not on "
        "for this store's Daily book, so they cannot be moved. Ask DineroBook "
        "support to switch it on first."), r.text
    assert _day(client, platform) == was and not _row(client, platform, key)["hidden"]

    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    assert client.delete(f"{URL}/{key}", headers=platform).status_code == 409
    if on_it == "payment type":
        r = client.put(f"{BOOK}/accounts", headers=platform, json={
            "payment_types": [{"code": "9", "place": "card", "name": "Nine"}]})
        assert r.status_code == 200, r.text
    elif on_it == "old department":
        r = client.post("/api/v2/dayclose/departments", headers=platform, json={
            "name": "Worms", "department_type": "service", "pos_codes": ["77"]})
        assert r.status_code in (200, 201), r.text
    else:
        _place(client, platform, dept, "none", **({} if on_it == "line" else {on_it: None}))
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    _delete(client, platform, key)
    # With no figure on any day it is gone whole.
    assert (_row(client, platform, key) or {}).get("hidden") == (True if money else None)


def test_all_that_is_on_a_field_is_named_with_the_register_off(
    client, test_store_id, platform,
):
    """A department, one deleted long ago and a payment type at once."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    _departments(test_store_id, "Bait", line=key)
    old, = _departments(test_store_id, "Worms", line=key)
    _number_on(test_store_id, "9", key)
    with db_session():
        db.session.get(Department, old).is_active = False
        db.session.add(PosMerchandiseMap(
            store_id=test_store_id, merchandise_code="77", department_id=old))
        db.session.commit()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409 and r.json()["detail"].startswith(
        "The register fills 'Ice bags' from: Bait, Worms, Number 9. "), r.text


@pytest.mark.parametrize("on_it", ["line", "discount_line", "refund_line"])
def test_an_old_department_added_again_does_not_bring_a_deleted_field_back(
    client, test_store_id, platform, on_it,
):
    """Safe drops (3.00) typed on the store's own field. A department
    deleted before 2026-12-10 kept its place there; its number belongs to
    another one now, so the field was deleted. Added again, the department
    waits for In or Out, and the 3.00 is on the day once."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    _dropped(test_store_id, 300)
    mine = _add(client, platform, name="Safe drop", column="tenders", category="tender")
    with db_session():
        fee = int(db.session.query(Department).filter_by(
            store_id=test_store_id, name="Money Trans Fee").one().id)
        number = db.session.query(PosMerchandiseMap).filter_by(
            department_id=fee).one().merchandise_code
    other = _add(client, platform, name="Fees")
    if on_it == "line":
        _place(client, platform, fee, mine, effect=-1)
    else:
        _place(client, platform, fee, other, **{on_it: mine})
    with db_session():
        db.session.get(Department, fee).is_active = False
        db.session.commit()
    r = client.post("/api/v2/dayclose/departments", headers=platform, json={
        "name": "Wires", "department_type": "service", "pos_codes": [number]})
    assert r.status_code in (200, 201), r.text
    _take(client, platform)
    _type(client, platform, mine, 300)
    _delete(client, platform, mine)
    assert _switch(client, platform, "safe_drop").status_code == 200
    r = client.post("/api/v2/dayclose/departments", headers=platform, json={
        "name": "Money Trans Fee", "department_type": "service", "pos_codes": []})
    assert r.status_code in (200, 201), r.text
    assert _row(client, platform, mine)["hidden"]
    row = next(x for x in client.get(f"{BOOK}/accounts", headers=platform).json()["departments"]
               if x["name"] == "Money Trans Fee")
    assert (row["line"], row["discount_line"], row["refund_line"], row["waiting"]) == (
        ("none", None, None, True) if on_it == "line" else (other, None, None, False))
    for sheet in (_day(client, platform), _take(client, platform)):
        assert (sheet["values"]["safe_drop"], sheet["values"][mine]) == (0, 300)
        assert "safe_drop" not in _shown(sheet, "tenders")


@pytest.mark.parametrize("deleted", [True, False], ids=["deleted", "still there"])
def test_a_renamed_department_does_not_rename_a_deleted_field(
    client, test_store_id, platform, deleted,
):
    """Called Safe drop like the field it was on. It left the field, which
    was deleted: that one is the built-in line of its name, so the name
    stays with it and the 3.00 is on the day once."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    _dropped(test_store_id, 300)
    mine = _add(client, platform, name="Safe drop", column="tenders", category="tender")
    dept, = _departments(test_store_id, "Safe drop", line=mine)
    with db_session():
        db.session.get(Department, dept).created_at -= timedelta(days=60)
        db.session.commit()
    _type(client, platform, mine, 300)
    _place(client, platform, dept, "none")
    if deleted:
        _delete(client, platform, mine)
        assert _switch(client, platform, "safe_drop").status_code == 200
    r = client.put(f"/api/v2/dayclose/departments/{dept}", headers=platform,
                   json={"name": "Drops"})
    assert r.status_code == 200, r.text
    assert _row(client, platform, mine)["name"] == ("Safe drop" if deleted else "Drops")
    sheet = _take(client, platform)
    assert (sheet["values"]["safe_drop"], sheet["values"][mine]) == (0, 300)


def test_a_field_an_old_department_still_fills_is_not_deleted(
    client, test_store_id, platform,
):
    """A department deleted before 2026-12-10 kept its register number, so
    the register goes on filling its field. It is on no list: the sentence
    says what frees the field, and that does."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform, category="liability")
    with db_session():
        fee = db.session.query(Department).filter_by(
            store_id=test_store_id, name="Money Trans Fee").one()
        fee_id = int(fee.id)
        number = db.session.query(PosMerchandiseMap).filter_by(
            department_id=fee_id).one().merchandise_code
    _place(client, platform, fee_id, key)
    with db_session():
        db.session.get(Department, fee_id).is_active = False
        db.session.commit()
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409 and r.json()["detail"] == (
        "The register still fills 'Ice bags' from a department deleted long "
        "ago: Money Trans Fee. Set up its number first: Departments."), r.text
    r = client.post("/api/v2/dayclose/departments", headers=platform, json={
        "name": "Fees", "department_type": "service", "pos_codes": [number]})
    assert r.status_code in (200, 201), r.text
    _delete(client, platform, key)


def _hide(key):
    """As the switch left it before 2026-12-30."""
    with db_session():
        db.session.get(StoreBookLine, int(key.partition(":")[2])).hidden = True
        db.session.commit()


def test_one_switched_off_before_reads_as_deleted(client, platform):
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _hide(key)
    assert _row(client, platform, key)["hidden"]
    assert client.delete(f"{URL}/{key}", headers=platform).status_code == 404
    assert client.post(URL, headers=platform, json=ICE).status_code == 200
    assert not _row(client, platform, key)["hidden"]


@pytest.mark.parametrize("on_it", ["department", "payment type"])
def test_one_switched_off_before_that_is_still_filled_is_listed(
    client, test_store_id, platform, on_it,
):
    """Or nobody could change what the register goes on filling. It is a
    field, not a deleted one, with the feed off as well."""
    key = _add(client, platform, column="tenders", category="tender")
    if on_it == "department":
        _departments(test_store_id, "Bait", line=key)
    else:
        _number_on(test_store_id, "9", key)
    _hide(key)
    assert not _row(client, platform, key)["hidden"]
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    row = _row(client, platform, key)
    assert not row["hidden"] and row["departments"] + row["payment_types"]
    assert key in client.get(f"{BOOK}/accounts", headers=platform).json()["targets"]
    assert client.delete(f"{URL}/{key}", headers=platform).status_code == 409
    assert key not in _shown(_day(client, platform), "tenders")
    r = client.patch(f"{URL}/{key}", headers=platform, json={"name": "Ice"})
    assert r.status_code == 200, r.text
    assert key in _shown(_day(client, platform), "tenders")


@pytest.mark.parametrize("where", ["line", "discount_line"])
def test_a_department_put_on_a_deleted_field_brings_it_back(
    client, test_store_id, platform, where,
):
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform)
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    dept, = _departments(test_store_id, "Bait")
    _place(client, platform, dept, **(
        {"line": key} if where == "line" else {"line": "in", where: key}))
    assert not _row(client, platform, key)["hidden"]
    assert key in _shown(_day(client, platform, OLD_DAY), "sales")
    with db_session():
        assert not db.session.get(StoreBookLine, int(key.partition(":")[2])).hidden


@pytest.mark.parametrize("where", ["line", "discount_line", "refund_line"])
@pytest.mark.parametrize("built_in", [True, False], ids=["its name is taken", "free"])
def test_an_old_page_does_not_bring_a_field_back_beside_the_built_in_one(
    client, test_store_id, platform, where, built_in,
):
    """Safe drops (3.00) typed on the store's own field; it was deleted and
    the built-in Safe drop switched on. A page open since before still has
    the department there and saves: refused, and the 3.00 is on the day
    once. With the name free it is a field in use again."""
    _ready_store(test_store_id)
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    _dropped(test_store_id, 300)
    mine = _add(client, platform, name="Safe drop", column="tenders", category="tender")
    dept, = _departments(test_store_id, "Bait")
    _type(client, platform, mine, 300)
    _delete(client, platform, mine)
    if built_in:
        assert _switch(client, platform, "safe_drop").status_code == 200
    was = _take(client, platform)
    r = client.put(f"{BOOK}/accounts", headers=platform, json={"departments": [
        {"department_id": dept, "line": "in", where: mine}]})
    if built_in:
        assert r.status_code == 422 and r.json()["detail"] == (
            "That field was not found. Refresh the page."), r.text
        assert "Bait" not in _shown_names(client, platform)
    else:
        assert r.status_code == 200, r.text
    assert _row(client, platform, mine)["hidden"] == built_in
    for sheet in (_day(client, platform), _take(client, platform)):
        assert sheet["totals"] == was["totals"]
        assert (sheet["values"]["safe_drop"], sheet["values"][mine]) == (0, 300)


def _shown_names(client, h):
    """The store's own fields, by name."""
    return [x["name"] for x in client.get(URL, headers=h).json()["lines"] if x["custom"]]


@pytest.mark.parametrize("step", ["saved again", "another name", "added again"])
def test_one_switched_off_before_with_something_on_it_goes_on_as_it_was(
    client, test_store_id, platform, step,
):
    """Switched off before 2026-12-30 with a department on it: no deleted
    field, though the built-in one of its name is on. Its department is
    saved again, or gets another name, which the field takes; or an old
    department that is on it too is added again: it keeps its place."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform, name="Safe drop", column="tenders", category="tender")
    dept, = _departments(test_store_id, "Safe drop", line=key)
    old, = _departments(test_store_id, "Worms", line=key)
    with db_session():
        db.session.get(Department, old).is_active = False
        db.session.commit()
    _hide(key)
    _add_built_in_row(test_store_id, "safe_drop", hidden=False)
    if step == "saved again":
        _place(client, platform, dept, key)
        assert not _row(client, platform, key)["hidden"]
        return
    if step == "another name":
        with db_session():
            # Alone on it: a field two are on keeps its name.
            db.session.query(StoreBookAccount).filter_by(department_id=old).delete()
            db.session.commit()
        r = client.put(f"/api/v2/dayclose/departments/{dept}", headers=platform,
                       json={"name": "Drops"})
        assert r.status_code == 200, r.text
        assert _row(client, platform, key)["name"] == "Drops"
        return
    r = client.post("/api/v2/dayclose/departments", headers=platform, json={
        "name": "Worms", "department_type": "service", "pos_codes": []})
    assert r.status_code in (200, 201), r.text
    row = next(x for x in client.get(f"{BOOK}/accounts", headers=platform).json()["departments"]
               if x["name"] == "Worms")
    assert (row["line"], row["waiting"]) == (key, False)


def test_in_brings_a_departments_own_field_back_and_logs_it(client, test_store_id, platform):
    """Its field was deleted; In is pressed for it again."""
    from api.Modules.StoreBook.Services.department_line import place_departments
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    dept, = _departments(test_store_id, "Bait")
    _place(client, platform, dept, "in")
    key = next(d["line"] for d in client.get(
        f"{BOOK}/accounts", headers=platform).json()["departments"]
        if d["department_id"] == dept)
    _type(client, platform, key, 1_500)
    _place(client, platform, dept, "none")
    _delete(client, platform, key)
    with db_session():
        said = place_departments(db.session, test_store_id, [
            {"department_id": dept, "line": "in"}], user_id=None)
        db.session.commit()
    assert said.count("daily book line 'Bait': brought back") == 1
    assert not _row(client, platform, key)["hidden"]


def test_a_new_department_does_not_land_on_a_deleted_field(client, test_store_id, platform):
    """A field made for a department type is deleted with money on its old
    days; a department of that type comes later: it waits to be asked."""
    from api.Modules.StoreBook.Services.accounts import wait_for_person
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform, name="Lotto Sales", category="liability")
    with db_session():
        db.session.get(StoreBookLine, int(key.partition(":")[2])).type_key = "lotto_sell"
        db.session.commit()
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    with db_session():
        dept = Department(store_id=test_store_id, name="Lotto", department_type="lotto_sell")
        db.session.add(dept)
        db.session.flush()
        wait_for_person(db.session, dept)
        db.session.commit()
        dept_id = int(dept.id)
    rows = client.get(f"{BOOK}/accounts", headers=platform).json()["departments"]
    mine = next(d for d in rows if d["department_id"] == dept_id)
    assert (mine["line"], mine["waiting"]) == ("none", True)
    assert _row(client, platform, key)["hidden"]


def test_a_department_back_on_its_types_deleted_line_brings_it_back(
    client, test_store_id, platform,
):
    """Only the API can say it (``line`` null): the page has In, Out and
    Don't show. The line is in use again, on its card, and the log says so."""
    from api.Modules.Audit.Models import OperatorAuditLog
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    key = _add(client, platform, name="Services", category="liability")
    with db_session():
        db.session.get(StoreBookLine, int(key.partition(":")[2])).type_key = "service"
        db.session.commit()
    dept, = _departments(test_store_id, "Bait")
    _place(client, platform, dept, "none")
    _type(client, platform, key, 1_500)
    _delete(client, platform, key)
    row, = _place(client, platform, dept, None)["departments"]
    assert row["line"] == key and not _row(client, platform, key)["hidden"]
    with db_session():
        assert not db.session.get(StoreBookLine, int(key.partition(":")[2])).hidden
        said = db.session.query(OperatorAuditLog.summary).order_by(
            OperatorAuditLog.id.desc()).first()[0]
    assert "daily book line 'Services': brought back" in said


def test_a_field_in_a_formula_is_not_deleted(client, test_store_id, platform):
    key = _add(client, platform)
    code = _row(client, platform, key)["code"]
    half = _add(client, platform, name="Half", source="formula", formula=f"{code} / 2")
    r = client.delete(f"{URL}/{key}", headers=platform)
    assert r.status_code == 409
    assert r.json()["detail"] == "'Half' uses 'Ice bags' in its formula; change that first."
    assert _row(client, platform, key)["used_by"] == "Half"
    # Kept by a locked day, the formula is deleted and stays behind: the
    # field it names goes too, and stays behind with it.
    _type(client, platform, key, 1_000)
    client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": True})
    before = _day(client, platform)
    _delete(client, platform, half)
    client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": False})
    _type(client, platform, key, 0)
    client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": True})
    _delete(client, platform, key)
    assert before["values"][half] == 500
    assert _row(client, platform, key)["hidden"] and _row(client, platform, half)["hidden"]


def test_a_carried_field_does_not_come_back_to_one_that_is_worked_out(client, platform):
    """What it carried is a formula since: only a typed figure is carried
    (no page makes either any more)."""
    key = _add(client, platform)
    code = _row(client, platform, key)["code"]
    opening = {"name": "Opening check", "column": "sales", "category": "revenue",
               "source": "carry", "carry_from": code}
    carried = _add(client, platform, **opening)
    day_before = (DAY - timedelta(days=1)).isoformat()
    _type(client, platform, key, 900, day_before)
    client.post(f"{BOOK}/{DAY_ISO}/lock", headers=platform, json={"locked": True})
    _delete(client, platform, carried)
    assert _row(client, platform, carried)["hidden"]
    _type(client, platform, key, 0, day_before)
    r = _switch(client, platform, key, source="formula", formula="5 * 100")
    assert r.status_code == 200, r.text
    assert client.post(URL, headers=platform, json=opening).status_code == 422
    assert _row(client, platform, carried)["hidden"]


def test_an_empty_field_leaves_nothing_behind(client, test_store_id, platform):
    """Never typed, and with only 0.00 on its days."""
    for typed in (False, True):
        key = _add(client, platform)
        if typed:
            _type(client, platform, key, 900)
            _type(client, platform, key, 0)
        _delete(client, platform, key)
        with db_session():
            assert db.session.query(StoreDailyLineValue).count() == 0
            assert db.session.query(StoreBookLine).filter_by(
                store_id=test_store_id).count() == 0


def test_money_typed_at_the_moment_of_the_delete_is_kept(client, platform, monkeypatch):
    """Typed after the program looked for figures: the database refuses to
    take a field from under one, so it is deleted all the same and the row
    stays for the day that has it."""
    from sqlalchemy import event, func, select
    from sqlalchemy.exc import IntegrityError

    from api.Modules.StoreBook.Services import lines

    def as_the_database(_mapper, connection, line):
        if connection.scalar(select(func.count()).where(
            StoreDailyLineValue.line_id == line.id,
        )):
            raise IntegrityError("DELETE", {}, Exception("a figure is on it"))

    key = _add(client, platform)
    _type(client, platform, key, 400)
    _type(client, platform, key, 0, OLD_DAY)
    monkeypatch.setattr(lines, "_has_figures", lambda *_: False)
    event.listen(StoreBookLine, "before_delete", as_the_database)
    try:
        _delete(client, platform, key)
    finally:
        event.remove(StoreBookLine, "before_delete", as_the_database)
    monkeypatch.undo()
    assert _row(client, platform, key)["hidden"]
    sheet = _day(client, platform)
    assert key in _shown(sheet, "sales") and sheet["values"][key] == 400
    assert key not in _shown(_day(client, platform, OLD_DAY), "sales")


def test_money_typed_as_a_payment_type_leaves_its_line(client, test_store_id, admin):
    """The empty line would go with it; money typed on it that moment
    keeps it, and the person's own save is not refused for it."""
    from sqlalchemy import event
    from sqlalchemy.exc import IntegrityError

    def typed_meanwhile(*_args):
        raise IntegrityError("DELETE", {}, Exception("a figure is on it"))

    set_store_modules(test_store_id, REGISTER_DAY_FLAG)

    def put(place, **over):
        return client.put(f"{BOOK}/accounts", headers=admin, json={"payment_types": [
            {"code": "9", "place": place, "name": "Gift cards", **over}]})

    assert put("own", add=True).status_code == 200
    event.listen(StoreBookLine, "before_delete", typed_meanwhile)
    try:
        r = put("cash")
    finally:
        event.remove(StoreBookLine, "before_delete", typed_meanwhile)
    assert r.status_code == 200, r.text
    row = next(p for p in r.json()["payment_types"] if p["code"] == "9")
    assert row["place"] == "cash"
    assert "Gift cards" in [
        x["name"] for x in client.get(URL, headers=admin).json()["lines"]]


def test_a_new_name_is_on_every_day_and_keeps_the_money(client, test_store_id, admin):
    key = _add(client, admin)
    _type(client, admin, key, 1_500)
    client.patch(f"{URL}/{key}", headers=admin, json={"name": "Ice"})
    sheet = _day(client, admin)
    labels = {f["key"]: f["label"] for c in sheet["layout"]
              for s in c["sections"] for f in s["fields"]}
    assert labels[key] == "Ice" and sheet["values"][key] == 1_500
    with db_session():
        pl = retail_pl(db.session, test_store_id, DAY.replace(day=1), DAY)
        assert [(x.name, x.amount_cents) for x in pl.sales if x.key == key] == [("Ice", 1_500)]


def test_a_locked_day_keeps_its_figures_when_a_field_is_added(client, test_store_id, admin):
    _type(client, admin, "taxable_sales", 7_000)
    assert client.post(f"{BOOK}/{DAY_ISO}/lock", headers=admin,
                       json={"locked": True}).status_code == 200
    before = _day(client, admin)["totals"]
    key = _add(client, admin)
    assert _day(client, admin)["totals"] == before
    assert client.patch(f"{BOOK}/{DAY_ISO}", headers=admin,
                        json={"values": {key: 100}}).status_code == 409


def test_one_stores_fields_are_not_anothers(client, test_store_id, admin):
    from api.Modules.StoreBook.Services.lines import own_lines
    _add(client, admin)
    with db_session():
        other = _store("cf-other")
        assert own_lines(db.session, other) == []


def test_adding_changing_and_deleting_a_field_is_in_the_log(client, test_store_id, platform):
    from api.Modules.Audit.Models import OperatorAuditLog
    key = _add(client, platform)
    client.patch(f"{URL}/{key}", headers=platform, json={"category": "liability"})
    _type(client, platform, key, 100)
    _delete(client, platform, key)
    _add(client, platform)
    _delete(client, platform, key)
    client.patch(f"{URL}/{key}", headers=platform, json={"hidden": False})
    with db_session():
        said = [row.summary for row in db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, target_type="store_book_line",
        ).order_by(OperatorAuditLog.id)]
    assert len(said) == 6 and all("Ice bags" in line for line in said), said
    assert [w for line in said for w in ("added", "deleted", "brought back") if w in line] == [
        "added", "deleted", "brought back", "deleted", "brought back"]


def test_a_purged_store_leaves_no_field():
    from api.Core.Clock import utc_now
    from api.Modules.Billing.Services import purge_expired_stores
    from api.Modules.StoreBook.Services import get_or_create_entry, set_cents
    from api.Modules.StoreBook.Services.lines import add_line
    from api.Modules.Tenancy.Models import Store

    def left(store_id):
        return db.session.query(StoreBookLine).filter_by(store_id=store_id).count()

    with db_session():
        gone, other = _store("cf-gone"), _store("cf-stays")
        for sid in (gone, other):
            line = add_line(db.session, sid, name="Ice bags", column="sales", user_id=None)
            db.session.flush()
            set_cents(get_or_create_entry(db.session, sid, DAY), f"line:{line.id}", 1_500)
        store = db.session.get(Store, gone)
        store.plan = "inactive"
        store.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        purge_expired_stores(db.session)
        assert (left(gone), left(other)) == (0, 1)
        assert db.session.query(StoreDailyLineValue).count() == 1


def test_a_new_store_has_no_field_of_its_own(client, test_store_id, admin):
    """The built-in ones are there, and the platform's ready-made names
    to pick from; nothing is put into a store by itself."""
    body = client.get(URL, headers=admin).json()
    assert body["lines"] and not [x for x in body["lines"] if x["custom"]]
    with db_session():
        assert db.session.query(StoreBookLine).filter_by(store_id=test_store_id).count() == 0
