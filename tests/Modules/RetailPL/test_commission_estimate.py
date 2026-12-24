"""The commission a store says it keeps (owner, 2026-12-23): the whole
sale is in the Daily book's In, only the percent is income, and a real
figure replaces the estimate, never adds to it.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import (
    create_department, delete_department, update_department,
)
from api.Modules.RetailPL.Services.commission import (
    Sale, Seller, SoldLine, day_commissions,
)
from api.Modules.StoreBook.Models import StoreDailyEntry, line_key
from api.Modules.StoreBook.Services import set_cents
from api.Modules.StoreBook.Services.accounts import save_changes, targets_for
from tests._place_department import place_department
from api.Modules.StoreBook.Services.lines import add_line
from tests._app import db, db_session
from tests.Modules.RetailPL.test_retail_pl import (
    D, _amounts, _bank, _change, _day, _pl, _store, _typed, _why,
)

EST = ("estimate", "lottery_estimate")


def _dept(sid, name, kind, rate=None, line="new", codes=None):
    """``line`` "new": what a person's In or Out makes for it."""
    d = create_department(
        db.session, sid, name=name, department_type=kind, commission_rate=rate,
        is_taxable=False, pos_codes=codes,
    )
    if line == "new":
        line = "out" if d.is_negative_sales else "in"
    place_department(db.session, sid, d, line, user_id=None)
    db.session.commit()
    return d


def _sell(sid, dept, cents, day=D, **money):
    """``cents`` typed on the department's Daily book line."""
    entry = db.session.query(StoreDailyEntry).filter_by(
        store_id=sid, entry_date=day,
    ).first() or _day(sid, day, **money)
    line = targets_for(db.session, sid, [dept])[dept.id].line
    set_cents(entry, line, cents)
    db.session.commit()
    return line


def test_only_the_percent_is_income():
    with db_session():
        sid = _store("est-plain")
        d = _dept(sid, "Scratch", "lottery_sell")
        _sell(sid, d, 100_000, taxable_sales=50_000)
        pl = _pl(sid)
    assert pl.sales_cents == 50_000             # the tickets are not sales
    assert _amounts(pl.other_income) == {EST: 5_000}
    assert pl.net_profit_cents == 55_000
    assert pl.checks.pass_through_in_sales == []


def test_prizes_paid_and_an_unticked_box_earn_nothing():
    with db_session():
        sid = _store("est-none")
        _sell(sid, _dept(sid, "Prizes", "lottery_cash"), 40_000)
        _sell(sid, _dept(sid, "Lotto", "lotto_sell", 0), 90_000)
        pl = _pl(sid)
    assert pl.other_income == [] and pl.expenses == [] and pl.net_profit_cents == 0


def test_two_halves_add_up_to_the_month():
    with db_session():
        sid = _store("est-halves")
        d = _dept(sid, "Scratch", "lottery_sell", 0.055)
        for n in range(7):
            _sell(sid, d, 3_333 + n, date(2026, 11, 3 + 4 * n))
        whole = _pl(sid).other_income_cents
        a = _pl(sid, date(2026, 11, 1), date(2026, 11, 15)).other_income_cents
        b = _pl(sid, date(2026, 11, 16), date(2026, 11, 30)).other_income_cents
    assert whole == a + b > 0


@pytest.mark.parametrize("how", ["typed", "bank"])
def test_a_real_figure_replaces_the_months_estimate(how):
    with db_session():
        sid = _store(f"est-{how}")
        d = _dept(sid, "Scratch", "lottery_sell")
        _sell(sid, d, 100_000)
        _sell(sid, d, 100_000, date(2026, 10, 10))
        if how == "typed":
            _typed(sid, "lottery", 4_700)
        else:
            _bank(sid, _lottery_category(sid), 4_700)
        pl = _pl(sid)
        before = _pl(sid, date(2026, 10, 1), date(2026, 10, 31))
    assert _amounts(pl.other_income) == {(how, "lottery"): 4_700}
    assert _why(pl)[("lottery_estimate", "real_commission")] == 5_000
    # Another month still has only its estimate.
    assert _amounts(before.other_income) == {EST: 5_000}


def _lottery_category(sid):
    """A bank category the P&L reads as the lottery's commission."""
    from api.Modules.Monthly.Services.custom_categories import create_category
    made = create_category(db.session, sid, "Lottery commission", "income")
    db.session.commit()
    return made.slug


def test_the_lottery_receipt_replaces_its_own_day():
    from api.Modules.Lottery.Models import LotteryDaySheet
    with db_session():
        sid = _store("est-sheet")
        d = _dept(sid, "Scratch", "lottery_sell")
        _sell(sid, d, 100_000)
        _sell(sid, d, 60_000, D + timedelta(days=1))
        db.session.add(LotteryDaySheet(store_id=sid, day=D, commissions_cents=5_400))
        db.session.commit()
        pl = _pl(sid)
    assert _amounts(pl.other_income) == {
        ("lottery", "lottery_commission"): 5_400, EST: 3_000,
    }


def test_a_daily_book_commission_line_replaces_it():
    with db_session():
        sid = _store("est-line")
        d = _dept(sid, "Scratch", "lottery_sell", 0.06)
        _sell(sid, d, 100_000)
        add_line(
            db.session, sid, name="Kept", column="hidden", category="revenue",
            source="formula", formula="SCRATCH * COMMISSION(lottery_sell)",
            user_id=None,
        )
        db.session.commit()
        pl = _pl(sid)
    # The line uses the store's own percent too.
    assert [(x.source, x.amount_cents) for x in pl.other_income] == [("book", 6_000)]


def test_phone_cards_keep_their_own_estimate_beside_a_typed_lottery():
    with db_session():
        sid = _store("est-phone")
        _sell(sid, _dept(sid, "Phone cards", "commission_sale", 0.1), 20_000)
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        _typed(sid, "lottery", 4_700)
        pl = _pl(sid)
    assert _amounts(pl.other_income) == {
        ("typed", "lottery"): 4_700, ("estimate", "commission_estimate"): 2_000,
    }
    assert pl.sales_cents == 0


def test_a_department_on_taxable_is_sales_already():
    with db_session():
        sid = _store("est-taxable")
        d = _dept(sid, "Scratch", "lottery_sell", line="taxable_sales")
        _sell(sid, d, 100_000)
        pl = _pl(sid)
    assert pl.sales_cents == 100_000 and pl.other_income == []
    assert [x.key for x in pl.checks.pass_through_in_sales] == ["taxable_sales"]


def test_the_box_stays_open():
    with db_session():
        sid = _store("est-change")
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        _change(sid, "lottery_estimate", 4_850)
        line = _pl(sid).other_income[0]
        assert (line.amount_cents, line.auto_cents) == (4_850, 5_000)
        # The statement arrives and is typed: that money counts once.
        _typed(sid, "lottery", 4_900)
        pl = _pl(sid)
    assert _amounts(pl.other_income) == {("typed", "lottery"): 4_900}


def test_a_deleted_department_keeps_the_days_it_sold_on():
    with db_session():
        sid = _store("est-deleted")
        d = _dept(sid, "Scratch", "lottery_sell")
        _sell(sid, d, 100_000)
        delete_department(db.session, sid, d.id)
        db.session.commit()
        assert not db.session.get(Department, d.id).is_active
        pl = _pl(sid)
    assert pl.other_income_cents == 5_000


def test_another_store_is_not_read():
    with db_session():
        a, b = _store("est-a"), _store("est-b")
        _sell(a, _dept(a, "Scratch", "lottery_sell"), 100_000)
        _day(b, taxable_sales=1_000)
        assert _pl(b).other_income == []


def _seller(code, rate, key="lottery_estimate", **kw):
    return Seller((code,), Decimal(str(rate)), key, **kw)


@pytest.mark.parametrize("sellers, sold, cents, expected", [
    # One percent for the line: the register is not asked.
    ([_seller("3", 0.05), _seller("36", 0.05)], {}, 10_000, 500),
    # Two: the register's day report splits it.
    ([_seller("3", 0.05), _seller("36", 0.06)], {"3": 6_000, "36": 4_000}, 10_000, 540),
    # Typed by hand, nothing to split it by: the lowest.
    ([_seller("3", 0.05), _seller("36", 0.06)], {}, 10_000, 500),
    ([_seller("3", 0.05), _seller("9", 0)], {}, 10_000, 0),
    # A person corrected the line: the same share of their figure.
    ([_seller("3", 0.05), _seller("36", 0.06)], {"3": 6_000, "36": 4_000}, 20_000, 1_080),
    # Tickets less prizes on one line, whichever sign prizes come with.
    ([_seller("3", 0.05), _seller("4", 0)], {"3": 100_000, "4": -40_000}, 60_000, 5_000),
    ([_seller("3", 0.05), _seller("4", 0, effect=-1)],
     {"3": 100_000, "4": 40_000}, 60_000, 5_000),
    # As much paid as sold: the line is 0, the commission is not.
    ([_seller("3", 0.05), _seller("4", 0)], {"3": 5_000, "4": -5_000}, 0, 250),
])
def test_a_line_with_several_departments(sellers, sold, cents, expected):
    got = day_commissions(
        SoldLine(sellers), cents, {k: Sale(v) for k, v in sold.items()},
    )
    assert sum(got.values()) == expected


def test_two_kinds_on_one_line_keep_their_own_estimate():
    line = SoldLine([_seller("3", 0.05), _seller("9", 0.1, "commission_estimate")])
    assert day_commissions(line, 10_000, {"3": Sale(5_000), "9": Sale(5_000)}) == {
        "lottery_estimate": 250, "commission_estimate": 500,
    }


# ── A commission the Daily book already holds ──────────────────


def _line(sid, name, **kw):
    line = add_line(
        db.session, sid, name=name, user_id=None,
        **{"column": "sales", "category": "revenue", **kw},
    )
    db.session.commit()
    return line_key(line.id)


@pytest.mark.parametrize("name, kind, rate, formula, kept", [
    ("Phone", "commission_sale", 0.1, "PHONE * COMMISSION(commission_sale)", 10_000),
    ("Scratch", "lottery_sell", 0.05, "SCRATCH * 5 / 100", 5_000),
])
def test_a_line_worked_out_from_the_sales_is_the_commission(
    name, kind, rate, formula, kept,
):
    with db_session():
        sid = _store(f"own-{kind}")
        _sell(sid, _dept(sid, name, kind, rate), 100_000)
        _line(sid, "Kept", column="hidden", source="formula", formula=formula)
        pl = _pl(sid)
    assert pl.net_profit_cents == kept
    assert "real_commission" in {why for _key, why in _why(pl)}


@pytest.mark.parametrize("dept, kind, line", [
    ("Scratch", "lottery_sell", "Lottery commission"),
    ("Tarjetas", "commission_sale", "Comisión tarjetas"),
])
def test_a_commission_line_a_person_types_is_the_commission(dept, kind, line):
    with db_session():
        sid = _store(f"typed-{kind}")
        _sell(sid, _dept(sid, dept, kind, 0.05), 100_000)
        key = _line(sid, line)
        assert _pl(sid).net_profit_cents == 5_000       # nothing typed yet
        entry = db.session.query(StoreDailyEntry).filter_by(store_id=sid).one()
        set_cents(entry, key, 4_700)
        db.session.commit()
        pl = _pl(sid)
    # The lottery's own is other income, whatever half it was put in.
    assert pl.net_profit_cents == 4_700
    assert pl.other_income_cents == (4_700 if kind == "lottery_sell" else 0)


def test_another_commission_line_replaces_nothing():
    with db_session():
        sid = _store("own-atm")
        _sell(sid, _dept(sid, "Phone cards", "commission_sale", 0.1), 20_000)
        key = _line(sid, "ATM commission")
        entry = db.session.query(StoreDailyEntry).filter_by(store_id=sid).one()
        set_cents(entry, key, 1_500)
        db.session.commit()
        pl = _pl(sid)
    assert pl.net_profit_cents == 3_500


def test_a_types_percent_never_moves_a_stores_formula():
    from api.Modules.DayClose.Models import DepartmentType
    with db_session():
        sid = _store("own-type")
        d = _dept(sid, "Scratch", "lottery_sell", 0)
        _sell(sid, d, 100_000)
        _line(sid, "Kept", source="formula", formula="SCRATCH * COMMISSION(lottery_sell)")
        typ = db.session.query(DepartmentType).filter_by(key="lottery_sell").one()
        assert typ.commission_rate == 0.05
        assert _pl(sid).net_profit_cents == 0
        update_department(db.session, sid, d.id, commission_rate=0.06)
        db.session.commit()
        assert _pl(sid).net_profit_cents == 6_000


# ── Where the sales are ────────────────────────────────────────


def _put(sid, dept, line, effect=1, **apart):
    save_changes(db.session, sid, [
        {"department_id": dept.id, "line": line, "effect": effect, **apart},
    ], user_id=None)
    db.session.commit()


def test_a_department_put_on_with_a_minus_still_earns():
    # Its register sends sales as a minus; the line holds a plus.
    with db_session():
        sid = _store("way-minus")
        d = _dept(sid, "Lottery", "lottery_sell")
        _put(sid, d, targets_for(db.session, sid, [d])[d.id].line, -1)
        _sell(sid, d, 100_000)
        assert _pl(sid).other_income_cents == 5_000


def test_refunds_on_their_own_line_come_off():
    with db_session():
        sid = _store("way-refunds")
        d = _dept(sid, "Lottery", "lottery_sell")
        back = _line(sid, "Lottery refunds", column="tenders", category="liability")
        _put(sid, d, targets_for(db.session, sid, [d])[d.id].line, refund_line=back)
        _sell(sid, d, 100_000)
        entry = db.session.query(StoreDailyEntry).filter_by(store_id=sid).one()
        set_cents(entry, back, 10_000)
        db.session.commit()
        assert _pl(sid).other_income_cents == 4_500


def test_moving_a_department_leaves_past_months():
    october = (date(2026, 10, 1), date(2026, 10, 31))
    with db_session():
        sid = _store("way-moved")
        d = _dept(sid, "Lottery", "lottery_sell")
        _sell(sid, d, 100_000, date(2026, 10, 10))
        place_department(db.session, sid, d, _line(sid, "Tickets"), user_id=None)
        db.session.commit()
        _sell(sid, d, 40_000)
        pl = _pl(sid)
        assert _pl(sid, *october).other_income_cents == 5_000
    # A second line of the type holds no store sales either.
    assert (pl.sales_cents, pl.other_income_cents) == (0, 2_000)


def test_a_persons_line_takes_the_kind_of_what_goes_on_it():
    with db_session():
        sid = _store("way-own")
        new, used = _line(sid, "Lottery sales"), _line(sid, "Old tickets")
        entry = _day(sid)
        set_cents(entry, used, 7_000)
        db.session.commit()
        _sell(sid, _dept(sid, "Scratch", "lottery_sell", line=new), 100_000)
        _dept(sid, "Lotto", "lotto_sell", line=used)
        pl = _pl(sid)
    # A line that already held money keeps what it was, and is named.
    assert (pl.sales_cents, pl.other_income_cents) == (7_000, 5_000)
    assert [x.name for x in pl.checks.pass_through_in_sales] == ["Old tickets"]


def test_a_changed_estimate_moves_only_with_a_receipt():
    from api.Modules.Lottery.Models import LotteryDaySheet

    def receipt(day):
        db.session.add(LotteryDaySheet(store_id=sid, day=day, commissions_cents=2_000))
        db.session.commit()

    def shown():
        return _amounts(_pl(sid).other_income)[EST]

    with db_session():
        sid = _store("est-moves")
        d = _dept(sid, "Lottery", "lottery_sell")
        days = [D + timedelta(days=n) for n in range(4)]
        for day in days[:3]:
            _sell(sid, d, 100_000, day)
        receipt(days[0])
        _change(sid, "lottery_estimate", 9_000)         # for days 2 and 3
        update_department(db.session, sid, d.id, commission_rate=0.08)
        _sell(sid, d, 150_000, days[0])                 # a receipt day corrected
        assert shown() == 9_000
        _sell(sid, d, 100_000, days[3])                 # a day after it was said
        receipt(days[3])
        assert shown() == 9_000
        receipt(days[1])                                # half of what it covers
        assert shown() == 4_500


def test_a_changed_estimate_ends_when_its_last_day_has_a_receipt():
    """Seen in the browser, 2026-12-23: the estimate was changed on the
    22nd, that day's receipt was typed, and the sales of the 23rd then
    earned nothing for the rest of the month."""
    from api.Modules.Lottery.Models import LotteryDaySheet
    with db_session():
        sid = _store("est-ends")
        d = _dept(sid, "Lottery", "lottery_sell")
        _sell(sid, d, 100_000, D)
        _change(sid, "lottery_estimate", 4_800)
        _sell(sid, d, 200_000, D + timedelta(days=1))
        assert _amounts(_pl(sid).other_income)[EST] == 4_800    # still the month's
        db.session.add(LotteryDaySheet(store_id=sid, day=D, commissions_cents=5_200))
        db.session.commit()
        pl = _pl(sid)
        assert _amounts(pl.other_income) == {
            ("lottery", "lottery_commission"): 5_200, EST: 10_000,
        }, _amounts(pl.other_income)
        assert next(x for x in pl.other_income if x.key == EST[1]).auto_cents is None
