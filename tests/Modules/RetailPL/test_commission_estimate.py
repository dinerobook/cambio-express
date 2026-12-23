"""The commission a store says it keeps (owner, 2026-12-23): the whole
sale is in the Daily book's In, only the percent is income, and a real
figure replaces the estimate, never adds to it.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import create_department, delete_department
from api.Modules.RetailPL.Services.commission import Seller, day_commissions
from api.Modules.StoreBook.Models import StoreDailyEntry
from api.Modules.StoreBook.Services import set_cents
from api.Modules.StoreBook.Services.accounts import targets_for
from api.Modules.StoreBook.Services.department_line import place_department
from tests._app import db, db_session
from tests.Modules.RetailPL.test_retail_pl import (
    D, _amounts, _bank, _change, _day, _pl, _store, _typed, _why,
)

EST = ("estimate", "lottery_estimate")


def _dept(sid, name, kind, rate=None, line="new", codes=None):
    d = create_department(
        db.session, sid, name=name, department_type=kind, commission_rate=rate,
        is_taxable=False, pos_codes=codes,
    )
    place_department(db.session, sid, d, line, name=name, user_id=None)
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
    from api.Modules.StoreBook.Services.lines import add_line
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


def _seller(code, rate, key="lottery_estimate"):
    return Seller((code,), Decimal(str(rate)), key)


@pytest.mark.parametrize("sellers, sold, expected", [
    # One percent for the line: the register is not asked.
    ([_seller("3", 0.05), _seller("36", 0.05)], {}, {"lottery_estimate": 500}),
    # Two: the register's day report splits it.
    ([_seller("3", 0.05), _seller("36", 0.06)], {"3": 6_000, "36": 4_000},
     {"lottery_estimate": 540}),
    # Typed by hand, nothing to split it by: the lowest.
    ([_seller("3", 0.05), _seller("36", 0.06)], {}, {"lottery_estimate": 500}),
    ([_seller("3", 0.05), _seller("9", 0)], {}, {}),
    ([_seller("3", 0.05), _seller("9", 0.1, "commission_estimate")],
     {"3": 5_000, "9": 5_000},
     {"lottery_estimate": 250, "commission_estimate": 500}),
])
def test_a_line_with_several_departments(sellers, sold, expected):
    assert day_commissions(10_000, sellers, sold) == expected
