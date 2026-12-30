"""The payment types with a module, a switch or a permission box off:
every route of the Payment types tab and of the lines, for every kind of
person, with the Retail module and the register's day close on and off
(owner, 2026-12-28: "module band kar k permission band kar k").

Each test is a row of ``api/Modules/StoreBook/SCENARIOS.md``.
"""
from __future__ import annotations

import pytest

from api.Modules.Fuel.Services.payments import open_items
from api.Modules.StoreBook.Models import StorePaymentType
from api.Modules.StoreBook.Services import (
    get_cents, get_or_create_entry, over_short_cents,
)
from api.Modules.StoreBook.Services.register_day import (
    REGISTER_DAY_FLAG, take_register_days,
)
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, make_employee_client
from tests.Modules.StoreBook.test_payment_types_ready_made import (
    EBT_CENTS, SIX, _close_with_the_six, _list, _save,
)
from tests.Modules.StoreBook.test_register_day import DAY, _setup_departments

BOOK = "/api/v2/storebook"
CHART = ("chart_of_accounts", "update")
DELETE = ("chart_of_accounts", "delete")

# What each person holds, and what each may do with everything on. The
# lines are the Custom fields box's (``test_custom_fields.py``): the
# Chart of accounts box alone never opens them.
PEOPLE = {
    "admin": {"see": 200, "save": 200, "line": 403, "delete": 403},
    "admin + delete": {"see": 200, "save": 200, "line": 403, "delete": 200},
    "no box": {"see": 403, "save": 403, "line": 403, "delete": 403},
    "daily book only": {"see": 403, "save": 403, "line": 403, "delete": 403},
    "chart only": {"see": 200, "save": 200, "line": 403, "delete": 403},
    # The Delete box opens nothing while the store's Admin lacks it.
    "chart + delete": {"see": 200, "save": 200, "line": 403, "delete": 403},
    "chart + delete, the admin too": {
        "see": 200, "save": 200, "line": 403, "delete": 200},
}
BOXES = {
    "no box": {},
    "daily book only": {"day_close": {"read": True, "update": True}},
    "chart only": {"chart_of_accounts": {"update": True}},
    "chart + delete": {"chart_of_accounts": {"update": True, "delete": True}},
}


def _person(client, sid, who):
    boxes, _, too = who.partition(", ")
    if boxes in BOXES:
        if too:
            give_admin_boxes(sid, "chart_of_accounts.delete")
        return make_employee_client(sid, permissions=BOXES[boxes])
    if who == "admin + delete":
        give_admin_boxes(sid, "chart_of_accounts.delete")
    return client, login_admin(client, sid)


def _ask(client, jwt, what):
    h = {"Authorization": f"Bearer {jwt}"}
    if what == "see":
        return client.get(f"{BOOK}/accounts", headers=h)
    if what == "save":
        return client.put(f"{BOOK}/accounts", headers=h, json={
            "payment_types": [{"code": "4", "place": "card", "name": "Debit"}]})
    if what == "line":
        return client.patch(
            f"{BOOK}/lines/house_account", headers=h, json={"hidden": False})
    return client.delete(f"{BOOK}/payment-types/203", headers=h)


@pytest.mark.parametrize("who", PEOPLE)
def test_who_may_do_what(client, test_store_id, who):
    with db_session():
        _setup_departments(test_store_id)
        db.session.query(StorePaymentType).delete()
        db.session.commit()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    c, jwt = _person(client, test_store_id, who)
    got = {what: _ask(c, jwt, what).status_code for what in PEOPLE[who]}
    assert got == PEOPLE[who]
    # Refused = nothing changed.
    with db_session():
        now = _list(test_store_id)
    assert ("203" not in now) == (got["delete"] == 200)
    assert (now["4"] == ("Debit", "card")) == (got["save"] == 200)


@pytest.mark.parametrize("who", PEOPLE)
def test_the_register_switch_off_closes_the_page_for_everyone(
    client, test_store_id, who,
):
    with db_session():
        db.session.query(StorePaymentType).delete()
        db.session.commit()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    c, jwt = _person(client, test_store_id, who)
    for what in ("see", "save", "delete"):
        assert _ask(c, jwt, what).status_code == 404, what
    with db_session():
        assert db.session.query(StorePaymentType).count() == 0


@pytest.mark.parametrize("who", ["admin", "admin + delete"])
def test_the_retail_module_off_closes_all_of_it(client, test_store_id, who):
    set_store_modules(test_store_id, REGISTER_DAY_FLAG)
    c, jwt = _person(client, test_store_id, who)
    set_store_modules(test_store_id, "module_day_close", enabled=False)
    assert {what: _ask(c, jwt, what).status_code for what in PEOPLE[who]} == {
        "see": 403, "save": 403, "line": 403, "delete": 403}
    h = {"Authorization": f"Bearer {jwt}"}
    assert client.get(f"{BOOK}/{DAY.isoformat()}", headers=h).status_code == 403


def test_switched_off_and_on_again_nothing_is_lost(client, test_store_id):
    """Off: the day keeps its money and its over / short, the page and
    the fuel book's cards are gone. On again: what the store had said is
    still there, and the day has nothing to take."""
    sid = test_store_id
    with db_session():
        _setup_departments(sid)
        db.session.query(StorePaymentType).delete()
        db.session.commit()
    set_store_modules(sid, REGISTER_DAY_FLAG)
    h = {"Authorization": f"Bearer {login_admin(client, sid)}"}
    day = f"{BOOK}/{DAY.isoformat()}"

    def money():
        with db_session():
            entry = get_or_create_entry(db.session, sid, DAY)
            return (
                get_cents(entry, "ebt"), get_cents(entry, "cards"),
                over_short_cents(entry),
            )

    with db_session():
        _close_with_the_six(sid)
        _save(sid, ("3", "none", "Check"))
        assert take_register_days(db.session, sid, [DAY]) == [DAY]
        db.session.commit()
        cards = len(open_items(db.session, sid).cards)
    before = money()
    assert before[:2] == (EBT_CENTS, 25_000) and cards == 3

    set_store_modules(sid, REGISTER_DAY_FLAG, enabled=False)
    body = client.get(day, headers=h).json()
    assert body["register_day"] is None
    keys = {f["key"] for c in body["layout"] for s in c["sections"]
            for f in s["fields"]}
    assert "ebt" in keys, "a box that holds money is always shown"
    assert money() == before
    with db_session():
        assert take_register_days(db.session, sid, [DAY]) == []
        # Only what the store itself had said.
        assert _list(sid)["3"] == ("Check", "none")
        assert open_items(db.session, sid).cards == []

    set_store_modules(sid, REGISTER_DAY_FLAG)
    body = client.get(day, headers=h).json()
    assert body["register_day"]["pending"] is False
    assert money() == before
    with db_session():
        assert _list(sid) == {**SIX, "3": ("Check", "none")}
        assert len(open_items(db.session, sid).cards) == 3
