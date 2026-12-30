"""Every vendor invoice is on the Retail P&L once, whatever happens to
it (owner, 2026-12-29): a day that is locked when it is paid, a figure a
person changed before it moved to another line, another month.

Through the real services, as the pages save.
"""
from datetime import date, timedelta

import pytest

from api.Modules.StoreBook.Services import (
    find_entry, get_cents, get_or_create_entry, set_lock, update_entry,
)
from api.Modules.StoreBook.Services.cash_purchases import LINE
from tests._app import db, db_session
from tests.Modules.RetailPL.test_retail_pl import (
    D, NOV, _change, _day, _pl, _store, _typed, _why,
)

OCT = date(2026, 10, 1), date(2026, 10, 31)
NEXT = D + timedelta(days=1)
_number = iter(range(1, 10_000))


def _good(cents):
    return {"description": "Goods", "quantity": 1, "unit_cost": cents / 100}


def _own(cents):
    return {**_good(cents), "description": "Bags", "store_use": True}


def _drawer(on=D):
    return {"status": "paid", "paid_how": "cash", "paid_from_register": True,
            "paid_on": on}


CHECK = {"status": "paid", "paid_how": "check", "check_number": "7",
         "paid_from_register": False, "paid_on": D}


def _paper(sid, *lines, on=D, verify=True, **paid):
    from api.Modules.Catalog.Models import Vendor
    from api.Modules.Catalog.Services.invoices import create_invoice
    vendor = db.session.query(Vendor).filter_by(store_id=sid).first()
    if vendor is None:
        vendor = Vendor(store_id=sid, name="Frio")
        db.session.add(vendor)
        db.session.flush()
    n = str(next(_number))
    saved = create_invoice(db.session, sid, {
        "vendor_id": vendor.id, "invoice_number": n, "invoice_date": on,
        "lines": list(lines), "verify": verify, "another_paper": True,
        **(paid or {"status": "open"}),
    }, created_by=None)
    db.session.commit()
    return saved.invoice.id


def _save(sid, number, **fields):
    from api.Modules.Catalog.Services.invoices import update_invoice
    update_invoice(db.session, sid, number, {"another_paper": True, **fields})
    db.session.commit()


def _delete(sid, number):
    from api.Modules.Catalog.Services.invoices import delete_invoice
    delete_invoice(db.session, sid, number)
    db.session.commit()


def _lock(sid, day=D, on=True):
    set_lock(db.session, get_or_create_entry(db.session, sid, day),
             locked=on, user_id=None)
    db.session.commit()


def _box(sid, day=D):
    entry = find_entry(db.session, sid, day)
    return get_cents(entry, LINE) if entry is not None else 0


def _halves(sid, start=NOV[0], end=NOV[1]):
    pl = _pl(sid, start, end)
    return pl.cost_cents, pl.expenses_cents


# ── A figure a person changed ──────────────────────────────
# What the invoice was when the figure was given, the line and the
# figure, what happens to it, and (cost of goods, expenses) after. A
# second invoice of 50.00 stays as it is.

MOVES = {
    "paid from the register since": (
        [_good(10_000)], {}, "invoices", 16_000, _drawer(), (16_000, 0)),
    "it was a check after all": (
        [_good(10_000)], _drawer(), LINE, 16_000, CHECK, (16_000, 0)),
    "with bags, paid from the register since": (
        [_good(10_000), _own(2_000)], {}, "invoices", 16_000, _drawer(),
        (16_000, 2_000)),
    "goods marked for store use": (
        [_good(10_000), _good(2_000)], {}, "invoices", 18_000,
        {"lines": [_good(10_000), _own(2_000)]}, (16_000, 2_000)),
    "bags added to it, new money": (
        [_good(10_000)], {}, "invoices", 16_000,
        {"lines": [_good(10_000), _own(2_000)]}, (16_000, 2_000)),
    "its total corrected": (
        [_good(10_000)], {}, "invoices", 16_000,
        {"lines": [_good(9_000)]}, (16_000, 0)),
    "paid by check, still the same line": (
        [_good(10_000)], {}, "invoices", 16_000, CHECK, (16_000, 0)),
}


@pytest.mark.parametrize("case", MOVES)
def test_money_that_leaves_a_changed_figure_comes_off_it_once(case):
    lines, paid, key, figure, then, right = MOVES[case]
    with db_session():
        sid = _store("once")
        number = _paper(sid, *lines, **paid)
        _paper(sid, _good(5_000), **paid)
        _change(sid, key, figure)
        _save(sid, number, verify=True, **then)
        assert _halves(sid) == right
        # The same figure said again is what counts from now on.
        _change(sid, key, figure)
        assert next(
            x.amount_cents for x in _pl(sid).cost if x.key == key) == figure


def test_a_mark_taken_off_leaves_the_changed_store_use():
    with db_session():
        sid = _store("once-unmarked")
        number = _paper(sid, _good(10_000), _own(2_000))
        _paper(sid, _own(1_000))
        _change(sid, "store_use", 3_500)
        _save(sid, number, lines=[_good(10_000), _good(2_000)], verify=True)
        assert _halves(sid) == (12_000, 1_500)


NEW_MONEY = {
    "an old paper paid from the register": (
        {"verify": False}, LINE, _drawer(D + timedelta(days=2))),
    "a register paper that was a check": (_drawer(), "invoices", CHECK),
    "a paper of October dated in November": (
        {"on": date(2026, 10, 30)}, "invoices", {"invoice_date": D}),
    "a paper verified now": ({"verify": False}, "invoices", {}),
}


@pytest.mark.parametrize("case", NEW_MONEY)
def test_money_that_was_never_in_a_changed_figure_takes_nothing_off_it(case):
    """130.00 was said beside a paper of 100.00; the one of 40.00 and
    20.00 of bags was there, but not on that line."""
    was, key, then = NEW_MONEY[case]
    with db_session():
        sid = _store("never-in-it")
        _paper(sid, _good(10_000), **(_drawer() if key == LINE else {}))
        number = _paper(sid, _good(4_000), _own(2_000), **was)
        _change(sid, key, 13_000)
        _save(sid, number, verify=True, **then)
        pl = _pl(sid)
        goods = {x.key: x.amount_cents for x in pl.cost}
    assert (goods[key], pl.expenses_cents) == (13_000, 2_000)


def test_the_whole_line_gone_its_figure_is_named():
    with db_session():
        sid = _store("once-all")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 16_000)
        _save(sid, number, **_drawer())
        pl = _pl(sid)
    assert pl.cost_cents == 10_000
    assert _why(pl)[("invoices", "changed")] == 16_000


def test_paid_in_another_month_it_leaves_the_changed_one():
    """October's figure was given with both papers in it; one is paid
    from the register on the 2nd of November."""
    with db_session():
        sid = _store("once-months")
        one = _paper(sid, _good(10_000), on=date(2026, 10, 30))
        _paper(sid, _good(5_000), on=date(2026, 10, 20))
        _change(sid, "invoices", 16_000, OCT[0])
        assert _halves(sid, OCT[0], NOV[1]) == (16_000, 0)
        _save(sid, one, **_drawer(date(2026, 11, 2)))
        assert _halves(sid, *OCT) == (6_000, 0)
        assert _halves(sid) == (10_000, 0)
        assert _halves(sid, OCT[0], NOV[1]) == (16_000, 0)


def test_a_credit_that_leaves_a_changed_figure_gives_its_minus_back():
    from tests.Modules.RetailPL.test_store_use import _good as good, _invoice
    with db_session():
        sid = _store("once-credit")
        _invoice(sid, good(15_000))
        credit = _invoice(sid, good(2_000, True))
        _change(sid, "invoices", 13_500)
        _save(sid, credit.id, **_drawer())
        pl = _pl(sid)
    assert {x.key: x.amount_cents for x in pl.cost} == {
        "invoices": 15_500, LINE: -2_000}


def test_a_deleted_paper_and_an_undone_payment_leave_the_figure_alone():
    """A figure somebody said counts whatever happens to the papers
    behind it, as long as their money is on no other line."""
    with db_session():
        sid = _store("once-gone")
        one, _two = _paper(sid, _good(10_000)), _paper(sid, _good(5_000))
        _change(sid, "invoices", 16_000)
        _save(sid, one, **_drawer())
        assert _halves(sid) == (16_000, 0)
        _save(sid, one, status="open", paid_from_register=False)
        assert _halves(sid) == (16_000, 0)
        _delete(sid, one)
        assert _halves(sid) == (16_000, 0)


def test_a_bill_typed_by_hand_and_a_paper_that_left_both_come_off():
    """The two ways money leaves a figure do not hide each other."""
    from api.Modules.RetailPL.Models import RetailPLFigure
    with db_session():
        sid = _store("once-both")
        one, _two = _paper(sid, _good(10_000)), _paper(sid, _good(5_000))
        _change(sid, "invoices", 16_000)
        row = db.session.query(RetailPLFigure).filter_by(store_id=sid).one()
        assert row.invoices_then == {
            str(one): [10_000, 0], str(_two): [5_000, 0]}
        # A figure from before this has none: it stays as it was said.
        row.invoices_then = None
        db.session.commit()
        _save(sid, one, **_drawer())
        assert _halves(sid) == (26_000, 0)
        # Only the lines invoices are on keep any.
        _typed(sid, "pl_money_order_rent", 20_000)
        _day(sid, NEXT, taxable_sales=100_000)
        _change(sid, "taxable_sales", 90_000)
        assert db.session.query(RetailPLFigure).filter_by(
            store_id=sid, key="taxable_sales").one().invoices_then is None


# ── A day that is locked ───────────────────────────────────


@pytest.mark.parametrize("counted", [False, True])
def test_paid_from_the_register_on_a_day_already_locked(counted):
    """The evening is closed, the papers are entered in the morning: the
    sheet stays, the statement counts the invoice and names the day. With
    the cash counted the day was 100.00 short of it: no loss now."""
    with db_session():
        sid = _store("locked")
        entry = _day(sid, taxable_sales=100_000)
        if counted:
            update_entry(db.session, entry, {"closing_cash": 90_000})
            db.session.commit()
        number = _paper(sid, _good(10_000))
        _lock(sid)
        _save(sid, number, **_drawer())
        pl = _pl(sid)
        assert _box(sid) == 0
        assert (pl.cost_cents, pl.net_profit_cents) == (10_000, 90_000)
        assert pl.cash_over_short_cents == 0
        assert [(d.day, d.amount_cents) for d in pl.checks.cash_days_differ] == [
            (D, 10_000)]
        # Unlocked, the sheet says the same and there is nothing to name.
        _lock(sid, on=False)
        after = _pl(sid)
        assert _box(sid) == 10_000
    assert (after.cost_cents, after.net_profit_cents) == (10_000, 90_000)
    assert after.checks.cash_days_differ == []


@pytest.mark.parametrize("then, box", [
    (CHECK, (10_000, 0)), (_drawer(NEXT), (10_000, 10_000)),
])
def test_a_day_locked_with_an_invoice_that_left_it(then, box):
    """The sheet still says 100.00; the money is counted where the
    invoice is now, not twice."""
    with db_session():
        sid = _store("locked-left")
        _day(sid, taxable_sales=100_000)
        number = _paper(sid, _good(10_000), **_drawer())
        _lock(sid)
        _save(sid, number, **then)
        pl = _pl(sid)
        assert (_box(sid), _box(sid, NEXT)) == box
    assert (pl.cost_cents, pl.net_profit_cents) == (10_000, 90_000)
    assert [(d.day, d.amount_cents) for d in pl.checks.cash_days_differ] == [
        (D, -10_000)]


def test_a_number_typed_on_a_locked_day_is_the_days():
    with db_session():
        sid = _store("locked-typed")
        entry = _day(sid, taxable_sales=100_000)
        update_entry(db.session, entry, {LINE: 7_000})
        db.session.commit()
        _lock(sid)
        _paper(sid, _good(10_000), _own(500), **_drawer())
        pl = _pl(sid)
    assert (pl.cost_cents, pl.expenses_cents) == (7_000, 0)
    assert pl.checks.cash_days_differ == []


def test_an_invoice_from_before_the_box_followed_is_counted_once():
    """Its day has no sheet, or one the invoice never reached."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        sid = _store("older")
        _paper(sid, _good(10_000), _own(2_000), **_drawer())
        _paper(sid, _good(3_000), **_drawer(NEXT))
        db.session.query(StoreDailyEntry).filter_by(
            store_id=sid, entry_date=NEXT).delete()
        db.session.query(StoreDailyEntry).filter_by(store_id=sid).update(
            {"paid_out_purchases_cents": 0})
        db.session.commit()
        pl = _pl(sid)
        a, b = _halves(sid, NOV[0], D), _halves(sid, NEXT, NOV[1])
    assert (pl.cost_cents, pl.expenses_cents) == (13_000, 2_000)
    assert (a[0] + b[0], a[1] + b[1]) == (13_000, 2_000)
    assert [(d.day, d.amount_cents) for d in pl.checks.cash_days_differ] == [
        (D, 12_000), (NEXT, 3_000)]


def test_a_line_switched_off_is_the_stores_own_word():
    """Off with nothing on the day: the store pays vendors on a line of
    its own. A day that holds the money goes on with it, locked too."""
    from api.Modules.StoreBook.Services.lines import update_line
    with db_session():
        sid = _store("line-off")
        number = _paper(sid, _good(10_000), **_drawer())
        _lock(sid)
        update_line(db.session, sid, LINE, hidden=True, user_id=None)
        db.session.commit()
        _paper(sid, _good(3_000), **_drawer(NEXT))
        assert _halves(sid) == (10_000, 0)
        _save(sid, number, **CHECK)
        assert _halves(sid) == (10_000, 0)
        assert _pl(sid).days_in_book == 0


def test_an_invoice_alone_is_no_day_in_the_book():
    with db_session():
        sid = _store("days")
        _paper(sid, _good(10_000), **_drawer())
        assert _pl(sid).days_in_book == 0
        _day(sid, NEXT, taxable_sales=100)
        assert _pl(sid).days_in_book == 1
        update_entry(
            db.session, find_entry(db.session, sid, D), {LINE: 9_000})
        db.session.commit()
        assert _pl(sid).days_in_book == 2


def test_a_day_whose_cash_comes_to_nothing_still_has_its_bags():
    """120.00 paid out, 120.00 of goods given back the same day; and bags
    given back on a day the register rang more."""
    from tests.Modules.RetailPL.test_store_use import (
        _good as good, _invoice, _own as own,
    )
    with db_session():
        sid = _store("nothing")
        _invoice(sid, good(10_000), own(2_000), register=True)
        _invoice(sid, good(12_000, True), register=True)
        assert _halves(sid) == (-2_000, 2_000)
        _day(sid, NEXT, paid_out_purchases=20_000)
        _invoice(sid, good(5_000), own(1_000, True), register=True, on=NEXT)
        assert _halves(sid, NEXT, NEXT) == (21_000, -1_000)
        # The line off and the day empty: nothing of it is anywhere.
        from api.Modules.StoreBook.Services.lines import update_line
        other = _store("nothing-off")
        update_line(db.session, other, LINE, hidden=True, user_id=None)
        db.session.commit()
        _invoice(other, good(10_000), own(2_000), register=True)
        _invoice(other, good(12_000, True), register=True)
        pl = _pl(other)
        assert (pl.cost, pl.expenses) == ([], [])
