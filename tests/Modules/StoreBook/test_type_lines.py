"""In or Out for a department (owner, 2026-12-23): said on the Chart of
accounts, never on the department's own form; what Gilbarco has built in
shows by itself.

Pinned:
* saving a department (any type, negative too) makes no line; it waits
  until a person says where, also beside a type that has a line;
* In makes a line of the department's name in Sales, Out one in Tenders
  that it subtracts from; a second press makes no second line, a change
  of mind moves the empty one across, and only a line that holds money
  gets a second one beside it (with a number);
* a ready-made type line a person takes gets its waiting departments;
* a line the app made itself (before this rule) goes with its last
  department; a line a person made, or one in use, stays;
* the route: chart_of_accounts.update and the register feed.
"""
from datetime import date

import pytest

from api.Modules.DayClose.Services import (
    create_department, delete_department, update_department,
)
from api.Modules.StoreBook.Models import (
    StoreBookLine, line_key,
)
from api.Modules.StoreBook.Services import (
    StoreBookError, get_or_create_entry, set_cents,
)
from api.Modules.StoreBook.Services.accounts import (
    ADD, NONE, SUBTRACT, Target, department_places, targets_for,
)
from tests._place_department import place_department
from api.Modules.StoreBook.Services.lines import (
    add_line, lines_overview, update_line,
)
from api.Modules.StoreBook.Services.payment_types import save_payment_types
from tests._app import db, db_session
from tests._type_line import ensure_type_line
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import _flag_on, _store

DEPTS = "/api/v2/dayclose/departments"
ACCOUNTS = "/api/v2/storebook/accounts"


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


def _place(sid, dept, choice):
    return place_department(db.session, sid, dept, choice, user_id=None)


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


def test_in_and_out_make_a_line_of_the_departments_name():
    with db_session():
        sid = _store("tl-new")
        sold = _dept(sid, "Lottery Sales", "lottery_sell")
        paid = _dept(sid, "Lottery Paid Out", "lottery_cash")
        assert _place(sid, sold, "in")[0] == "new daily book line 'Lottery Sales' (sales)"
        _place(sid, paid, "out")
        assert _own_lines(sid) == [
            ("Lottery Sales", "sales", None), ("Lottery Paid Out", "tenders", None),
        ]
        a, b = _target(sid, sold), _target(sid, paid)
        assert (a.effect, b.effect) == (ADD, SUBTRACT)
        assert {r["name"]: r["category"] for r in lines_overview(db.session, sid)
                if r["key"] in (a.line, b.line)} == {
            "Lottery Sales": "liability", "Lottery Paid Out": "liability",
        }
        # Pressed again: nothing changes.
        assert _place(sid, sold, "in") == []
        assert len(_own_lines(sid)) == 2


def test_a_change_of_mind_leaves_no_trail_of_lines():
    with db_session():
        sid = _store("tl-second")
        dept = _dept(sid, "Bottles", "misc")
        _place(sid, dept, "in")
        assert _place(sid, dept, "out")[0] == "daily book line 'Bottles' moved to tenders"
        assert _own_lines(sid) == [("Bottles", "tenders", None)]
        assert _target(sid, dept).effect == SUBTRACT
        _place(sid, dept, "in")
        # Money on it: its days stay In, so Out is a line of its own.
        entry = get_or_create_entry(db.session, sid, date(2026, 10, 1))
        set_cents(entry, _target(sid, dept).line, 500)
        db.session.flush()
        for side in ("out", "out", "in", "out"):
            _place(sid, dept, side)
        assert _own_lines(sid) == [
            ("Bottles", "sales", None), ("Bottles 2", "tenders", None),
        ]
        assert _target(sid, dept).effect == SUBTRACT


def test_a_line_others_are_on_never_moves_across():
    with db_session():
        sid = _store("tl-shared")
        a, b = _dept(sid, "Bottles", "misc"), _dept(sid, "Cans", "misc")
        _place(sid, a, "in")
        shared = _target(sid, a).line
        _place(sid, b, shared)
        _place(sid, a, "out")
        assert _target(sid, b) == Target(shared, ADD)
        assert _own_lines(sid) == [
            ("Bottles", "sales", None), ("Bottles 2", "tenders", None),
        ]


def test_corrected_to_goods_or_gas_it_shows_by_itself():
    with db_session():
        sid = _store("tl-corrected")
        ensure_type_line(db.session, sid, "lottery_sell")
        dept = _dept(sid, "Scratch Ice", "lottery_sell")
        for group, line in (("merchandise", "merchandise"), ("fuel", "fuel_amount")):
            update_department(db.session, sid, int(dept.id), type_group="lottery")
            assert department_places(db.session, sid, [dept])[int(dept.id)] == (NONE, True)
            update_department(db.session, sid, int(dept.id), type_group=group)
            assert department_places(db.session, sid, [dept])[int(dept.id)] == (line, False)


def test_goods_may_have_a_line_of_their_own():
    with db_session():
        sid = _store("tl-merch")
        beer = _dept(sid, "Beer", "merchandise")
        _place(sid, beer, "in")
        line = db.session.query(StoreBookLine).filter_by(store_id=sid).one()
        assert (line.name, line.column, line.type_key) == ("Beer", "sales", None)
        assert _target(sid, beer) == Target(line_key(line.id), ADD)
        _place(sid, beer, None)         # back in the tax report's split
        assert _target(sid, beer).line == "merchandise"


def test_a_new_department_waits_beside_a_type_that_has_a_line():
    with db_session():
        sid = _store("tl-wait")
        old = _dept(sid, "Scratch PO", "lottery_cash")
        line = ensure_type_line(db.session, sid, "lottery_cash")
        assert _target(sid, old).line == line_key(line.id)      # as before
        new = _dept(sid, "Scratch PO 2", "lottery_cash")
        assert department_places(db.session, sid, [new]) == {int(new.id): (NONE, True)}
        moved = _dept(sid, "Bills", "other_money")
        update_department(db.session, sid, int(moved.id), department_type="lottery_cash")
        assert _target(sid, moved) == Target(NONE)


def test_picking_an_out_line_subtracts_an_in_line_adds_and_none_is_none():
    with db_session():
        sid = _store("tl-pick")
        out = add_line(db.session, sid, name="All Payouts", column="tenders", user_id=None)
        dept = _dept(sid, "Lotto PO", "lotto_cash")
        _place(sid, dept, line_key(out.id))
        assert _target(sid, dept) == Target(line_key(out.id), SUBTRACT)
        _place(sid, dept, "taxable_sales")
        assert _target(sid, dept) == Target("taxable_sales", ADD)
        _place(sid, dept, "none")
        assert _target(sid, dept) == Target(NONE)
        with pytest.raises(StoreBookError):
            _place(sid, dept, "closing_cash")


def test_the_stores_own_line_of_that_name_is_used():
    with db_session():
        sid = _store("tl-link")
        add_line(db.session, sid, name="Lotto SALES", column="sales", user_id=None)
        _place(sid, _dept(sid, "Lotto Sales", "lotto_sell"), "in")
        assert _own_lines(sid) == [("Lotto SALES", "sales", None)]
        long = _dept(sid, "x" * 80, "misc")
        _place(sid, long, "in")
        assert _own_lines(sid)[-1][0] == "X" + "x" * 39


def test_one_stores_lines_are_its_own():
    with db_session():
        a, b = _store("tl-a"), _store("tl-b")
        _place(a, _dept(a, "Lottery", "lottery_sell"), "in")
        assert _own_lines(b) == []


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
            db.session, sid, name="MO Half", column="hidden", user_id=None,
            source="formula", formula=f"{line.code} / 2",
        )
        delete_department(db.session, sid, int(fee.id))
        assert ("Money order", "sales", "money_order") in _own_lines(sid)


# ── The route ──────────────────────────────────────────────


# ── A department gets another name (owner, 2026-12-29) ─────


def _rename(sid, dept, name):
    update_department(db.session, sid, int(dept.id), name=name)


def _names(sid):
    return [name for name, _column, _type in _own_lines(sid)]


def test_a_departments_line_takes_its_new_name():
    with db_session():
        sid = _store("tl-name")
        dept = _dept(sid, "Bottles", "misc")
        _place(sid, dept, "in")
        line = db.session.query(StoreBookLine).filter_by(store_id=sid).one()
        code, key = line.code, _target(sid, dept).line
        _rename(sid, dept, "Bottle  refunds")
        assert _names(sid) == ["Bottle Refunds"]
        # The same line: its days, its place and its formulas stay.
        assert (line.code, _target(sid, dept).line) == (code, key)
        # Only another spelling, and one too long for a line.
        _rename(sid, dept, "BOTTLE REFUNDS")
        assert _names(sid) == ["BOTTLE REFUNDS"]
        _rename(sid, dept, "B" * 50)
        assert _names(sid) == ["B" + "b" * 39]
        # A save that changes something else leaves the line alone.
        update_department(db.session, sid, int(dept.id), min_age=21)
        assert _names(sid) == ["B" + "b" * 39]


def test_a_name_somebody_else_gave_the_line_stays():
    with db_session():
        sid = _store("tl-named")
        dept = _dept(sid, "Bottles", "misc")
        _place(sid, dept, "in")
        update_line(db.session, sid, _target(sid, dept).line,
                    name="Empties", user_id=None)
        _rename(sid, dept, "Bottle Refunds")
        assert _names(sid) == ["Empties"]


def test_a_line_that_is_not_only_its_keeps_its_name():
    with db_session():
        sid = _store("tl-shared")
        dept, other = _dept(sid, "Bottles", "misc"), _dept(sid, "Cans", "misc")
        _place(sid, dept, "in")
        _place(sid, other, _target(sid, dept).line)
        _rename(sid, dept, "Bottle Refunds")
        assert _names(sid) == ["Bottles"]
        # A payment type is on it.
        coupon = _dept(sid, "Coupon", "misc", is_negative_sales=True)
        save_payment_types(db.session, sid, [
            {"code": "55", "place": "own", "name": "Coupon"},
        ], user_id=None)
        _place(sid, coupon, "out")
        assert _names(sid) == ["Bottles", "Coupon"]
        _rename(sid, coupon, "Paper coupon")
        assert _names(sid) == ["Bottles", "Coupon"]
        # The line of a whole type is every department's of it.
        ensure_type_line(db.session, sid, "lottery_sell")
        lotto = _dept(sid, _names(sid)[-1], "lottery_sell")
        _place(sid, lotto, line_key(int(
            db.session.query(StoreBookLine).filter_by(
                store_id=sid, type_key="lottery_sell").one().id)))
        before = _names(sid)
        _rename(sid, lotto, "Scratch")
        assert _names(sid) == before


def test_a_line_typed_by_hand_is_not_the_departments():
    """It is called the same, and the department is not on it."""
    with db_session():
        sid = _store("tl-hand")
        add_line(db.session, sid, name="ATM", column="sales", user_id=None)
        dept = _dept(sid, "ATM", "misc")
        _place(sid, dept, "none")
        _rename(sid, dept, "ATM fee")
        assert _names(sid) == ["ATM"]


def test_a_new_name_another_line_has_gets_a_number():
    with db_session():
        sid = _store("tl-taken")
        add_line(db.session, sid, name="Empties", column="sales", user_id=None)
        dept = _dept(sid, "Bottles", "misc")
        _place(sid, dept, "in")
        _rename(sid, dept, "Empties")
        assert _names(sid) == ["Empties", "Empties 2"]
        # The number goes with the next name.
        _rename(sid, dept, "Glass")
        assert _names(sid) == ["Empties", "Glass"]


def test_a_persons_own_number_in_a_name_stays():
    """"Scratch 20" is what somebody called it: no line has the plain
    name, so the number was never given for that."""
    with db_session():
        sid = _store("tl-number")
        dept = _dept(sid, "Scratch", "misc")
        line = add_line(
            db.session, sid, name="Scratch 20", column="sales", user_id=None)
        _place(sid, dept, line_key(int(line.id)))
        _rename(sid, dept, "Instant tickets")
        assert _names(sid) == ["Scratch 20"]


def test_the_line_it_was_on_before_takes_the_name_too():
    """Its older days show there, and a change of mind finds it again."""
    with db_session():
        sid = _store("tl-before")
        dept = _dept(sid, "Bottles", "misc", pos_codes=["31"])
        _place(sid, dept, "in")
        entry = get_or_create_entry(db.session, sid, date(2026, 10, 1))
        set_cents(entry, _target(sid, dept).line, 500)
        db.session.flush()
        _place(sid, dept, "out")
        assert _names(sid) == ["Bottles", "Bottles 2"]
        _rename(sid, dept, "Glass")
        assert _names(sid) == ["Glass 2", "Glass"]
        _place(sid, dept, "in")
        assert len(_names(sid)) == 2


def test_the_day_shows_a_departments_new_name(client, admin, test_store_id):
    dept = _made(client, admin, name="Bottles", type_group="misc")
    r = client.put(ACCOUNTS, headers=admin, json={"departments": [
        {"department_id": dept["id"], "line": "in", "effect": 1},
    ]})
    assert r.status_code == 200, r.text
    r = client.put(f"{DEPTS}/{dept['id']}", headers=admin, json={"name": "Glass"})
    assert r.status_code == 200, r.text
    day = client.get("/api/v2/storebook/2026-10-01", headers=admin).json()
    labels = [
        field["label"] for column in day["layout"]
        for section in column["sections"] for field in section["fields"]
    ]
    assert "Glass" in labels and "Bottles" not in labels


@pytest.fixture
def admin(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    return {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}


def _made(client, headers, **body):
    r = client.post(DEPTS, headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()["department"]


def test_the_chart_of_accounts_says_in_or_out(client, admin, test_store_id):
    sold = _made(client, admin, name="Lottery Sales", type_group="lottery")
    paid = _made(client, admin, name="Lottery Paid Out", type_group="lottery",
                 is_negative_sales=True)
    rows = {d["name"]: d for d in client.get(ACCOUNTS, headers=admin).json()["departments"]}
    assert rows["Lottery Sales"]["waiting"] and rows["Lottery Paid Out"]["waiting"]
    r = client.put(ACCOUNTS, headers=admin, json={"departments": [
        {"department_id": sold["id"], "line": "in", "effect": 1},
        {"department_id": paid["id"], "line": "out", "effect": 1},
    ]})
    assert r.status_code == 200, r.text
    rows = {d["name"]: d for d in r.json()["departments"]}
    assert {n: (d["effect"], d["waiting"]) for n, d in rows.items()} == {
        "Lottery Sales": (1, False), "Lottery Paid Out": (-1, False),
    }
    # The person who made it is on the line.
    with db_session():
        assert all(x.updated_by for x in db.session.query(StoreBookLine).filter_by(
            store_id=test_store_id,
        ))
    r = client.put(ACCOUNTS, headers=admin, json={"departments": [
        {"department_id": sold["id"], "line": "none", "effect": 1},
    ]})
    row = next(d for d in r.json()["departments"] if d["name"] == "Lottery Sales")
    assert (row["line"], row["waiting"]) == ("none", False)


def test_a_refused_choice_makes_no_line(client, admin, test_store_id):
    dept = _made(client, admin, name="Lottery", type_group="lottery")
    for bad in ({"department_id": 999_999, "line": "in", "effect": 1},
                {"department_id": dept["id"], "line": "closing_cash", "effect": 1}):
        r = client.put(ACCOUNTS, headers=admin, json={"departments": [
            {"department_id": _made(
                client, admin, name=f"D{bad['line']}", type_group="misc",
            )["id"], "line": "in", "effect": 1}, bad,
        ]})
        assert r.status_code in (404, 422), r.text
    with db_session():
        assert _own_lines(test_store_id) == []


def test_the_choice_needs_the_register_feed_and_the_chart_box(client, test_store_id):
    headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    # The department form works in every store.
    dept = _made(client, headers, name="Lottery", type_group="lottery")
    body = {"departments": [{"department_id": dept["id"], "line": "in", "effect": 1}]}
    assert client.put(ACCOUNTS, headers=headers, json=body).status_code == 404
