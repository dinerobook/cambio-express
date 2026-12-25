"""The Retail P&L (owner, 2026-12-22): worked out from the books, whole
for a store that reconciles nothing, and never counting the same money
twice.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLEntry
from api.Modules.RetailPL.Services import automatic_pl, retail_pl
from api.Modules.RetailPL.Services.entries import save_entry
from api.Modules.RetailPL.Services.figures import set_figure
from api.Modules.RetailPL.Services.money import same_money
from api.Modules.RetailPL.Services.shapes import RetailPLError
from api.Modules.StoreBook.Models import StoreDailyEntry
from api.Modules.StoreBook.Services import set_cents
from tests._app import db, db_session
from tests.Modules.Fuel.test_fuel_book import _fgm, _grades

NOV = (date(2026, 11, 1), date(2026, 11, 30))
D = date(2026, 11, 10)
RENT = "pl_money_order_rent"


def _store(slug, *flags_on, business="cstore"):
    """A c-store: no money services, so the bank feeds this page."""
    from api.Modules.Billing.Models import StoreFeatureOverride
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic",
              business_type=business)
    db.session.add(s)
    db.session.flush()
    for key in flags_on:
        db.session.add(StoreFeatureOverride(
            store_id=s.id, flag_key=key, enabled=True,
        ))
    db.session.commit()
    return s.id


def _day(sid, day=D, *, locked=False, **money):
    e = StoreDailyEntry(store_id=sid, entry_date=day)
    if locked:
        e.locked_at = datetime(2026, 12, 1)
    db.session.add(e)
    db.session.flush()
    for key, cents in money.items():
        set_cents(e, key, cents)
    db.session.commit()
    return e


def _bank(sid, slug, cents, day=D, **kw):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    acct = db.session.query(StripeBankAccount).filter_by(store_id=sid).first()
    if acct is None:
        acct = StripeBankAccount(
            store_id=sid, stripe_account_id=f"fca_{sid}",
            institution_name="Bank", last4="0230", enabled=True,
        )
        db.session.add(acct)
        db.session.flush()
    n = db.session.query(BankTransaction).count()
    row = BankTransaction(
        store_id=sid, stripe_bank_account_id=acct.id,
        stripe_transaction_id=f"txn_{sid}_{n}", amount_cents=cents,
        description="X", category_slug=slug, status="posted",
        posted_at=datetime(day.year, day.month, day.day, 18), **kw,
    )
    db.session.add(row)
    db.session.commit()
    return row


def _typed(sid, slug, cents, day=D):
    row, _name = save_entry(
        db.session, sid, day=day, slug=slug, cents=cents, note="", user_id=None,
    )
    db.session.commit()
    return row


def _change(sid, key, cents, month=D):
    set_figure(
        db.session, sid, month=month, key=key, cents=cents, user_id=None,
        work_out=lambda a, b: automatic_pl(db.session, sid, a, b),
    )
    db.session.commit()


def _pl(sid, start=NOV[0], end=NOV[1]):
    return retail_pl(db.session, sid, start, end)


def _amounts(lines):
    return {(x.source, x.key): x.amount_cents for x in lines}


def _why(pl):
    return {(x.key, x.reason): x.amount_cents for x in pl.left_out}


# ── A store that reconciles nothing ──────────────────────────


def test_a_store_with_no_bank_and_no_counts_has_a_whole_statement():
    with db_session():
        sid = _store("pl-hand")
        _day(sid, taxable_sales=100_000, non_taxable_sales=50_000, sales_tax=8_250)
        _typed(sid, "goods", 90_000)
        _typed(sid, RENT, 20_000)
        _typed(sid, "lottery", 5_000)
        pl = _pl(sid)
    assert pl.sales_cents == 150_000            # sales tax is not a sale
    assert pl.store_profit_cents == 60_000
    assert _amounts(pl.other_income) == {("typed", "lottery"): 5_000}
    assert _amounts(pl.expenses) == {("typed", RENT): 20_000}
    assert pl.net_profit_cents == 45_000
    # Nobody counted the cash: no loss, and no list of days to do.
    assert not pl.cash_counted and pl.over_short_cents == 0
    assert pl.checks.days_not_closed == []


@pytest.mark.parametrize("locked", [False, True])
def test_a_day_nobody_counted_is_never_a_loss(locked):
    """A lock is not a count: with it the whole day would read short."""
    with db_session():
        sid = _store(f"pl-uncounted-{locked}")
        _day(sid, taxable_sales=100_000, locked=locked)
        pl = _pl(sid)
    assert pl.cash_over_short_cents == 0 and pl.net_profit_cents == 100_000


def test_a_counted_day_counts_and_the_others_are_named():
    with db_session():
        sid = _store("pl-counted")
        _day(sid, taxable_sales=100_000, closing_cash=99_500)
        other = _day(sid, D + timedelta(days=1), taxable_sales=70_000).entry_date
        pl = _pl(sid)
    assert pl.cash_counted and pl.cash_over_short_cents == -500
    assert pl.checks.days_not_closed == [other]


def test_two_halves_of_a_month_add_up_to_the_month():
    with db_session():
        sid = _store("pl-halves")
        for n in (3, 15, 16, 28):
            _day(sid, date(2026, 11, n), taxable_sales=10_033, closing_cash=9_000)
        _typed(sid, RENT, 20_000, date(2026, 11, 1))
        _bank(sid, "pl_other_taxes", -7_001, date(2026, 11, 20))
        _change(sid, "pl_other_taxes", 9_000)
        whole = _pl(sid)
        a = _pl(sid, NOV[0], date(2026, 11, 15))
        b = _pl(sid, date(2026, 11, 16), NOV[1])
    assert a.net_profit_cents + b.net_profit_cents == whole.net_profit_cents


# ── The bank beside a person ─────────────────────────────────


def test_typed_and_bank_money_of_one_bill_counts_once():
    with db_session():
        sid = _store("pl-twin")
        _typed(sid, RENT, 200_000, date(2026, 11, 1))
        _bank(sid, RENT, -200_000, date(2026, 11, 4))
        _bank(sid, RENT, -3_000, date(2026, 11, 20))       # another bill
        pl = _pl(sid)
    assert _amounts(pl.expenses) == {
        ("typed", RENT): 200_000, ("bank", RENT): 3_000,
    }
    assert _why(pl) == {(RENT, "typed"): 200_000}


def test_next_months_rent_is_not_the_same_money():
    with db_session():
        sid = _store("pl-next-rent")
        _typed(sid, RENT, 200_000, date(2026, 11, 1))
        _bank(sid, RENT, -200_000, date(2026, 12, 1))
        nov, dec = _pl(sid), _pl(sid, date(2026, 12, 1), date(2026, 12, 31))
    assert nov.expenses_cents == 200_000 and dec.expenses_cents == 200_000


def test_a_weekly_payroll_pairs_with_the_nearest_bank_day():
    """Typed from December on: November's bank rows stay counted."""
    weeks = [date(2026, 11, 13) + timedelta(days=7 * n) for n in range(6)]
    bank = [("pay", d + timedelta(days=1), 50_000) for d in weeks]
    typed = [("pay", d, 50_000) for d in weeks if d.month == 12]
    assert sorted(d for _s, d, _c in same_money(typed, bank)) == [
        d + timedelta(days=1) for d in weeks if d.month == 12
    ]


def test_a_weekly_payroll_that_clears_late_still_pairs_every_week():
    typed = [("pay", date(2026, 11, d), 100) for d in (1, 8, 15, 22)]
    bank = [("pay", day + timedelta(days=10), 100) for _s, day, _c in typed]
    assert sorted(same_money(typed, bank)) == bank


def test_dismissed_and_void_bank_rows_are_nowhere():
    with db_session():
        sid = _store("pl-dismissed")
        _bank(sid, RENT, -100, dismissed_at=datetime(2026, 11, 11))
        row = _bank(sid, RENT, -200)
        row.status = "void"
        _bank(sid, "", -300)
        db.session.commit()
        pl = _pl(sid)
    assert pl.expenses == [] and pl.checks.bank_rows_without_category == 1


def test_a_store_with_money_services_keeps_its_bank_on_the_monthly_pl():
    with db_session():
        sid = _store("pl-msb", "module_money_services")
        _bank(sid, RENT, -200_000)
        _typed(sid, RENT, 1_000)
        pl = _pl(sid)
    assert pl.checks.bank_on_monthly
    assert _amounts(pl.expenses) == {("typed", RENT): 1_000}


def test_a_bank_category_can_be_left_out():
    with db_session():
        sid = _store("pl-off")
        _bank(sid, RENT, -200_000)
        db.session.add(RetailPLBankLine(store_id=sid, slug=RENT, counted=False))
        db.session.commit()
        pl = _pl(sid)
    assert pl.expenses == [] and pl.left_out[0].reason == "choice"
    assert pl.left_out[0].bank


# ── A figure that filled itself is never locked ──────────────


def test_a_changed_figure_counts_whatever_arrives_later():
    with db_session():
        sid = _store("pl-change")
        _bank(sid, RENT, -200_000)
        _change(sid, RENT, 210_000)
        line = _pl(sid).expenses[0]
        assert (line.amount_cents, line.auto_cents) == (210_000, 200_000)
        _bank(sid, RENT, -5_000, date(2026, 11, 25))
        line = _pl(sid).expenses[0]
        assert (line.amount_cents, line.auto_cents) == (210_000, 205_000)
        _change(sid, RENT, None)
        line = _pl(sid).expenses[0]
        assert (line.amount_cents, line.auto_cents) == (205_000, None)


def test_a_changed_figure_is_one_month_of_a_longer_statement():
    with db_session():
        sid = _store("pl-change-year")
        _bank(sid, RENT, -200_000, date(2026, 10, 5))
        _bank(sid, RENT, -200_000)
        _change(sid, RENT, 210_000)
        year = _pl(sid, date(2026, 1, 1), date(2026, 12, 31))
        october = _pl(sid, date(2026, 10, 1), date(2026, 10, 31))
    assert year.expenses_cents == 410_000
    assert october.expenses_cents == 200_000


def test_a_changed_figure_whose_money_moved_is_named_not_counted_twice():
    """The bank row went to another category, which counts it now."""
    with db_session():
        sid = _store("pl-change-gone")
        row = _bank(sid, RENT, -200_000)
        _change(sid, RENT, 210_000)
        row.category_slug = "pl_other_taxes"
        db.session.commit()
        pl = _pl(sid)
    assert _amounts(pl.expenses) == {("bank", "pl_other_taxes"): 200_000}
    assert _why(pl) == {(RENT, "changed"): 210_000}


def test_a_changed_figure_and_the_same_bill_typed_later_count_once():
    """Two bank rents changed to 4,100; then a person types one of them."""
    with db_session():
        sid = _store("pl-change-typed")
        _bank(sid, RENT, -200_000, D)
        _bank(sid, RENT, -150_000, D)
        _change(sid, RENT, 360_000)
        _typed(sid, RENT, 200_000)
        pl = _pl(sid)
        assert pl.expenses_cents == 360_000
        # Changed again after that, the figure is for what is left.
        _change(sid, RENT, 150_000)
        assert _pl(sid).expenses_cents == 350_000


def test_two_people_saving_the_same_line_share_its_row():
    from api.Modules.RetailPL.Models import RetailPLFigure
    from api.Core.Database import one_row
    with db_session():
        sid = _store("pl-change-race")
        which = dict(store_id=sid, month=date(2026, 11, 1), key=RENT)
        first = one_row(db.session, RetailPLFigure, which, amount_cents=1)
        assert one_row(db.session, RetailPLFigure, which, amount_cents=2) is first


def test_a_line_that_is_not_there_cannot_be_changed():
    with db_session():
        sid = _store("pl-change-none")
        with pytest.raises(LookupError):
            _change(sid, RENT, 100)
        with pytest.raises(LookupError):
            _change(sid, "fuel_cost", 100)


def test_a_refund_takes_back_what_it_refunds():
    with db_session():
        sid = _store("pl-refund")
        _bank(sid, RENT, -200_000)
        _bank(sid, RENT, 50_000)
        # A typed 500.00 is another bill, never the refund's copy.
        _typed(sid, RENT, 50_000)
        pl = _pl(sid)
    assert _amounts(pl.expenses) == {
        ("bank", RENT): 150_000, ("typed", RENT): 50_000,
    }
    assert pl.left_out == []


def test_a_day_with_only_the_closing_cash_is_no_profit():
    with db_session():
        sid = _store("pl-cash-only")
        _day(sid, closing_cash=50_000)
        pl = _pl(sid)
    assert pl.net_profit_cents == 0 and not pl.cash_counted


# ── Goods ────────────────────────────────────────────────────


def _invoice(sid, cents, *, from_register=False):
    from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
    v = Vendor(store_id=sid, name=f"V{cents}")
    db.session.add(v)
    db.session.flush()
    db.session.add(PurchaseInvoice(
        store_id=sid, vendor_id=v.id, invoice_number=str(cents),
        invoice_date=D, subtotal_cents=cents, tax_cents=100, other_cents=50,
        paid_from_register=from_register,
    ))
    db.session.commit()


def test_an_invoice_paid_from_the_register_is_counted_once():
    with db_session():
        sid = _store("pl-invoices")
        _day(sid, taxable_sales=100_000, paid_out_purchases=5_150)
        _invoice(sid, 30_000)
        _invoice(sid, 5_000, from_register=True)
        pl = _pl(sid)
    assert pl.cost_cents == 5_150 + 30_150
    assert _why(pl) == {("invoices", "paid_from_register"): 5_150}
    assert not pl.checks.no_goods_cost


def test_sales_with_no_cost_of_goods_are_named():
    with db_session():
        sid = _store("pl-no-cost")
        _day(sid, taxable_sales=100_000)
        assert _pl(sid).checks.no_goods_cost


# ── Fuel ─────────────────────────────────────────────────────


def _fuel_invoice(sid, grade_id, gallons, cents, day):
    from api.Modules.Fuel.Services.invoices import create_invoice
    create_invoice(db.session, sid, {
        "invoice_date": day, "payee": "J", "invoice_no": "", "bol_no": "",
        "lines": [{"grade_id": grade_id, "net_gallons": gallons,
                   "amount_cents": cents}],
    }, user_id=None)
    db.session.commit()


def test_fuel_costs_what_the_invoices_averaged():
    """1,000 gal at 2.00, then 1,000 at 3.00 before the second day's
    sale: 100 gal cost 200.00, then (900 × 2 + 1,000 × 3) / 1,900."""
    with db_session():
        sid = _store("pl-fuel", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, D)
        _fuel_invoice(sid, reg, 1000, 300_000, D + timedelta(days=1))
        for day in (D, D + timedelta(days=1)):
            _fgm(sid, day, {"001": [(100, 35_000)]})
            _day(sid, day, fuel_amount=35_000)
        pl = _pl(sid)
    assert pl.fuel.sales_cents == 70_000
    assert pl.fuel.cost_cents == 20_000 + round(100 * 480_000 / 1900)
    assert pl.sales == [] and pl.fuel.no_cost_sales_cents == 0


def test_fuel_with_no_cost_is_never_called_profit():
    with db_session():
        sid = _store("pl-fuel-none", "fuel_book")
        _grades(sid)
        _fgm(sid, D, {"001": [(100, 35_000)]})
        _day(sid, fuel_amount=35_000)
        pl = _pl(sid)
        assert pl.fuel.no_cost_sales_cents == 35_000
        assert pl.fuel_profit_cents == 0
        # The person knows what it cost: theirs replaces the unknown.
        _change(sid, "fuel_cost", 30_000)
        pl = _pl(sid)
        assert pl.fuel.no_cost_sales_cents == 0
        assert pl.fuel_profit_cents == 5_000
        assert pl.fuel.auto_cost_cents == 35_000


def test_a_store_without_the_fuel_book_types_its_fuel_bills():
    with db_session():
        sid = _store("pl-fuel-bills")
        _day(sid, date(2026, 11, 5), fuel_amount=500_000)
        _day(sid, date(2026, 12, 5), fuel_amount=100_000)
        _typed(sid, "fuel", 450_000, date(2026, 11, 28))
        nov = _pl(sid)
        # The bill's month decides, never the dates asked for.
        early = _pl(sid, NOV[0], date(2026, 11, 15))
        dec = _pl(sid, date(2026, 12, 1), date(2026, 12, 31))
    assert nov.fuel_profit_cents == 50_000
    assert early.fuel.no_cost_sales_cents == 0
    assert early.fuel_profit_cents == 500_000
    assert dec.fuel_profit_cents == 0               # nobody typed its cost


def test_a_fuel_bill_beside_a_fuel_invoice_counts_once():
    with db_session():
        sid = _store("pl-fuel-both", "fuel_book")
        reg, _p, _s = _grades(sid)
        db.session.add(RetailPLEntry(
            store_id=sid, day=D, slug="fuel", amount_cents=200_000,
        ))
        _fuel_invoice(sid, reg, 1000, 200_000, D)
        _fgm(sid, D, {"001": [(100, 35_000)]})
        _day(sid, fuel_amount=35_000)
        pl = _pl(sid)
        assert pl.fuel.bought_cents == 0 and pl.fuel.cost_cents == 20_000
        assert _why(pl) == {("fuel", "fuel_invoices"): 200_000}
        with pytest.raises(RetailPLError, match="Change the fuel cost"):
            _typed(sid, "fuel", 100)


def _fuel_day(sid, day, gallons, cents, **money):
    _fgm(sid, day, {"001": [(gallons, cents)]})
    _day(sid, day, fuel_amount=cents, **money)


def test_paying_last_months_delivery_is_not_this_months_fuel():
    """October's delivery, sold and paid for in November: the tank's
    cost counts, and the payment would charge the same fuel twice."""
    with db_session():
        sid = _store("pl-fuel-paid-later", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, date(2026, 10, 30))
        _bank(sid, _fuel_category(sid), -200_000)
        _fuel_day(sid, D, 1000, 300_000)
        pl = _pl(sid)
    assert pl.fuel.cost_cents == 200_000 and pl.fuel.has_invoices
    assert pl.fuel_profit_cents == 100_000
    assert _why(pl) == {("fuel", "fuel_invoices"): 200_000}


def _fuel_category(sid):
    from api.Modules.Monthly.Services.custom_categories import create_category
    return create_category(db.session, sid, "Fuel purchases", "expense").slug


def test_a_store_that_stopped_typing_invoices_goes_back_to_its_bills():
    with db_session():
        sid = _store("pl-fuel-stopped", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, date(2026, 7, 1))
        _typed(sid, "fuel", 260_000)
        _fuel_day(sid, D, 1000, 300_000)
        pl = _pl(sid)
    assert pl.fuel.bought_cents == 260_000 and not pl.fuel.has_invoices
    assert pl.fuel_profit_cents == 40_000


def test_an_invoice_without_an_amount_says_nothing_of_the_cost():
    with db_session():
        sid = _store("pl-fuel-no-amount", "fuel_book")
        reg, _p, _s = _grades(sid)
        # Alone in the month: the bill a person types is taken.
        _fuel_invoice(sid, reg, 1000, 0, D)
        _typed(sid, "fuel", 20_000)
        _fuel_day(sid, D, 100, 35_000)
        assert _pl(sid).fuel_profit_cents == 15_000

        # Beside one with an amount, the average is that one's.
        other = _store("pl-fuel-half-amount", "fuel_book")
        reg, _p, _s = _grades(other)
        _fuel_invoice(other, reg, 1000, 0, D)
        _fuel_invoice(other, reg, 1000, 200_000, D)
        _fuel_day(other, D, 100, 35_000)
        assert _pl(other).fuel.cost_cents == 20_000


def test_fuel_the_fuel_book_does_not_have_has_no_known_cost():
    with db_session():
        sid = _store("pl-fuel-beyond", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, D)
        _fgm(sid, D, {"001": [(100, 35_000)]})
        _day(sid, fuel_amount=100_000)
        pl = _pl(sid)
    assert pl.fuel.no_cost_sales_cents == 65_000
    assert pl.fuel_profit_cents == 15_000
    assert pl.checks.fuel_days_differ[0].amount_cents == 65_000


def test_fuel_money_with_no_gallons_has_no_known_cost():
    with db_session():
        sid = _store("pl-fuel-no-gallons", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, D)
        _fuel_day(sid, D, 0, 35_000)
        pl = _pl(sid)
    assert pl.fuel.no_cost_sales_cents == 35_000 and pl.fuel_profit_cents == 0


def test_fuel_only_in_the_fuel_book_is_named():
    with db_session():
        sid = _store("pl-fuel-only-book", "fuel_book")
        _grades(sid)
        _fgm(sid, D, {"001": [(100, 35_000)]})
        _day(sid, taxable_sales=10_000)
        pl = _pl(sid)
    assert pl.fuel is None
    assert [(x.day, x.amount_cents) for x in pl.checks.fuel_days_differ] == [
        (D, -35_000),
    ]


def test_a_changed_fuel_cost_adds_up_over_parts_of_the_month():
    """The fuel was sold in the first half; the change is applied on the
    month's last day, in the half that has no fuel of its own."""
    with db_session():
        sid = _store("pl-fuel-parts", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 1000, 200_000, date(2026, 11, 2))
        _fuel_day(sid, date(2026, 11, 3), 100, 35_000)
        _change(sid, "fuel_cost", 30_000)
        whole = _pl(sid)
        halves = [
            _pl(sid, NOV[0], date(2026, 11, 15)),
            _pl(sid, date(2026, 11, 16), NOV[1]),
        ]
    assert whole.fuel_profit_cents == 5_000
    assert whole.fuel.auto_cost_cents == 20_000
    assert sum(h.net_profit_cents for h in halves) == whole.net_profit_cents


def test_a_changed_month_leaves_the_other_months_automatic_cost_alone():
    with db_session():
        sid = _store("pl-fuel-two-months")
        for month, bill in ((10, 70_000), (11, 80_000)):
            _day(sid, date(2026, month, 5), fuel_amount=100_000)
            _typed(sid, "fuel", bill, date(2026, month, 6))
        _change(sid, "fuel_cost", 75_000)
        pl = _pl(sid, date(2026, 10, 1), NOV[1])
    # October's bill stays a bill; only November's was changed.
    assert pl.fuel.bought_cents == 70_000
    assert (pl.fuel.cost_cents, pl.fuel.auto_cost_cents) == (75_000, 80_000)
    assert pl.fuel_profit_cents == 55_000


def test_a_misread_stick_and_its_correction_cancel_out():
    from api.Modules.Fuel.Services.cost import fuel_costs
    from tests.Modules.Fuel.test_fuel_book import _stick
    with db_session():
        sid = _store("pl-fuel-misread", "fuel_book")
        reg, _p, _s = _grades(sid)
        _fuel_invoice(sid, reg, 5000, 1_000_000, D)
        for n, gallons in enumerate((5000, 6005, 5010)):
            _stick(sid, D + timedelta(days=n), reg, gallons, gallons_sold=0)
        found = fuel_costs(db.session, sid, *NOV).over_short
    # 1,005 up is a misread; 995 down after it leaves 10, not a loss.
    assert [round(x.gallons) for x in found if abs(x.gallons) < 1000] == [10]


# ── Lottery ──────────────────────────────────────────────────


def test_the_lottery_pays_a_commission_not_its_sales():
    from api.Modules.Lottery.Models import LotteryDaySheet
    with db_session():
        sid = _store("pl-lottery")
        _bank(sid, RENT, -100)
        db.session.add(RetailPLEntry(
            store_id=sid, day=D, slug="lottery", amount_cents=4_000,
        ))
        db.session.add(LotteryDaySheet(
            store_id=sid, day=D, online_sales_cents=90_000,
            commissions_cents=4_500,
        ))
        db.session.commit()
        pl = _pl(sid)
        assert _amounts(pl.other_income) == {
            ("lottery", "lottery_commission"): 4_500,
        }
        assert _why(pl) == {("lottery", "lottery_sheet"): 4_000}
        _change(sid, "lottery_commission", 4_700)
        assert _pl(sid).other_income_cents == 4_700


def test_a_commission_line_that_gives_nothing_holds_nothing():
    from api.Modules.DayClose.Models import DepartmentType
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        db.session.query(DepartmentType).filter_by(
            key="lotto_sell",
        ).update({"commission_rate": None})
        sid = _store("pl-lottery-empty-line")
        _day(sid, taxable_sales=1_000)
        add_line(
            db.session, sid, name="Lottery commission", column="hidden",
            category="revenue", source="formula",
            formula="COMMISSION(lotto_sell)", user_id=None,
        )
        db.session.commit()
        _typed(sid, "lottery", 5_000)
        pl = _pl(sid)
    assert _amounts(pl.other_income) == {("typed", "lottery"): 5_000}


def test_many_lottery_days_read_the_same_as_one_by_one():
    from api.Modules.Lottery.Models import LotteryDaySheet
    from api.Modules.Lottery.Services.day_sheet import (
        lottery_over_short, lottery_over_shorts,
    )
    with db_session():
        sid = _store("pl-lottery-days")
        for n in range(3):
            db.session.add(LotteryDaySheet(
                store_id=sid, day=D + timedelta(days=n),
                online_sales_cents=1_000 * n, commissions_cents=0,
            ))
        db.session.commit()
        # No register report on any of them: nothing to compare.
        assert lottery_over_shorts(db.session, sid, *NOV) == {}
        for row in db.session.query(LotteryDaySheet).filter_by(store_id=sid):
            row.settlements_register_cents = 700
        db.session.commit()
        many = lottery_over_shorts(db.session, sid, *NOV)
        assert set(many.values()) == {700} and len(many) == 3
        assert many == {
            day: lottery_over_short(db.session, sid, day) for day in many
        }


# ── The store's own lines ────────────────────────────────────


def test_a_worked_line_made_of_counted_lines_is_not_counted_again():
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        sid = _store("pl-derived")
        for name, formula in (
            ("All sales", "TAXABLE_SALES + NON_TAXABLE_SALES"),
            ("Card fee", "CARDS * 0.03"),
        ):
            add_line(
                db.session, sid, name=name, column="hidden",
                category="revenue" if name == "All sales" else "expense",
                source="formula", formula=formula, user_id=None,
            )
        db.session.commit()
        _day(sid, taxable_sales=100_000, cards=50_000)
        pl = _pl(sid)
    assert pl.sales_cents == 100_000
    assert pl.expenses_cents == 1_500
    assert [x.reason for x in pl.left_out] == ["derived"]
