"""What a person marked "For store use" on a vendor's invoice is an
expense, the rest the cost of the goods, and the two are always the
whole of the money (owner, 2026-12-29).

The Daily book's Cash purchases keeps the whole invoice paid from the
register; only this statement splits it.
"""
from datetime import date, timedelta

import pytest

from api.Core.Clock import utc_now
from api.Modules.StoreBook.Services import (
    find_entry, get_cents, get_or_create_entry, update_entry,
)
from api.Modules.StoreBook.Services.cash_purchases import (
    LINE, cash_part, follow_invoices,
)
from tests._app import db, db_session
from tests.Modules.RetailPL.test_retail_pl import (
    D, NOV, _amounts, _change, _day, _pl, _store, _typed, _why,
)

GOODS, OWN = ("invoices", "invoices"), ("invoices", "store_use")
BOOK = ("book", LINE)
_number = iter(range(1, 10_000))


def _invoice(sid, *lines, on=D, tax=0, verified=True, register=False, paid=None):
    """An invoice of ``lines``: (cents, for store use, sent back)."""
    from api.Modules.Catalog.Models import (
        PurchaseInvoice, PurchaseInvoiceLine, Vendor,
    )
    n = next(_number)
    vendor = Vendor(store_id=sid, name=f"Vendor {n}")
    db.session.add(vendor)
    db.session.flush()
    invoice = PurchaseInvoice(
        store_id=sid, vendor_id=vendor.id, invoice_number=str(n),
        invoice_date=on, tax_cents=tax, other_cents=0,
        subtotal_cents=sum(-c if back else c for c, _own, back in lines),
        status="paid" if register else "open", paid_from_register=register,
        paid_on=(paid or on) if register else None,
        verified_at=utc_now() if verified else None,
    )
    db.session.add(invoice)
    db.session.flush()
    for cents, own, back in lines:
        db.session.add(PurchaseInvoiceLine(
            store_id=sid, invoice_id=invoice.id, description="x",
            quantity=1,
            unit_cost_cents=cents, line_total_cents=cents, store_use=own,
            is_return=back,
        ))
    db.session.flush()
    follow_invoices(db.session, sid, was=[], now=[cash_part(invoice)])
    db.session.commit()
    return invoice


def _minutes_ago(minutes, *rows):
    """When these were written down, one after the other: a computer's
    clock may give two of them the same moment."""
    for row in rows:
        when = utc_now() - timedelta(minutes=minutes)
        for name in ("created_at", "first_verified_at", "updated_at"):
            if hasattr(row, name):
                setattr(row, name, when)
    db.session.commit()


def _figure(sid, key):
    from api.Modules.RetailPL.Models import RetailPLFigure
    return db.session.query(RetailPLFigure).filter_by(
        store_id=sid, key=key).one()


def _type(sid, cents, day=D):
    """A person's number in Cash purchases."""
    entry = get_or_create_entry(db.session, sid, day)
    update_entry(db.session, entry, {LINE: cents})
    db.session.commit()


def _good(cents, back=False):
    return cents, False, back


def _own(cents, back=False):
    return cents, True, back


def test_an_invoice_of_120_with_20_for_store_use():
    """The owner's own example, paid by check."""
    with db_session():
        sid = _store("use-check")
        _day(sid, taxable_sales=100_000)
        _invoice(sid, _good(10_000), _own(2_000))
        pl = _pl(sid)
    assert _amounts(pl.cost) == {GOODS: 10_000}
    assert _amounts(pl.expenses) == {OWN: 2_000}
    line = pl.expenses[0]
    assert (line.name, line.count) == ("", 1)
    assert pl.net_profit_cents == 100_000 - 12_000


def test_the_same_one_paid_from_the_register():
    with db_session():
        sid = _store("use-cash")
        _day(sid, taxable_sales=100_000)
        _invoice(sid, _good(10_000), _own(2_000), register=True)
        pl = _pl(sid)
        # The Daily book has the whole of it.
        assert get_cents(find_entry(db.session, sid, D), LINE) == 12_000
    assert _amounts(pl.cost) == {BOOK: 10_000}
    assert _amounts(pl.expenses) == {OWN: 2_000}
    assert _why(pl) == {("invoices", "paid_from_register"): 12_000}
    assert pl.net_profit_cents == 100_000 - 12_000


def test_tax_delivery_and_deposits_stay_with_the_goods():
    with db_session():
        sid = _store("use-tax")
        _invoice(sid, _good(10_000), _good(500), _own(2_000), tax=165)
        pl = _pl(sid)
    assert _amounts(pl.cost) == {GOODS: 10_665}
    assert _amounts(pl.expenses) == {OWN: 2_000}


def test_an_invoice_of_nothing_but_store_use_has_no_goods():
    with db_session():
        sid = _store("use-only")
        _invoice(sid, _own(2_000))
        _invoice(sid, _own(700), register=True)
        pl = _pl(sid)
    assert pl.cost == []
    assert (_amounts(pl.expenses), pl.expenses[0].count) == ({OWN: 2_700}, 2)


def test_not_verified_yet_it_counts_nowhere():
    with db_session():
        sid = _store("use-wait")
        _invoice(sid, _good(10_000), _own(2_000), verified=False)
        pl = _pl(sid)
    assert (pl.cost, pl.expenses) == ([], [])
    assert _why(pl) == {("invoices", "to_verify"): 12_000}


def test_store_use_sent_back_comes_off_it():
    with db_session():
        sid = _store("use-back")
        _invoice(sid, _good(10_000), _own(2_000), _own(500, back=True))
        pl = _pl(sid)
        assert _amounts(pl.expenses) == {OWN: 1_500}
        assert _amounts(pl.cost) == {GOODS: 10_000}
        # A credit for bags alone: less was spent.
        _invoice(sid, _own(3_000, back=True))
        pl = _pl(sid)
    assert _amounts(pl.expenses) == {OWN: -1_500}
    assert _amounts(pl.cost) == {GOODS: 10_000}


@pytest.mark.parametrize("typed, goods, own", [
    (12_000, 10_000, 2_000),    # the whole of it
    (10_000, 10_000, 0),        # only the goods
    (11_000, 10_000, 1_000),    # between
    (15_000, 13_000, 2_000),    # more: other cash purchases too
    (0, 0, 0),                  # a person says: none
])
def test_what_a_person_typed_in_the_daily_book_is_what_is_split(typed, goods, own):
    with db_session():
        sid = _store(f"use-typed-{typed}")
        _day(sid, taxable_sales=100_000)
        _invoice(sid, _good(10_000), _own(2_000), register=True)
        _type(sid, typed)
        pl = _pl(sid)
    assert pl.cost_cents == goods
    assert pl.expenses_cents == own
    assert goods + own == typed


def test_each_day_is_split_by_its_own_invoices():
    """The 11th's typed figure is only its goods; the 10th's bags are
    not made up for out of it."""
    with db_session():
        sid = _store("use-days")
        _invoice(sid, _good(10_000), _own(2_000), register=True)
        _invoice(sid, _good(4_000), _own(1_000), register=True,
                 on=date(2026, 11, 11))
        _type(sid, 4_000, date(2026, 11, 11))
        pl = _pl(sid)
    assert (pl.cost_cents, pl.expenses_cents) == (14_000, 2_000)


def test_paid_in_another_month_the_money_is_in_that_one():
    """Dated in October, paid from the register in November: the Daily
    book's day is November's, and so are both halves."""
    with db_session():
        sid = _store("use-month")
        _invoice(sid, _good(10_000), _own(2_000), register=True,
                 on=date(2026, 10, 30), paid=D)
        october = _pl(sid, date(2026, 10, 1), date(2026, 10, 31))
        november = _pl(sid)
    assert (october.cost_cents, october.expenses_cents) == (0, 0)
    assert (november.cost_cents, november.expenses_cents) == (10_000, 2_000)


def test_the_register_rang_more_than_the_invoices():
    """1,200 rung, 1,151 on paper of which 51 bags: 1,149 is goods."""
    with db_session():
        sid = _store("use-more")
        _day(sid, taxable_sales=100_000, paid_out_purchases=120_000)
        _invoice(sid, _good(110_000), _own(5_100), register=True)
        pl = _pl(sid)
    assert (pl.cost_cents, pl.expenses_cents) == (114_900, 5_100)


def test_halves_of_a_month_add_up_to_it():
    with db_session():
        sid = _store("use-halves")
        for n in (3, 15, 16, 28):
            on = date(2026, 11, n)
            _invoice(sid, _good(1_033), _own(207), on=on)
            _invoice(sid, _good(911), _own(77), on=on, register=True)
        whole = _pl(sid)
        a, b = _pl(sid, NOV[0], date(2026, 11, 15)), _pl(sid, date(2026, 11, 16), NOV[1])
    assert whole.expenses_cents == 4 * (207 + 77)
    assert whole.cost_cents == 4 * (1_033 + 911)
    assert a.expenses_cents + b.expenses_cents == whole.expenses_cents
    assert a.cost_cents + b.cost_cents == whole.cost_cents


def test_a_figure_changed_before_the_mark_does_not_count_it_twice():
    """November's goods were changed to 130.00 by hand; then a line of it
    is marked for store use: that money left the goods."""
    with db_session():
        sid = _store("use-figure")
        invoice = _invoice(sid, _good(10_000), _good(2_000))
        _change(sid, "invoices", 13_000)
        assert _pl(sid).cost_cents == 13_000
        from api.Modules.Catalog.Models import PurchaseInvoiceLine
        db.session.query(PurchaseInvoiceLine).filter_by(
            invoice_id=invoice.id, line_total_cents=2_000,
        ).update({"store_use": True})
        db.session.commit()
        pl = _pl(sid)
        assert (pl.cost_cents, pl.expenses_cents) == (11_000, 2_000)
        # Its own figure can be changed too, and taken back.
        _change(sid, "store_use", 2_500)
        assert _pl(sid).expenses_cents == 2_500
        _change(sid, "store_use", None)
        assert _pl(sid).expenses_cents == 2_000


@pytest.mark.parametrize("register, key", [(False, "invoices"), (True, LINE)])
def test_new_store_use_takes_nothing_off_a_changed_figure(register, key):
    """November's goods were changed to 130.00 by hand; bags of 20.00
    come later, on a paper of their own. They were never in the 130.00."""
    with db_session():
        sid = _store(f"use-new-{register}")
        first = _invoice(sid, _good(10_000), _own(2_000), register=register)
        _change(sid, key, 13_000)
        _minutes_ago(20, first)
        _minutes_ago(10, _figure(sid, key))
        assert (_pl(sid).cost_cents, _pl(sid).expenses_cents) == (13_000, 2_000)
        _invoice(sid, _own(2_000), register=register, on=date(2026, 11, 12))
        pl = _pl(sid)
        assert (pl.cost_cents, pl.expenses_cents) == (13_000, 4_000)
        # Said again, the figure is what is said now.
        _change(sid, key, 13_500)
        assert (_pl(sid).cost_cents, _pl(sid).expenses_cents) == (13_500, 4_000)


def test_the_same_figure_said_again_knows_what_came_since():
    """130.00, a new invoice, 130.00 once more: that invoice's money is in
    it now, so a line of it marked later comes off."""
    from api.Modules.Catalog.Models import PurchaseInvoiceLine
    with db_session():
        sid = _store("use-again")
        first = _invoice(sid, _good(10_000))
        _change(sid, "invoices", 13_000)
        _minutes_ago(30, first)
        _minutes_ago(20, _figure(sid, "invoices"))
        second = _invoice(sid, _good(2_000), on=date(2026, 11, 12))
        _minutes_ago(10, second)
        _change(sid, "invoices", 13_000)
        db.session.query(PurchaseInvoiceLine).filter_by(
            invoice_id=second.id).update({"store_use": True})
        db.session.commit()
        pl = _pl(sid)
    assert (pl.cost_cents, pl.expenses_cents) == (11_000, 2_000)


def test_an_invoice_verified_after_the_change_is_new_money_too():
    with db_session():
        sid = _store("use-verified-later")
        first = _invoice(sid, _good(10_000))
        waiting = _invoice(
            sid, _good(500), _own(2_000), verified=False, on=date(2026, 11, 12))
        _change(sid, "invoices", 13_000)
        _minutes_ago(20, first, waiting)
        _minutes_ago(10, _figure(sid, "invoices"))
        waiting.verified_at = waiting.first_verified_at = utc_now()
        db.session.commit()
        pl = _pl(sid)
    assert (pl.cost_cents, pl.expenses_cents) == (13_000, 2_000)


def test_of_two_marked_on_one_day_only_the_known_one_comes_off():
    """The box holds less than the day's papers: what it has of the bags
    is the older paper's first."""
    with db_session():
        sid = _store("use-share")
        first = _invoice(sid, _good(10_000), _good(2_000), register=True)
        _change(sid, LINE, 13_000)
        _minutes_ago(20, first)
        _minutes_ago(10, _figure(sid, LINE))
        from api.Modules.Catalog.Models import PurchaseInvoiceLine
        db.session.query(PurchaseInvoiceLine).filter_by(
            invoice_id=first.id, line_total_cents=2_000,
        ).update({"store_use": True})
        db.session.commit()
        _invoice(sid, _own(3_000), register=True)
        assert (_pl(sid).cost_cents, _pl(sid).expenses_cents) == (11_000, 5_000)
        # 145.00 in the box: 100.00 of goods, 45.00 of the 50.00 of bags.
        _type(sid, 14_500)
        assert (_pl(sid).cost_cents, _pl(sid).expenses_cents) == (11_000, 4_500)


def test_cash_counted_before_the_days_sales_is_no_gain():
    """Cash purchases filled by itself is not the day's work yet."""
    with db_session():
        sid = _store("use-counted")
        _day(sid, opening_balance=20_000, closing_cash=50_000)
        _invoice(sid, _good(12_000), register=True)
        assert _pl(sid).cash_over_short_cents == 0
        # With the sales there the day is judged, the paid out in it.
        entry = find_entry(db.session, sid, D)
        update_entry(db.session, entry, {"taxable_sales": 42_000})
        db.session.commit()
        assert _pl(sid).cash_over_short_cents == 0
        update_entry(db.session, entry, {"taxable_sales": 41_000})
        db.session.commit()
        assert _pl(sid).cash_over_short_cents == 1_000


def test_two_halves_add_up_when_the_months_cash_comes_to_nothing():
    """120.00 paid out, 120.00 given back for goods: the 20.00 of bags is
    still an expense."""
    with db_session():
        sid = _store("use-nothing")
        _invoice(sid, _good(10_000), _own(2_000), register=True)
        _invoice(sid, _good(12_000, True), register=True, on=date(2026, 11, 20))
        whole = _pl(sid)
        a, b = _pl(sid, NOV[0], date(2026, 11, 15)), _pl(sid, date(2026, 11, 16), NOV[1])
        # Nothing of the store's own: no empty line.
        other = _store("use-nothing-at-all")
        _invoice(other, _good(12_000), register=True)
        _invoice(other, _good(12_000, True), register=True, on=date(2026, 11, 20))
        empty = _pl(other)
    assert (whole.cost_cents, whole.expenses_cents) == (-2_000, 2_000)
    assert a.cost_cents + b.cost_cents == whole.cost_cents
    assert a.expenses_cents + b.expenses_cents == whole.expenses_cents
    assert (empty.cost, empty.expenses) == ([], [])


def test_beside_the_stores_other_expenses():
    with db_session():
        sid = _store("use-rent")
        _typed(sid, "pl_money_order_rent", 20_000)
        _invoice(sid, _good(10_000), _own(2_000))
        pl = _pl(sid)
    assert pl.expenses_cents == 22_000
    assert not pl.checks.no_goods_cost


def test_a_new_store_with_nothing_has_no_such_line():
    with db_session():
        pl = _pl(_store("use-none"))
    assert (pl.cost, pl.expenses) == ([], [])
