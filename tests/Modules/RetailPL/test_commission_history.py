"""The commission of the days before a change, and money that is the same
commission under another name (retail audit, 2026-12-23).

Checked once against 1,000 random stores worked out by hand; these are
the cases that were wrong.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Services import delete_department, update_department
from api.Modules.Lottery.Models import LotteryDaySheet
from api.Modules.PosImport.Models import (
    PosMerchandiseCodeMovement as Mcm, PosMiscSummaryMovement as Msm,
    PosTaxLevelMovement as Tlm,
)
from api.Modules.RetailPL.Services.day_sales import book_sales_by_day
from api.Modules.StoreBook.Models import DepartmentPastLine, StoreDailyEntry
from api.Modules.StoreBook.Services import get_or_create_entry, set_cents
from api.Modules.StoreBook.Services.accounts import targets_for
from api.Modules.StoreBook.Services.register_day import pull_register_day
from tests._app import db, db_session
from tests.Modules.RetailPL.test_commission_estimate import (
    _dept, _line, _put, _sell,
)
from tests.Modules.RetailPL.test_retail_pl import (
    D, _amounts, _bank, _change, _pl, _store, _typed, _why,
)

OCT = (date(2026, 10, 1), date(2026, 10, 31))
DAY = date(2026, 10, 10)
LOT, OTHER = "lottery_estimate", "commission_estimate"


def _settled(sid):
    """The departments were made long ago: today is no set-up day."""
    for d in db.session.query(Department).filter_by(store_id=sid):
        d.created_at = datetime(2026, 1, 5)
    db.session.commit()


def _register(sid, day, sold):
    """The register's day: code → (gross, refunded), on the Daily book."""
    def head(seq):
        return dict(
            store_id=sid, source_file=f"r{day}.xml", report_sequence_number=1,
            primary_report_period=2, secondary_report_period=0,
            business_date=day, begin_date=day, begin_time=time(0, 0),
            end_date=day, end_time=time(23, 59), detail_seq=seq,
        )
    net = 0
    for i, (code, (gross, back)) in enumerate(sold.items(), 1):
        db.session.add(Mcm(
            **head(i), merchandise_code=code, sales_amount_cents=gross,
            refund_amount_cents=back,
        ))
        net += gross + back
    db.session.add(Tlm(
        **head(1), tax_level_id="101", merchandise_code="0",
        taxable_sales_amount_cents=net, tax_collected_amount_cents=0,
    ))
    db.session.add(Msm(
        **head(1), summary_code="totalizer", summary_sub_code="sales",
        summary_sub_code_modifier="sales", summary_amount_cents=net,
    ))
    db.session.commit()
    entry = get_or_create_entry(db.session, sid, day)
    assert pull_register_day(db.session, entry).ready
    db.session.commit()
    return entry


def _where(sid, dept):
    return targets_for(db.session, sid, [dept])[dept.id].line


def _october(sid):
    return {k: c for (_s, k), c in _amounts(_pl(sid, *OCT).other_income).items()}


# ── The days before a change ───────────────────────────────────


def _two_on_a_line(slug):
    sid = _store(slug)
    a = _dept(sid, "Scratch", "lottery_sell", 0.05, codes=["3"])
    b = _dept(sid, "Phone cards", "commission_sale", 0.2, line=_where(sid, a), codes=["9"])
    _settled(sid)
    _register(sid, DAY, {"3": (100_000, 0), "9": (10_000, 0)})
    assert _october(sid) == {LOT: 5_000, OTHER: 2_000}
    return sid, a, b


@pytest.mark.parametrize("change", ["delete", "again", "renumber", "move", "refunds"])
def test_a_change_leaves_the_days_before_it(change):
    with db_session():
        sid, a, _b = _two_on_a_line(f"past-{change}")
        if change in ("delete", "again"):
            delete_department(db.session, sid, a.id)
            db.session.commit()
        if change == "again":
            _dept(sid, "Scratch", "lottery_sell", 0.05, codes=["3"])
        elif change == "renumber":
            update_department(db.session, sid, a.id, pos_codes=["33"])
        elif change == "move":
            _put(sid, a, _line(sid, "Tickets", category="liability"))
        elif change == "refunds":
            back = _line(sid, "Given back", column="tenders", category="liability")
            _put(sid, a, _where(sid, a), refund_line=back)
        db.session.commit()
        assert _october(sid) == {LOT: 5_000, OTHER: 2_000}


@pytest.mark.parametrize("line", ["none", "in"])
def test_another_answer_leaves_the_days_before_it(line):
    """Scratch, 5 percent, becomes "Money for others": October was the
    lottery's, and Lotto on the same line keeps its own 10 percent."""
    from tests._place_department import place_department
    with db_session():
        sid = _store(f"past-kind-{line}")
        a = _dept(sid, "Scratch", "lottery_sell", 0.05, codes=["3"])
        _dept(sid, "Lotto", "lottery_sell", 0.1, line=_where(sid, a), codes=["4"])
        _settled(sid)
        _register(sid, DAY, {"3": (100_000, 0), "4": (100_000, 0)})
        assert _october(sid) == {LOT: 15_000}
        a = update_department(
            db.session, sid, a.id, department_type="other_money",
            answered=True,
        )
        place_department(db.session, sid, a, line, user_id=None)
        db.session.commit()
        assert _october(sid) == {LOT: 15_000}
        assert db.session.query(DepartmentPastLine).filter_by(store_id=sid).count() == 1


def test_a_department_put_on_a_line_says_nothing_of_the_days_before():
    with db_session():
        sid = _store("past-arrives")
        phone = _dept(sid, "Phone cards", "commission_sale", 0.1)
        other = _dept(sid, "Bill pay", "other_money", 0.02)
        _sell(sid, phone, 50_000, DAY)
        _settled(sid)
        assert _october(sid) == {OTHER: 5_000}
        _put(sid, other, _where(sid, phone))                    # moved onto it
        _dept(sid, "Gift", "commission_sale", 0.01, line=_where(sid, phone))
        assert _october(sid) == {OTHER: 5_000}


def test_adding_a_department_writes_no_past_place():
    with db_session():
        sid = _store("past-none")
        _dept(sid, "Phone cards", "commission_sale", 0.1)
        _dept(sid, "Gift cards", "commission_sale", 0.05, line="new")
        assert db.session.query(DepartmentPastLine).filter_by(store_id=sid).count() == 0


def test_a_new_percent_leaves_the_days_before_it():
    """The state raised the lottery's percent (owner, 2026-12-23): the
    months before keep the one they had."""
    with db_session():
        sid, a, _b = _two_on_a_line("past-dated")
        a.created_at = datetime(2026, 9, 1)
        db.session.commit()
        update_department(
            db.session, sid, a.id, commission_rate=0.06,
            commission_since=date(2026, 11, 1), answered=True,
        )
        db.session.commit()
        assert _october(sid) == {LOT: 5_000, OTHER: 2_000}
        november = (date(2026, 11, 1), date(2026, 11, 30))
        _register(sid, date(2026, 11, 5), {"3": (100_000, 0)})
        assert _amounts(_pl(sid, *november).other_income) == {("estimate", LOT): 6_000}
        # It was really so from the middle of October.
        update_department(
            db.session, sid, a.id, commission_rate=0.06, commission_since=DAY,
        )
        db.session.commit()
        assert _october(sid)[LOT] == 6_000


def test_a_percent_set_the_day_it_is_added_is_for_every_day():
    with db_session():
        sid, a, _b = _two_on_a_line("past-rate")
        update_department(db.session, sid, a.id, pos_codes=["33"])
        update_department(db.session, sid, a.id, commission_rate=0.06)
        db.session.commit()
        assert _october(sid)[LOT] == 6_000


# ── A line a person corrected ──────────────────────────────────


def test_a_correction_beside_prizes_keeps_the_commission():
    with db_session():
        sid = _store("fix-prizes")
        a = _dept(sid, "Scratch", "lottery_sell", 0.05, codes=["3"])
        line = _where(sid, a)
        _put(sid, _dept(sid, "Prizes", "lottery_cash", line=line, codes=["6"]), line)
        entry = _register(sid, DAY, {"3": (100_000, 0), "6": (-40_000, 0)})
        assert _october(sid) == {LOT: 5_000}
        set_cents(entry, line, 60_100)
        db.session.commit()
        assert _october(sid) == {LOT: 5_000}
        # By hand, the register sent nothing: what is on the line.
        _sell(sid, a, 30_000, DAY + timedelta(days=1))
        assert _october(sid) == {LOT: 6_500}


def test_a_corrected_refund_line_and_one_that_is_off():
    with db_session():
        sid = _store("fix-refund")
        a = _dept(sid, "Lotto", "lotto_sell", 0.05, codes=["3"])
        back = _line(sid, "Lottery refunds", column="tenders", category="liability")
        _put(sid, a, _where(sid, a), refund_line=back)
        entry = _register(sid, DAY, {"3": (100_000, -10_000)})
        assert _october(sid) == {LOT: 4_500}
        set_cents(entry, back, 1_000)
        db.session.commit()
        assert _october(sid) == {LOT: 4_950}

        off = _store("off-refund")
        b = _dept(off, "Lotto", "lotto_sell", 0.05, codes=["3"])
        _put(off, b, _where(off, b), refund_line="pay_ins")       # off by default
        _register(off, DAY, {"3": (100_000, -10_000)})
        assert _october(off) == {LOT: 4_500}


def test_two_departments_sharing_a_refund_line():
    with db_session():
        sid = _store("share-refund")
        a = _dept(sid, "Scratch", "lottery_sell")
        b = _dept(sid, "Phone cards", "commission_sale", 0.1)
        back = _line(sid, "Given back", column="tenders", category="liability")
        for d in (a, b):
            _put(sid, d, _where(sid, d), refund_line=back)
            _sell(sid, d, 100_000, DAY)
        entry = db.session.query(StoreDailyEntry).filter_by(store_id=sid).one()
        set_cents(entry, back, 10_000)
        db.session.commit()
        # Half of what was given back is each one's.
        assert _october(sid) == {LOT: 4_750, OTHER: 9_500}


# ── The same commission under another name ─────────────────────


def _named_income(sid, name, cents, how):
    from api.Modules.Monthly.Services.custom_categories import create_category
    from api.Modules.RetailPL.Services.entries import named_category
    if how == "typed":
        slug, _made = named_category(db.session, sid, "new_income", name)
        db.session.commit()
        _typed(sid, slug, cents)
        return
    slug = create_category(db.session, sid, name, "income").slug
    db.session.commit()
    _bank(sid, slug, cents)


@pytest.mark.parametrize("how", ["typed", "bank"])
@pytest.mark.parametrize("name", [
    "Lotto commission", "Scratch off commissions", "Comisión de lotería", "Commission",
])
def test_the_lotterys_commission_under_any_name_counts_once(name, how):
    with db_session():
        sid = _store(f"name-{abs(hash((name, how))) % 10**6}")
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        _named_income(sid, name, 4_700, how)
        assert _pl(sid).net_profit_cents == 4_700


def test_a_named_commission_replaces_its_own_departments_only():
    with db_session():
        sid = _store("name-phone")
        _sell(sid, _dept(sid, "Phone cards", "commission_sale", 0.1), 20_000)
        _sell(sid, _dept(sid, "Bill pay", "other_money", 0.01), 500_000)
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        assert _pl(sid).net_profit_cents == 12_000
        _named_income(sid, "Phone card commission", 1_900, "bank")
        pl = _pl(sid)
    assert pl.net_profit_cents == 11_900
    assert _why(pl)[(OTHER, "real_commission")] == 2_000


def test_a_gift_card_commission_is_not_the_phone_cards():
    with db_session():
        sid = _store("name-gift")
        _sell(sid, _dept(sid, "Phone cards", "commission_sale", 0.1), 20_000)
        _named_income(sid, "Gift card commission", 700, "bank")
        assert _pl(sid).net_profit_cents == 2_700


def test_a_formula_for_one_lottery_leaves_the_others_estimate():
    with db_session():
        sid = _store("own-one")
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        _sell(sid, _dept(sid, "Lotto", "lotto_sell"), 200_000)
        _line(
            sid, "Scratch kept", column="hidden", source="formula",
            formula="SCRATCH * COMMISSION(lottery_sell)",
        )
        assert _pl(sid).net_profit_cents == 15_000


@pytest.mark.parametrize("real", ["typed", "bank", "receipt"])
@pytest.mark.parametrize("percent", [0.05, 0])
def test_a_daily_book_line_and_a_real_figure_are_one_commission(real, percent):
    from api.Modules.RetailPL.Services.shapes import RetailPLError
    with db_session():
        sid = _store(f"own-{real}-{percent}")
        _sell(sid, _dept(sid, "Scratch", "lottery_sell", percent), 100_000)
        key = _line(sid, "Lottery commission")
        entry = db.session.query(StoreDailyEntry).filter_by(store_id=sid).one()
        set_cents(entry, key, 4_700)
        db.session.commit()
        if real == "typed":
            with pytest.raises(RetailPLError, match="Daily book line has the lottery"):
                _typed(sid, "lottery", 4_700)
        elif real == "bank":
            _named_income(sid, "Lottery commission", 4_700, "bank")
        else:
            db.session.add(LotteryDaySheet(store_id=sid, day=D, commissions_cents=4_700))
            db.session.commit()
        pl = _pl(sid)
        assert (pl.sales_cents, pl.net_profit_cents) == (0, 4_700)
        # The Dashboard's sales leave it out too.
        assert book_sales_by_day(db.session, sid, D, D) in ({}, {D: 0})


def test_a_small_bank_charge_is_no_commission():
    with db_session():
        sid = _store("name-charge")
        _sell(sid, _dept(sid, "Scratch", "lottery_sell"), 100_000)
        _named_income(sid, "Lottery commission", -300, "bank")
        assert _pl(sid).net_profit_cents == 4_700


# ── A figure a person said ─────────────────────────────────────


def test_a_figure_for_the_receipts_is_the_whole_months():
    with db_session():
        sid = _store("said-sheet")
        d = _dept(sid, "Scratch", "lottery_sell")
        for n in range(3):
            _sell(sid, d, 100_000, D + timedelta(days=n))
        db.session.add(LotteryDaySheet(store_id=sid, day=D, commissions_cents=5_100))
        db.session.commit()
        assert _pl(sid).net_profit_cents == 15_100
        _change(sid, "lottery_commission", 16_000)
        pl = _pl(sid)
        cut = D + timedelta(days=1)
        first, rest = _pl(sid, date(2026, 11, 1), cut), _pl(
            sid, cut + timedelta(days=1), date(2026, 11, 30),
        )
    assert pl.net_profit_cents == 16_000
    assert _why(pl)[(LOT, "real_commission")] == 15_000
    # The month's figure is on its last day; the parts add up to it.
    assert first.net_profit_cents + rest.net_profit_cents == 16_000


def test_a_figure_said_for_the_estimate_outlives_the_percent():
    with db_session():
        sid = _store("said-rate")
        d = _dept(sid, "Scratch", "lottery_sell")
        _sell(sid, d, 100_000)
        _change(sid, LOT, 4_850)
        update_department(db.session, sid, d.id, commission_rate=0)
        db.session.commit()
        assert _pl(sid).net_profit_cents == 4_850
        _typed(sid, "lottery", 4_900)
        assert _pl(sid).net_profit_cents == 4_900


# ── The tax report's split, and a formula ──────────────────────


def test_lottery_left_on_the_tax_split_is_named():
    with db_session():
        sid = _store("split-named")
        _dept(sid, "Scratch", "lottery_sell", line="merchandise", codes=["3"])
        _register(sid, D, {"3": (100_000, 0)})
        named = [x.key for x in _pl(sid).checks.pass_through_in_sales]
    assert named == ["non_taxable_sales"]


def test_a_formula_keeps_the_percent_of_a_type_with_no_department_left():
    with db_session():
        sid = _store("formula-gone")
        d = _dept(sid, "Scratch", "lottery_sell", 0.06)
        _sell(sid, d, 100_000, DAY)
        _settled(sid)
        _line(
            sid, "Kept", column="hidden", source="formula",
            formula="SCRATCH * COMMISSION(lottery_sell)",
        )
        assert _pl(sid, *OCT).net_profit_cents == 6_000
        delete_department(db.session, sid, d.id)
        db.session.commit()
        assert _pl(sid, *OCT).net_profit_cents == 6_000
