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
from api.Modules.StoreBook.Models import (
    StoreBookLine, StoreDailyLineValue, StorePaymentType,
)
from api.Modules.StoreBook.Services.register_day import REGISTER_DAY_FLAG
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules, turn_on_retail
from tests.conftest import (
    login_admin, login_employee, login_superadmin, make_employee_client,
)
from tests.Modules.StoreBook.test_register_day import (
    DAY, DAY_ISO, _ready_store, _store,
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
    return next(x["key"] for x in r.json()["lines"] if x["custom"] and x["name"] == name)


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
    assert client.patch(f"{URL}/{key}", headers=h, json={"hidden": True}).status_code == 403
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


def test_a_switched_off_name_is_still_taken(client, admin):
    """A second one would split its money; the page switches the first
    one on again instead."""
    key = _add(client, admin)
    client.patch(f"{URL}/{key}", headers=admin, json={"hidden": True})
    assert client.post(URL, headers=admin, json=ICE).status_code == 422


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


def test_two_of_one_name_are_never_on_together(client, admin):
    """The built-in Safe drop starts off, so the store may have a field
    called so. One of the two shows at a time, whichever is switched on;
    with both on the same money would be typed twice."""
    def refused(r):
        return r.status_code == 422 and r.json()["detail"] == (
            "A field named 'Safe drop' is on already. Switch that one off "
            "first: Chart of accounts, Custom fields.")

    mine = _add(client, admin, name="safe DROP", column="tenders")
    r = _switch(client, admin, "safe_drop")
    assert refused(r), r.text
    # Theirs off: the built-in one goes on, and theirs stays off.
    assert _switch(client, admin, mine, hidden=True).status_code == 200
    assert _switch(client, admin, "safe_drop").status_code == 200
    assert refused(_switch(client, admin, mine))
    # What is on already is not asked again, nor is switching off.
    assert _switch(client, admin, "safe_drop").status_code == 200
    # Another name frees it.
    assert _switch(client, admin, mine, hidden=False, name="Vault").status_code == 200
    assert {"safe_drop", mine} <= set(_shown(_day(client, admin), "tenders"))


def test_one_of_that_name_on_the_other_side_is_no_hindrance(client, admin):
    _add(client, admin, name="Safe drop", column="sales")
    assert _switch(client, admin, "safe_drop").status_code == 200


@pytest.mark.parametrize("place,key,name", [
    ("house", "house_account", "House account"),
    ("loyalty", "loyalty_rewards", "Loyalty rewards"),
    ("ebt", "ebt", "EBT"),
])
def test_a_payment_type_does_not_switch_on_a_second_one_of_its_name(
    client, test_store_id, admin, place, key, name,
):
    """The store types its house accounts on a field of its own; then the
    register's number 9 is said to be the house account. The register
    would fill the built-in one, a person types the same money on
    theirs: Out would hold it twice. The day names the money instead,
    until theirs is off."""
    sid = test_store_id
    set_store_modules(sid, REGISTER_DAY_FLAG)
    with db_session():
        db.session.query(StorePaymentType).delete()
        db.session.commit()
    # EBT is there while number 8 is: off for this store.
    assert _switch(client, admin, key, hidden=True).status_code == 200
    mine = _add(client, admin, name=name, column="tenders")
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "payment_types": [{"code": "9", "place": place, "name": "Nine", "add": True}]})
    assert r.status_code == 200, r.text
    out = _shown(_day(client, admin), "tenders")
    assert mine in out and key not in out
    assert _switch(client, admin, key).status_code == 422
    # Theirs off, the built-in one is there.
    assert _switch(client, admin, mine, hidden=True).status_code == 200
    assert _switch(client, admin, key).status_code == 200
    out = _shown(_day(client, admin), "tenders")
    assert key in out and mine not in out
    # With none of theirs in the way a number switches it on, as before.
    assert _switch(client, admin, key, hidden=True).status_code == 200
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "payment_types": [{"code": "11", "place": place, "name": "Eleven", "add": True}]})
    assert r.status_code == 200, r.text
    assert key in _shown(_day(client, admin), "tenders")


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


def test_one_that_is_off_does_not_come_back_beside_a_built_in_one(
    client, test_store_id, admin,
):
    """Theirs is off and the built-in one on; a payment type of its own
    kind takes that name."""
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    mine = _add(client, admin, name="Safe drop", column="tenders")
    assert _switch(client, admin, mine, hidden=True).status_code == 200
    assert _switch(client, admin, "safe_drop").status_code == 200
    r = client.put(f"{BOOK}/accounts", headers=admin, json={
        "payment_types": [{"code": "9", "place": "own", "name": "Safe drop", "add": True}]})
    assert r.status_code == 200, r.text
    on = {x["name"] for x in client.get(URL, headers=admin).json()["lines"]
          if x["custom"] and not x["hidden"]}
    assert on == {"Safe drop payments"}


def test_a_field_does_not_move_beside_a_built_in_one_of_its_name(client, admin):
    key = _add(client, admin, name="Cards", column="sales")
    assert _switch(client, admin, key, column="tenders").status_code == 422
    assert _switch(client, admin, key, column="tenders", name="Card slips").status_code == 200


def test_two_of_one_name_from_before_still_take_another_tick(client, test_store_id, admin):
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
    assert _switch(client, admin, key, name="Cards", category="expense").status_code == 200
    assert _switch(client, admin, "cards").status_code == 200
    assert _switch(client, admin, key, hidden=True).status_code == 200
    assert _switch(client, admin, key, category="tender").status_code == 200
    assert _switch(client, admin, key).status_code == 422


def test_a_field_switched_off_keeps_the_days_that_have_money(client, test_store_id, admin):
    key = _add(client, admin)
    _type(client, admin, key, 1_500)
    r = client.patch(f"{URL}/{key}", headers=admin, json={"hidden": True})
    assert r.status_code == 200
    # Another box typed on that day leaves its money alone.
    old = _type(client, admin, "taxable_sales", 500)
    assert key in _shown(old, "sales") and old["totals"]["sales_cents"] == 2_000
    assert key not in _shown(_day(client, admin, "2020-01-02"), "sales")
    # Back on, counted another way in the same go (Add field with its name).
    r = client.patch(f"{URL}/{key}", headers=admin,
                     json={"hidden": False, "category": "liability"})
    row = next(x for x in r.json()["lines"] if x["key"] == key)
    assert (row["hidden"], row["category"]) == (False, "liability")
    assert key in _shown(_day(client, admin, "2020-01-02"), "sales")


def test_only_an_empty_field_is_deleted(client, test_store_id, admin):
    give_admin_boxes(test_store_id, DELETE)
    key = _add(client, admin)
    # Money on two days that adds up to nothing is still money.
    for cents, day in ((-2_500, DAY_ISO), (2_500, "2020-01-02")):
        _type(client, admin, key, cents, day)
        assert client.delete(f"{URL}/{key}", headers=admin).status_code == 409
    _type(client, admin, key, 0, "2020-01-02")
    assert client.delete(f"{URL}/{key}", headers=admin).status_code == 409
    _type(client, admin, key, 0)
    # Off, with only 0.00 on its days: nothing holds it.
    client.patch(f"{URL}/{key}", headers=admin, json={"hidden": True})
    assert client.delete(f"{URL}/{key}", headers=admin).status_code == 200
    assert client.delete(f"{URL}/{key}", headers=admin).status_code == 404
    with db_session():
        assert db.session.query(StoreDailyLineValue).count() == 0


def test_money_typed_at_the_moment_of_the_delete_stops_it(client, test_store_id, admin):
    """The database refuses to take a field from under a figure: the
    person reads that it is in use, and nothing is lost."""
    from sqlalchemy import event
    from sqlalchemy.exc import IntegrityError

    def typed_meanwhile(*_args):
        raise IntegrityError("DELETE", {}, Exception("a figure is on it"))

    give_admin_boxes(test_store_id, DELETE)
    key = _add(client, admin)
    _type(client, admin, key, 0)
    event.listen(StoreBookLine, "before_delete", typed_meanwhile)
    try:
        r = client.delete(f"{URL}/{key}", headers=admin)
    finally:
        event.remove(StoreBookLine, "before_delete", typed_meanwhile)
    assert r.status_code == 409 and "is in use" in r.json()["detail"], r.text
    assert key in _shown(_day(client, admin), "sales")
    assert client.delete(f"{URL}/{key}", headers=admin).status_code == 200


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


def test_adding_changing_and_deleting_a_field_is_in_the_log(client, test_store_id, admin):
    from api.Modules.Audit.Models import OperatorAuditLog
    give_admin_boxes(test_store_id, DELETE)
    key = _add(client, admin)
    client.patch(f"{URL}/{key}", headers=admin, json={"category": "liability"})
    client.patch(f"{URL}/{key}", headers=admin, json={"hidden": True})
    client.delete(f"{URL}/{key}", headers=admin)
    with db_session():
        said = [row.summary for row in db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, target_type="store_book_line",
        ).order_by(OperatorAuditLog.id)]
    assert len(said) == 4 and all("Ice bags" in line for line in said), said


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
