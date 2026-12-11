"""A Daily book line for each department type a store uses (owner,
2026-12-10): a store starts with the register's own lines and adds a
service later; its first department of a type makes the line, with no
phone call and no second setup step.

Pinned:
* the first department of a type makes one line named after the type,
  in Sales, or in Tenders (subtracting) for a type that pays money out;
* a second department of the type, or an edit, reuses it;
* merchandise and fuel make none (the tax report split, the fuel line);
* a line of the store's own with the type's name is linked, not doubled;
* changing a department's type makes the new type's line;
* the department lands on its type's line with no row in the chart.
"""
from api.Modules.DayClose.Services import create_department, update_department
from api.Modules.StoreBook.Models import StoreBookAccount, StoreBookLine
from api.Modules.StoreBook.Services.accounts import (
    ADD, SUBTRACT, Target, targets_for,
)
from api.Modules.StoreBook.Services.lines import add_line
from api.Modules.StoreBook.Services.type_lines import (
    ensure_type_line, type_line_targets,
)
from tests._app import db, db_session
from tests.Modules.StoreBook.test_register_day import _store


def _own_lines(store_id):
    return [
        (line.name, line.column, line.type_key)
        for line in db.session.query(StoreBookLine).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        ).order_by(StoreBookLine.id)
    ]


def test_the_first_department_of_a_type_makes_its_line():
    with db_session():
        sid = _store("tl-first")
        create_department(db.session, sid, name="Lottery", department_type="lottery_sell")
        create_department(db.session, sid, name="Scratch PO", department_type="lottery_cash")
        db.session.commit()
        assert _own_lines(sid) == [
            ("Lottery sales", "sales", "lottery_sell"),
            ("Lottery cashed", "tenders", "lottery_cash"),
        ]
        by_type = type_line_targets(db.session, sid)
        assert by_type["lottery_sell"][1] == ADD
        assert by_type["lottery_cash"][1] == SUBTRACT


def test_a_second_department_and_an_edit_reuse_the_line():
    with db_session():
        sid = _store("tl-reuse")
        a = create_department(db.session, sid, name="MO 1", department_type="money_order")
        create_department(db.session, sid, name="MO 2", department_type="money_order")
        update_department(db.session, sid, int(a.id), name="Money order A")
        db.session.commit()
        assert _own_lines(sid) == [("Money order", "sales", "money_order")]
        assert ensure_type_line(db.session, sid, "money_order").name == "Money order"
        assert len(_own_lines(sid)) == 1


def test_merchandise_and_fuel_make_no_line():
    with db_session():
        sid = _store("tl-builtin")
        create_department(db.session, sid, name="Beer", department_type="merchandise")
        create_department(db.session, sid, name="Regular", department_type="fuel")
        db.session.commit()
        assert _own_lines(sid) == []
        assert ensure_type_line(db.session, sid, "merchandise") is None
        assert ensure_type_line(db.session, sid, "no_such_type") is None


def test_a_line_with_the_types_name_is_linked_not_doubled():
    with db_session():
        sid = _store("tl-link")
        add_line(db.session, sid, name="lotto SALES", column="sales", user_id=None)
        create_department(db.session, sid, name="Lotto", department_type="lotto_sell")
        db.session.commit()
        assert _own_lines(sid) == [("lotto SALES", "sales", "lotto_sell")]


def test_a_name_taken_by_another_types_line_gets_a_number():
    with db_session():
        sid = _store("tl-number")
        line = add_line(db.session, sid, name="Misc", column="sales", user_id=None)
        line.type_key = "service"   # made for another type
        db.session.flush()
        create_department(db.session, sid, name="Odd", department_type="misc")
        db.session.commit()
        assert ("Misc 2", "sales", "misc") in _own_lines(sid)


def test_changing_a_departments_type_makes_the_new_types_line():
    with db_session():
        sid = _store("tl-change")
        dept = create_department(db.session, sid, name="Fees", department_type="merchandise")
        db.session.commit()
        assert _own_lines(sid) == []
        update_department(db.session, sid, int(dept.id), department_type="check_cash_fee")
        db.session.commit()
        assert _own_lines(sid) == [("Check cashing fee", "sales", "check_cash_fee")]


def test_a_department_lands_on_its_types_line_with_no_chart_row():
    with db_session():
        sid = _store("tl-target")
        dept = create_department(db.session, sid, name="Lotto PO", department_type="lotto_cash")
        db.session.commit()
        key, effect = type_line_targets(db.session, sid)["lotto_cash"]
        assert targets_for(db.session, sid, [dept]) == {
            int(dept.id): Target(key, effect),
        }
        assert effect == SUBTRACT
        assert db.session.query(StoreBookAccount).filter_by(store_id=sid).count() == 0


def test_one_stores_type_lines_are_its_own():
    with db_session():
        a = _store("tl-a")
        b = _store("tl-b")
        create_department(db.session, a, name="Lottery", department_type="lottery_sell")
        db.session.commit()
        assert _own_lines(b) == []
        assert type_line_targets(db.session, b) == {}


def test_a_negative_department_lands_on_a_payout_line_in_tenders():
    """The prompt: "Is Negative Sales: a minus POS value shows plus in
    OUT". A negative Misc department pays money out whatever its type's
    own column, so it gets the type's payout line, subtracting."""
    with db_session():
        sid = _store("tl-negative")
        sale = create_department(db.session, sid, name="Bottle sale", department_type="misc")
        refund = create_department(
            db.session, sid, name="Bottle refund", department_type="misc",
            is_negative_sales=True,
        )
        db.session.commit()
        assert _own_lines(sid) == [
            ("Misc", "sales", "misc"),
            ("Misc payout", "tenders", "misc:out"),
        ]
        by_type = type_line_targets(db.session, sid)
        targets = targets_for(db.session, sid, [sale, refund])
        assert targets[int(sale.id)] == Target(by_type["misc"][0], ADD)
        assert targets[int(refund.id)] == Target(by_type["misc:out"][0], SUBTRACT)


def test_a_negative_department_of_a_payout_type_uses_the_types_own_line():
    with db_session():
        sid = _store("tl-negative-out")
        create_department(
            db.session, sid, name="Scratch PO", department_type="lottery_cash",
            is_negative_sales=True,
        )
        db.session.commit()
        assert _own_lines(sid) == [("Lottery cashed", "tenders", "lottery_cash")]


def test_ticking_negative_later_moves_the_department_to_the_payout_line():
    with db_session():
        sid = _store("tl-negative-edit")
        dept = create_department(db.session, sid, name="Returns", department_type="misc")
        update_department(db.session, sid, int(dept.id), is_negative_sales=True)
        db.session.commit()
        by_type = type_line_targets(db.session, sid)
        assert targets_for(db.session, sid, [dept])[int(dept.id)] == Target(
            by_type["misc:out"][0], SUBTRACT,
        )


def test_a_payout_line_with_negative_departments_is_in_use():
    from api.Modules.StoreBook.Services.lines import lines_overview
    with db_session():
        sid = _store("tl-negative-use")
        create_department(
            db.session, sid, name="Payout", department_type="misc",
            is_negative_sales=True,
        )
        db.session.commit()
        row = next(
            r for r in lines_overview(db.session, sid) if r["name"] == "Misc payout"
        )
        assert row["in_use"] is True
        assert row["type_key"] == "misc"
        assert row["type_payout"] is True
