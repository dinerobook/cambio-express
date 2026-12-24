"""A department that is already on the Daily book, saved again.

The rule row behind a type (``department_guess.kind_for``) is never
shown, so it must never move a department by itself (review, 2026-12-23):

* a save that changes nothing, or only the name or the percent, leaves
  it on its line, one on a type the superadmin made too;
* the days already past keep their commission through a dated percent, a
  rename, another type, and a delete and re-add;
* a line's older days stay those of the departments that were on it,
  whoever joins it later;
* a service whose percent goes to or from "all of it" is income for that
  percent from its day on, never nothing and never all of it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from api.Core.Clock import store_local_today
from api.Modules.DayClose.Models import Department, DepartmentType
from api.Modules.DayClose.Services import (
    create_department, delete_department, update_department,
)
from api.Modules.StoreBook.Models import DepartmentPastLine, StoreBookLine
from api.Modules.StoreBook.Services.accounts import (
    NONE, department_places, targets_for,
)
from tests._place_department import place_department
from api.Modules.StoreBook.Services.type_lines import ensure_type_line
from tests._app import db, db_session
from tests.Modules.RetailPL.test_commission_estimate import _sell
from tests.Modules.RetailPL.test_retail_pl import _amounts, _pl, _store

MARCH = date(2026, 3, 10)


def _saved(sid, name, kind, rate=None, **more):
    """One saved before the five types."""
    dept = Department(
        store_id=sid, name=name, department_type=kind, commission_rate=rate,
        kind_answered=True, created_at=datetime(2026, 1, 5), **more,
    )
    db.session.add(dept)
    db.session.commit()
    return dept


def _save(dept, **said):
    """What the form sends: the type and the tick are always there."""
    said.setdefault("is_negative_sales", bool(dept.is_negative_sales))
    update_department(
        db.session, int(dept.store_id), int(dept.id), answered=True, **said,
    )
    db.session.commit()
    db.session.expire_all()


def _place(dept):
    return department_places(db.session, int(dept.store_id), [dept])[int(dept.id)]


def _in(dept):
    place_department(db.session, int(dept.store_id), dept, "in", user_id=None)
    db.session.commit()


def _earned(sid, day=MARCH):
    pl = _pl(sid, day.replace(day=1), day)
    return pl.sales_cents + sum(_amounts(pl.other_income).values())


@pytest.mark.parametrize("name, kind, group, rate, sent", [
    ("Lottery", "lotto_sell", "lottery", 0.05, 0.05),
    ("Paid Out", "lotto_cash", "lottery", None, None),
    ("Bills", "other_money", "services", 0.05, 0.05),
    ("Phone cards", "commission_sale", "services", None, 0),
    ("Money Order Fee", "service", "services", None, 1),
    ("Money order", "money_transfer", "services", None, 0),
])
def test_saved_unchanged_it_stays_on_its_line(name, kind, group, rate, sent):
    with db_session():
        sid = _store(f"sd-same-{kind}")
        ensure_type_line(db.session, sid, kind)
        dept = _saved(sid, name, kind, rate, is_negative_sales=kind == "lotto_cash")
        before = _place(dept)
        assert before[0].startswith("line:")
        more = {} if sent is None else {"commission_rate": sent}
        _save(dept, name=name, type_group=group, **more)
        assert (dept.department_type, dept.commission_rate, _place(dept)) == (
            kind, rate, before,
        )


@pytest.mark.parametrize("group, name", [
    ("merchandise", "Cigarettes"), ("lottery", "Lottery"),
    ("services", "Money order"), ("misc", "Coupons"),
])
def test_a_type_the_superadmin_made_is_kept(group, name):
    with db_session():
        sid = _store(f"sd-own-{group}")
        key = f"own_{group}"
        db.session.add(DepartmentType(
            key=key, name=key, group_key=group, sort_order=500, book_side="in",
            revenue_mode="pass_through" if group == "services" else "full_sale",
        ))
        db.session.commit()
        ensure_type_line(db.session, sid, key)
        dept = _saved(sid, name, key)
        before = _place(dept)
        more = {"commission_rate": 0} if group == "services" else {}
        _save(dept, name=name, type_group=group, **more)
        assert (dept.department_type, _place(dept)) == (key, before)


def test_a_new_name_or_percent_leaves_it_on_the_line():
    with db_session():
        sid = _store("sd-rename")
        for kind in ("lottery_sell", "commission_sale", "service"):
            ensure_type_line(db.session, sid, kind)
        lottery = _saved(sid, "Lottery tickets", "lottery_sell", 0.05)
        cards = _saved(sid, "Phone cards", "commission_sale", 0.10)
        places = _place(lottery), _place(cards)
        _save(lottery, name="Lotto tickets", type_group="lottery", commission_rate=0.05)
        _save(cards, type_group="services", commission_rate=0)
        assert (_place(lottery), _place(cards)) == places
        # Another type is another answer: it waits to be placed.
        _save(cards, type_group="misc")
        assert _place(cards) == (NONE, True)


def test_old_days_keep_their_percent_whatever_it_is_now():
    with db_session():
        sid = _store("sd-dated")
        today = store_local_today(db.session, sid)
        dept = _saved(sid, "Lottery tickets", "lottery_sell", 0.05)
        _in(dept)
        _sell(sid, dept, 100_000, MARCH)
        assert _earned(sid) == 5_000
        _save(
            dept, type_group="lottery", commission_rate=0.06,
            commission_since=today - timedelta(days=30),
        )
        assert _earned(sid) == 5_000
        _save(dept, name="Lotto tickets", type_group="lottery", commission_rate=0.06)
        assert _earned(sid) == 5_000
        _save(dept, type_group="services", commission_rate=0.5)
        assert _earned(sid) == 5_000
        _save(dept, type_group="misc")
        assert _earned(sid) == 5_000


def test_one_that_was_deleted_and_came_back_keeps_its_old_days():
    with db_session():
        sid = _store("sd-again")
        dept = _saved(sid, "Scratch", "lottery_sell", 0.05)
        _in(dept)
        _sell(sid, dept, 100_000, MARCH)
        delete_department(db.session, sid, int(dept.id))
        dept = create_department(
            db.session, sid, name="Scratch", type_group="lottery",
            commission_rate=0.06, answered=True,
        )
        db.session.commit()
        assert _earned(sid) == 5_000
        _save(dept, type_group="lottery", commission_rate=0.07)
        assert (_earned(sid), dept.commission_rate) == (5_000, 0.07)


@pytest.mark.parametrize("kind, was, now, earned", [
    ("commission_sale", 0.10, 0, 0), ("other_money", None, 0.10, 10_000),
    ("commission_sale", 0.10, 0.20, 20_000), ("money_order", None, 1, 100_000),
])
def test_a_percent_counts_from_the_day_that_was_picked(kind, was, now, earned):
    with db_session():
        sid = _store(f"sd-since-{kind}-{now}")
        today = store_local_today(db.session, sid)
        day = today - timedelta(days=10)
        dept = _saved(sid, "Phone cards", kind, was)
        _in(dept)
        _sell(sid, dept, 100_000, day)
        _save(
            dept, type_group="services", commission_rate=now,
            commission_since=today - timedelta(days=20),
        )
        assert _earned(sid, day) == earned


@pytest.mark.parametrize("was, now, earned", [
    (0, 1, 50_000), (0.05, 1, 50_000), (1, 0, 0), (1, 0.05, 2_500),
])
def test_all_of_it_or_a_part_a_line_with_no_figure_follows(was, now, earned):
    with db_session():
        sid = _store(f"sd-fee-{was}-{now}")
        dept = create_department(
            db.session, sid, name="Notary", type_group="services",
            commission_rate=was, answered=True,
        )
        _in(dept)
        _save(dept, type_group="services", commission_rate=now)
        assert _place(dept)[0].startswith("line:")
        _in(dept)                       # a second press changes nothing
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 1
        day = store_local_today(db.session, sid)
        _sell(sid, dept, 50_000, day)
        pl = _pl(sid, day.replace(day=1), day)
        assert pl.sales_cents + sum(_amounts(pl.other_income).values()) == earned
        assert not pl.checks.pass_through_in_sales


@pytest.mark.parametrize("kind, rate, march, said, today_earns", [
    # A fee, all income until now, of which only a part is kept from
    # today; and tickets that were really the store's own sale.
    ("service", None, 50_000, dict(type_group="services", commission_rate=0.05), 1_000),
    ("lottery_sell", 0.05, 2_500, dict(type_group="misc"), 20_000),
])
def test_a_line_with_figures_keeps_them_and_a_person_is_asked(
    kind, rate, march, said, today_earns,
):
    with db_session():
        sid = _store(f"sd-old-{kind}")
        dept = _saved(sid, "Notary", kind, rate)
        _in(dept)
        _sell(sid, dept, 50_000, MARCH)
        assert _earned(sid) == march
        _save(dept, **said)
        assert _place(dept) == (NONE, True)
        _in(dept)                       # In again: a line of its own
        names = [x.name for x in db.session.query(StoreBookLine).filter_by(
            store_id=sid,
        ).order_by(StoreBookLine.id)]
        assert names == ["Notary", "Notary 2"]
        day = store_local_today(db.session, sid)
        _sell(sid, dept, 20_000, day)
        assert (_earned(sid), _earned(sid, day)) == (march, today_earns)


def test_goods_now_are_taxable_like_new_ones():
    with db_session():
        sid = _store("sd-goods")
        dept = _saved(sid, "Beer", "lottery_sell", None, is_taxable=False)
        _save(dept, type_group="merchandise")
        assert dept.is_taxable is True
        # Its own answer stands from then on.
        _save(dept, type_group="merchandise", is_taxable=False)
        _save(dept, type_group="merchandise")
        assert dept.is_taxable is False


# ── More than one department on a line ─────────────────────


@pytest.mark.parametrize("kind, place", [
    ("lottery_sell", "waiting"), ("lottery_sell", "none"), ("merchandise", None),
])
def test_one_that_joins_a_line_today_says_nothing_of_its_older_days(kind, place):
    with db_session():
        sid = _store(f"sd-joins-{kind}-{place}")
        dear = _saved(sid, "Scratch 5", "lottery_sell", 0.10)
        _in(dear)
        # There since it was made, not since today.
        db.session.query(DepartmentPastLine).delete()
        _sell(sid, dear, 100_000, MARCH)
        cheap = _saved(sid, "Scratch", kind, 0.05 if place else None)
        if place == "none":
            place_department(db.session, sid, cheap, "none", user_id=None)
        place_department(db.session, sid, cheap, _place(dear)[0], user_id=None)
        db.session.commit()
        if place is None:
            _save(cheap, type_group="lottery", commission_rate=0.05)
        assert _earned(sid) == 10_000


def test_in_never_takes_the_line_of_a_department_with_a_number():
    with db_session():
        sid = _store("sd-number")
        five, plain = (
            _saved(sid, n, "lottery_sell", 0.05) for n in ("Scratch 5", "Scratch")
        )
        _in(five)
        _in(plain)
        assert _place(five) != _place(plain)
        names = {x.name for x in db.session.query(StoreBookLine).filter_by(store_id=sid)}
        assert names == {"Scratch 5", "Scratch"}


def test_in_takes_one_off_a_line_it_shares():
    with db_session():
        sid = _store("sd-split")
        ensure_type_line(db.session, sid, "lottery_sell")
        a = _saved(sid, "Scratch", "lottery_sell", 0.05)
        b = _saved(sid, "Instant", "lottery_sell", 0.05)
        shared = _place(a)
        assert _place(b) == shared
        _in(a)
        assert _place(a) != shared and _place(b) == shared
        # Alone on the ready-made line: that one is its own.
        _in(b)
        assert _place(b) == shared


def test_another_type_and_number_in_one_save_move_no_older_day():
    with db_session():
        sid = _store("sd-code")
        ensure_type_line(db.session, sid, "lottery_sell")
        scratch = _saved(sid, "Scratch", "lottery_sell", 0.10)
        _sell(sid, scratch, 100_000, MARCH)
        tickets = _saved(sid, "Tickets", "misc")
        _save(tickets, pos_codes=["7"])
        _save(tickets, type_group="lottery", commission_rate=0.05, pos_codes=["8"])
        assert _earned(sid) == 10_000


# ── A guess nobody had looked at ───────────────────────────


def test_a_wrong_first_answer_put_right_keeps_the_old_days():
    with db_session():
        sid = _store("sd-first")
        dept = _saved(sid, "Scratch", "lottery_sell", 0.05)
        dept.kind_answered = False
        _in(dept)
        _sell(sid, dept, 100_000, MARCH)
        _save(dept, type_group="misc")
        assert _earned(sid) == 5_000
        _save(dept, type_group="lottery", commission_rate=0.05)
        assert _earned(sid) == 5_000
        _save(dept, type_group="services", commission_rate=0.10)
        assert _earned(sid) == 5_000


def test_the_first_percent_of_a_guess_counts_for_all_its_days():
    with db_session():
        sid = _store("sd-first-rate")
        dept = _saved(sid, "Phone cards", "commission_sale")
        dept.kind_answered = False
        _in(dept)
        _sell(sid, dept, 100_000, MARCH)
        _save(dept, type_group="services", commission_rate=0.10)
        assert _earned(sid) == 10_000


def test_the_day_the_type_changes_keeps_what_it_sold():
    with db_session():
        sid = _store("sd-today")
        today = store_local_today(db.session, sid)
        dept = _saved(sid, "Scratch", "lottery_sell", 0.05)
        _in(dept)
        _sell(sid, dept, 100_000, today)
        _save(dept, type_group="misc")
        assert _earned(sid, today) == 5_000


# ── What was chosen for the other thing ────────────────────


@pytest.mark.parametrize("choice", ["in", "none", "taxable_sales"])
@pytest.mark.parametrize("group, line", [
    ("merchandise", "merchandise"), ("fuel", "fuel_amount"),
])
def test_goods_and_gas_show_by_themselves_whatever_was_said(choice, group, line):
    with db_session():
        sid = _store(f"sd-shows-{choice}-{group}")
        dept = _saved(sid, "Scratch Ice", "lottery_sell", 0.05)
        place_department(db.session, sid, dept, choice, user_id=None)
        if choice == "in":
            _sell(sid, dept, 100_000, MARCH)
        _save(dept, type_group=group)
        assert _place(dept) == (line, False)


def test_a_line_that_no_longer_fits_is_asked_again():
    with db_session():
        sid = _store("sd-unfit")
        beer = _saved(sid, "Beer", "merchandise")
        place_department(db.session, sid, beer, "taxable_sales", user_id=None)
        # Goods still, with the tick: the person's line stands.
        _save(beer, type_group="merchandise", is_negative_sales=True)
        assert _place(beer) == ("taxable_sales", False)
        _save(beer, type_group="lottery", is_negative_sales=False, commission_rate=0.05)
        assert _place(beer) == (NONE, True)
        _in(beer)
        _save(beer, type_group="lottery", is_negative_sales=True)
        assert _place(beer) == (NONE, True)


def test_a_category_a_person_picked_goes_across_with_the_line():
    with db_session():
        sid = _store("sd-category")
        dept = _saved(sid, "Donations", "misc")
        _in(dept)
        line = db.session.query(StoreBookLine).filter_by(store_id=sid).one()
        line.category = "liability"
        db.session.commit()
        place_department(db.session, sid, dept, "out", user_id=None)
        assert (line.column, line.category) == ("tenders", "liability")
        assert targets_for(db.session, sid, [dept])[int(dept.id)].effect == -1


def test_a_day_before_everybody_takes_the_percent_of_that_day():
    with db_session():
        sid = _store("sd-early")
        today = store_local_today(db.session, sid)
        dept = _saved(sid, "Scratch", "lottery_sell", 0.05)
        _save(
            dept, type_group="lottery", commission_rate=0,
            commission_since=today - timedelta(days=30),
        )
        _in(dept)
        _sell(sid, dept, 100_000, MARCH)
        assert _earned(sid) == 5_000
        assert _earned(sid, today) == 0


# ── The second read of every line (2026-12-23) ─────────────


def test_a_past_paid_out_stretch_stays_paid_out():
    """The tick is the past row's own: taken off later, the prizes of
    March do not turn into sales that earn."""
    with db_session():
        sid = _store("sd-past-minus")
        dept = _saved(sid, "Coupon", "misc", is_negative_sales=True)
        place_department(db.session, sid, dept, "out", user_id=None)
        db.session.commit()
        _save(dept, type_group="lottery", is_negative_sales=False, commission_rate=0.05)
        rows = db.session.query(DepartmentPastLine).filter_by(
            department_id=dept.id,
        ).order_by(DepartmentPastLine.id).all()
        assert rows and all(r.is_negative_sales for r in rows)


def test_one_that_was_on_the_line_twice_sold_its_day_once():
    from decimal import Decimal

    from api.Modules.RetailPL.Services.commission import Seller, _each_once
    was = Seller(rate=Decimal("0.05"), key="a", codes=("3",))
    now = Seller(rate=Decimal("0.06"), key="a", codes=("3",))
    other = Seller(rate=Decimal("0.05"), key="b", codes=("4",))
    assert _each_once([now, was, other]) == [now, other]


def test_a_day_of_refunds_only_is_shared_evenly():
    from types import SimpleNamespace

    from api.Modules.RetailPL.Services.commission import _given_back
    lines = {
        k: SimpleNamespace(back_sign={"r": 1}, others={}, sellers=[])
        for k in ("a", "b")
    }
    beside = {"a": {"r"}, "b": {"r"}}
    assert [_given_back(k, lines, beside, {"r": -1_000})[0] for k in lines] == [-500, -500]
