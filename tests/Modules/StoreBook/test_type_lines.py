"""A Daily book line for a department type (owner, 2026-12-22): what
Gilbarco has built in shows by itself; the rest a person makes, first on
the register, then here. Replaces 2026-12-10's line that made itself.

Pinned:
* saving a department (any type, negative too) makes no line; the
  department is on no line until a person says where;
* the department form's choice: follow the type, a line, merchandise,
  no line, or a new line the person names;
* the first new line for a type is the type's own (Sales, or Tenders
  subtracting for money paid out) and its other departments follow it;
* a taken name is refused, the store's own line of that name is linked;
* a line the app made itself (before this rule) goes with its last
  department; a line a person made, or one in use, stays;
* the routes: chart_of_accounts.update and the register feed.
"""
import pytest

from api.Modules.DayClose.Services import (
    create_department, delete_department, update_department,
)
from api.Modules.StoreBook.Models import (
    StoreBookAccount, StoreBookLine, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.accounts import (
    ADD, NONE, SUBTRACT, Target, department_places, targets_for,
)
from api.Modules.StoreBook.Services.department_line import place_department
from api.Modules.StoreBook.Services.lines import add_line, lines_overview
from api.Modules.StoreBook.Services.type_lines import (
    ensure_type_line, type_line_targets,
)
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import _flag_on, _store

DEPTS = "/api/v2/dayclose/departments"


def _own_lines(store_id):
    return [
        (line.name, line.column, line.type_key)
        for line in db.session.query(StoreBookLine).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        ).order_by(StoreBookLine.id)
    ]


def _dept(sid, name, kind, **extra):
    return create_department(
        db.session, sid, name=name, department_type=kind, **extra,
    )


def _place(sid, dept, choice, name=None):
    return place_department(
        db.session, sid, dept, choice, name=name, user_id=None,
    )


def _target(sid, dept):
    return targets_for(db.session, sid, [dept])[int(dept.id)]


# ── No line makes itself ───────────────────────────────────


def test_saving_a_department_makes_no_line():
    with db_session():
        sid = _store("tl-none")
        dept = _dept(sid, "Lottery", "lottery_sell")
        _dept(sid, "Beer", "merchandise")
        _dept(sid, "Bottle refund", "misc", is_negative_sales=True)
        update_department(db.session, sid, int(dept.id), department_type="money_order")
        assert _own_lines(sid) == []
        assert _target(sid, dept) == Target(NONE)
        assert department_places(db.session, sid, [dept]) == {
            int(dept.id): (NONE, True),
        }


def test_merchandise_and_fuel_keep_their_built_in_place():
    with db_session():
        sid = _store("tl-builtin")
        beer = _dept(sid, "Beer", "merchandise")
        gas = _dept(sid, "Regular", "fuel")
        assert _target(sid, beer).line == "merchandise"
        assert _target(sid, gas).line == "fuel_amount"
        assert ensure_type_line(db.session, sid, "merchandise") is None
        assert ensure_type_line(db.session, sid, "no_such_type") is None
        assert _own_lines(sid) == []


# ── The person picks ───────────────────────────────────────


def test_a_new_line_is_the_types_and_its_other_departments_follow():
    with db_session():
        sid = _store("tl-new")
        first = _dept(sid, "Scratch PO", "lottery_cash")
        _place(sid, first, "new", "Scratch paid out")
        second = _dept(sid, "Scratch PO 2", "lottery_cash")
        assert _own_lines(sid) == [("Scratch paid out", "tenders", "lottery_cash")]
        key, effect = type_line_targets(db.session, sid)["lottery_cash"]
        assert effect == SUBTRACT
        assert _target(sid, first) == _target(sid, second) == Target(key, SUBTRACT)
        # It follows its type: nothing stored apart.
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 0


def test_a_second_new_line_of_a_type_is_a_plain_line_with_that_department():
    with db_session():
        sid = _store("tl-second")
        a = _dept(sid, "MO 1", "money_order")
        b = _dept(sid, "MO 2", "money_order")
        _place(sid, a, "new", "Money orders")
        _place(sid, b, "new", "Money orders desk 2")
        assert _own_lines(sid) == [
            ("Money orders", "sales", "money_order"),
            ("Money orders desk 2", "sales", None),
        ]
        assert _target(sid, a) != _target(sid, b)
        assert department_places(db.session, sid, [b])[int(b.id)][1] is False
        # And back on its type.
        _place(sid, b, "type")
        assert _target(sid, a) == _target(sid, b)


def test_a_new_line_for_merchandise_is_a_plain_in_line():
    with db_session():
        sid = _store("tl-merch")
        beer = _dept(sid, "Beer", "merchandise")
        _place(sid, beer, "new", "Beer")
        line = db.session.query(StoreBookLine).filter_by(store_id=sid).one()
        assert (line.name, line.column, line.type_key) == ("Beer", "sales", None)
        assert _target(sid, beer) == Target(line_key(line.id), ADD)


def test_a_negative_department_gets_its_types_payout_line_in_out():
    with db_session():
        sid = _store("tl-negative")
        sale = _dept(sid, "Bottle sale", "misc")
        back = _dept(sid, "Bottle refund", "misc", is_negative_sales=True)
        _place(sid, sale, "new", "Bottles")
        _place(sid, back, "new", "Bottles paid back")
        assert _own_lines(sid) == [
            ("Bottles", "sales", "misc"),
            ("Bottles paid back", "tenders", "misc:out"),
        ]
        by_type = type_line_targets(db.session, sid)
        assert _target(sid, sale) == Target(by_type["misc"][0], ADD)
        assert _target(sid, back) == Target(by_type["misc:out"][0], SUBTRACT)
        row = next(r for r in lines_overview(db.session, sid)
                   if r["name"] == "Bottles paid back")
        assert (row["in_use"], row["type_key"], row["type_payout"]) == (True, "misc", True)


def test_picking_an_out_line_subtracts_an_in_line_adds_and_none_is_none():
    with db_session():
        sid = _store("tl-pick")
        out = add_line(db.session, sid, name="All payouts", column="tenders", user_id=None)
        dept = _dept(sid, "Lotto PO", "lotto_cash")
        _place(sid, dept, line_key(out.id))
        assert _target(sid, dept) == Target(line_key(out.id), SUBTRACT)
        _place(sid, dept, "taxable_sales")
        assert _target(sid, dept) == Target("taxable_sales", ADD)
        _place(sid, dept, "none")
        assert _target(sid, dept) == Target(NONE)
        with pytest.raises(StoreBookError):
            _place(sid, dept, "closing_cash")


def test_the_stores_own_line_of_that_name_is_linked_a_taken_one_refused():
    with db_session():
        sid = _store("tl-link")
        add_line(db.session, sid, name="lotto SALES", column="sales", user_id=None)
        lotto = _dept(sid, "Lotto", "lotto_sell")
        _place(sid, lotto, "new", "Lotto sales")
        assert _own_lines(sid) == [("lotto SALES", "sales", "lotto_sell")]
        # On the other side it cannot take a payout: say so.
        paid = _dept(sid, "Lotto PO", "lotto_cash")
        with pytest.raises(StoreBookError, match="already a line"):
            _place(sid, paid, "new", "Lotto Sales")
        with pytest.raises(StoreBookError, match="at most 40"):
            _place(sid, paid, "new", "x" * 41)


def test_one_stores_type_lines_are_its_own():
    with db_session():
        a, b = _store("tl-a"), _store("tl-b")
        _place(a, _dept(a, "Lottery", "lottery_sell"), "new", "Lottery")
        assert _own_lines(b) == []
        assert type_line_targets(db.session, b) == {}


# ── A line the app once made goes with its last department ─


def test_the_apps_own_unused_line_goes_with_the_last_department():
    with db_session():
        sid = _store("tl-gone")
        a = _dept(sid, "Lottery 1", "lottery_sell")
        b = _dept(sid, "Lottery 2", "lottery_sell")
        ensure_type_line(db.session, sid, "lottery_sell")  # updated_by NULL
        delete_department(db.session, sid, int(a.id))
        assert len(_own_lines(sid)) == 1  # b still sells on it
        update_department(db.session, sid, int(b.id), department_type="service")
        assert _own_lines(sid) == []


def test_a_line_a_person_made_changed_or_uses_stays():
    from api.Modules.Auth.Models import User
    with db_session():
        sid = _store("tl-stays")
        user_id = int(db.session.query(User.id).first()[0])
        dept = _dept(sid, "Lottery", "lottery_sell")
        ensure_type_line(db.session, sid, "lottery_sell", user_id=user_id)
        delete_department(db.session, sid, int(dept.id))
        assert len(_own_lines(sid)) == 1

        # A formula names it.
        fee = _dept(sid, "Money order", "money_order")
        line = ensure_type_line(db.session, sid, "money_order")
        add_line(
            db.session, sid, name="MO half", column="hidden", user_id=None,
            source="formula", formula=f"{line.code} / 2",
        )
        delete_department(db.session, sid, int(fee.id))
        assert ("Money order", "sales", "money_order") in _own_lines(sid)


def test_a_line_the_person_picks_while_leaving_its_type_is_kept():
    with db_session():
        sid = _store("tl-keep")
        dept = _dept(sid, "Lottery", "lottery_sell")
        line = ensure_type_line(db.session, sid, "lottery_sell")
        key = line_key(line.id)
        update_department(
            db.session, sid, int(dept.id), department_type="service",
            book_line=key,
        )
        _place(sid, dept, key)
        assert _target(sid, dept) == Target(key, ADD)


# ── The routes ─────────────────────────────────────────────


@pytest.fixture
def admin(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    return {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}


def test_the_department_form_makes_the_line_and_says_where_it_goes(
    client, admin, test_store_id,
):
    resp = client.post(DEPTS, headers=admin, json={
        "name": "Lottery", "department_type": "lottery_sell", "is_taxable": False,
        "book_line": "new", "book_line_name": "Scratch tickets",
    })
    assert resp.status_code == 201, resp.text
    row = resp.get_json()["department"]
    assert row["book_line"].startswith("line:")
    assert row["book_line_from_type"] is True
    # The person who made it is on the line.
    line = db.session.query(StoreBookLine).filter_by(store_id=test_store_id).one()
    assert line.updated_by is not None

    # Left out: the line stays as it is.
    resp = client.put(f"{DEPTS}/{row['id']}", headers=admin, json={"name": "Lottery 2"})
    assert resp.get_json()["department"]["book_line"] == row["book_line"]
    resp = client.put(f"{DEPTS}/{row['id']}", headers=admin, json={"book_line": "none"})
    after = resp.get_json()["department"]
    assert (after["book_line"], after["book_line_from_type"]) == ("none", False)

    # A refused line saves nothing of the form.
    resp = client.put(f"{DEPTS}/{row['id']}", headers=admin, json={
        "name": "Renamed", "book_line": "line:999999"})
    assert resp.status_code == 422
    listed = client.get(DEPTS, headers=admin).get_json()["departments"]
    assert [d["name"] for d in listed] == ["Lottery 2"]


def test_the_choice_needs_the_register_feed_and_the_chart_box(client, test_store_id):
    headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    body = {"name": "Lottery", "department_type": "lottery_sell",
            "is_taxable": False, "book_line": "none"}
    assert client.post(DEPTS, headers=headers, json=body).status_code == 404
    # Without the choice the form works in every store.
    del body["book_line"]
    assert client.post(DEPTS, headers=headers, json=body).status_code == 201
