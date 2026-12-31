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
    D, NOV, _change, _day, _pl, _store, _why,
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
# It is never more than what its line comes to by itself now, and what
# the person had put on top of that. What the invoice was when the figure was given, the line and the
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
        {"lines": [_good(9_000)]}, (15_000, 0)),
    "its goods corrected, its bags as they were": (
        [_good(10_000), _own(2_000)], {}, "invoices", 16_000,
        {"lines": [_good(9_000), _own(2_000)]}, (15_000, 2_000)),
    "it was a credit and bags, not goods": (
        [_good(10_000)], {}, "invoices", 16_000,
        {"lines": [{**_good(5_000), "is_return": True}, _own(15_000)]},
        (1_000, 15_000)),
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


@pytest.mark.parametrize("figure,right", [(8_000, 8_000), (12_000, 12_000)])
def test_the_figure_first_and_the_invoice_after(figure, right):
    """The paper of 100.00 is wrong. The person changes the figure to
    what it is, and corrects the paper later: the figure is still right,
    and less than the paper stays less while nobody corrects it."""
    with db_session():
        sid = _store("once-corrected")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", figure)
        assert _halves(sid) == (figure, 0)
        _save(sid, number, lines=[_good(figure)], verify=True)
        assert _halves(sid) == (right, 0)


def test_a_figure_made_less_is_never_more_than_its_line():
    """60.00 was said for papers of 100.00 and 50.00; the 100.00 leaves,
    and the line has 50.00."""
    with db_session():
        sid = _store("once-less")
        number = _paper(sid, _good(10_000))
        _paper(sid, _good(5_000))
        _change(sid, "invoices", 6_000)
        _save(sid, number, **_drawer())
        assert _cost(sid) == {LINE: 10_000, "invoices": 5_000}


def test_nothing_said_stays_nothing():
    """0.00 was said: a paper that leaves takes nothing off it."""
    with db_session():
        sid = _store("once-zero")
        number = _paper(sid, _good(10_000))
        _paper(sid, _good(5_000))
        _change(sid, "invoices", 0)
        _save(sid, number, **_drawer())
        assert {x.key: x.amount_cents for x in _pl(sid).cost} == {
            LINE: 10_000, "invoices": 0}


def _cost(sid):
    return {x.key: x.amount_cents for x in _pl(sid).cost}


def test_on_a_day_whose_box_says_less_it_is_on_that_line_only():
    """Paid from the register on a day whose box says 40.00: 40.00 of the
    invoice counts there, and none of it here. The 60.00 put on top
    stays."""
    with db_session():
        sid = _store("once-part")
        _day(sid, paid_out_purchases=4_000)
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 16_000)
        _save(sid, number, **_drawer())
        assert _cost(sid) == {LINE: 4_000, "invoices": 6_000}


def _rang(sid, cents, day=D):
    from api.Modules.StoreBook.Services import apply_import
    apply_import(
        db.session, get_or_create_entry(db.session, sid, day), {LINE: cents},
        source="passport")
    db.session.commit()


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("was", ["not entered yet", "not paid yet"])
def test_a_days_cash_that_turns_out_to_be_bags_leaves_the_figure(typed, was):
    """200.00 left the register and 250.00 was said for the month. The
    invoice comes later, 100.00 of goods and 100.00 for store use: the
    same 200.00, so the statement still says 250.00."""
    with db_session():
        sid = _store("once-bags")
        lines = [_good(10_000), _own(10_000)]
        number = _paper(sid, *lines) if was == "not paid yet" else None
        if typed:
            _day(sid, paid_out_purchases=20_000)
        else:
            _rang(sid, 20_000)
        _change(sid, LINE, 25_000)
        if number:
            _save(sid, number, **_drawer())
        else:
            _paper(sid, *lines, **_drawer())
        assert _halves(sid) == (15_000, 10_000)


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("then", [CHECK, _drawer(date(2026, 12, 2))])
def test_a_day_whose_cash_stays_keeps_the_figure(typed, then):
    """The register paid 100.00 out, whoever got it. The invoice beside
    it was a check, or December's: 120.00 stays, and it counts there."""
    with db_session():
        sid = _store("once-stays")
        number = _paper(sid, _good(10_000), **_drawer())
        if typed:
            update_entry(db.session, get_or_create_entry(
                db.session, sid, D), {LINE: 9_000})
            db.session.commit()
        else:
            _rang(sid, 10_000)
        _change(sid, LINE, 12_000)
        _save(sid, number, **then)
        assert _halves(sid, NOV[0], date(2026, 12, 31)) == (22_000, 0)


def test_what_the_register_did_not_pay_leaves_with_the_invoice():
    """The register rang 60.00 of a day of 100.00: 40.00 leaves."""
    with db_session():
        sid = _store("once-rang-less")
        _rang(sid, 6_000)
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, 12_000)
        _save(sid, number, **CHECK)
        assert _cost(sid) == {LINE: 8_000, "invoices": 10_000}


def test_whatever_happens_next_it_is_the_line_and_what_was_put_on_top():
    """One month, one thing after the other. 20.00 was put on top."""
    with db_session():
        sid = _store("once-story")
        said = 12_000
        # December's: SQLite would give the number of a deleted one to
        # the next (Postgres never does).
        _paper(sid, _good(1_000), on=date(2026, 12, 2))
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, said)
        # Paid the next day, 30.00 of it bags.
        _save(sid, number, lines=[_good(7_000), _own(3_000)], **_drawer(NEXT))
        assert _halves(sid) == (9_000, 3_000)
        # The register rang 10.00 on the first day.
        _rang(sid, 1_000)
        assert _halves(sid) == (10_000, 3_000)
        # The bags were not there at all; then it was a check.
        _save(sid, number, lines=[_good(7_000)])
        assert _halves(sid) == (10_000, 0)
        _save(sid, number, verify=True, **CHECK)
        assert _cost(sid) == {LINE: 3_000, "invoices": 7_000}
        # Another one of the register's cash, with a credit: the line has
        # 95.00 again, and the figure is what was said at most.
        _paper(sid, _good(11_000), **_drawer(NEXT))
        assert _cost(sid)[LINE] == said
        _paper(sid, {**_good(2_500), "is_return": True}, **_drawer(NEXT))
        assert _cost(sid)[LINE] == 11_500
        # Deleted and entered again, it is as before.
        _delete(sid, number)
        assert _halves(sid) == (11_500, 0)
        _paper(sid, _good(7_000), **CHECK)
        assert _cost(sid) == {LINE: 11_500, "invoices": 7_000}


def test_the_register_paid_it_and_the_paper_says_so_later():
    """The register rang 100.00 on two days, and 220.00 was said. Only
    then the paper of the second is entered, dated the first day, moved
    to the second and 20.00 of it marked: 20.00 leaves, once."""
    with db_session():
        sid = _store("once-both-rang")
        _rang(sid, 10_000)
        _rang(sid, 10_000, NEXT)
        _change(sid, LINE, 22_000)
        number = _paper(sid, _good(10_000), **_drawer())
        _save(sid, number, **_drawer(NEXT))
        assert _halves(sid) == (22_000, 0)
        _save(sid, number, lines=[_good(8_000), _own(2_000)])
        assert _halves(sid) == (20_000, 2_000)


def test_a_changed_store_use_is_never_more_than_its_line_either():
    """The register paid 100.00: 60.00 of goods and 40.00 of bags, and
    50.00 was said for the bags. 20.00 more marked is new to that line,
    and leaves the goods; 30.00 fewer leaves it, and is goods."""
    with db_session():
        sid = _store("once-bags-said")
        _rang(sid, 10_000)
        number = _paper(sid, _good(6_000), _own(4_000), **_drawer())
        _change(sid, "store_use", 5_000)
        _save(sid, number, lines=[_good(4_000), _own(6_000)])
        assert _halves(sid) == (4_000, 5_000)
        _save(sid, number, lines=[_good(9_000), _own(1_000)])
        assert _halves(sid) == (9_000, 2_000)


def test_paid_on_another_day_it_is_on_the_line_still():
    """On its new day a line of it is marked for store use too: that much
    leaves, once."""
    with db_session():
        sid = _store("once-other-day")
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, 12_000)
        _save(sid, number, **_drawer(NEXT))
        assert _halves(sid) == (12_000, 0)
        _save(sid, number, lines=[_good(7_000), _own(3_000)])
        assert _halves(sid) == (9_000, 3_000)


def test_a_line_a_person_changed_takes_nothing_new():
    """Both lines were changed: 160.00 and 50.00. The 100.00 paid from
    the register is Cash purchases now, and what those come to is what
    the person said, 50.00, until they say otherwise."""
    with db_session():
        sid = _store("once-two")
        number = _paper(sid, _good(10_000))
        _paper(sid, _good(5_000))
        _paper(sid, _good(4_000), **_drawer())
        _change(sid, "invoices", 16_000)
        _change(sid, LINE, 5_000)
        _save(sid, number, **_drawer())
        assert _cost(sid) == {LINE: 5_000, "invoices": 6_000}
        line = next(x for x in _pl(sid).cost if x.key == LINE)
        assert line.auto_cents == 14_000        # beside it on the page
        _change(sid, LINE, None)
        assert _cost(sid) == {LINE: 14_000, "invoices": 6_000}


def test_the_last_invoice_gone_the_rest_of_the_figure_stays():
    """The same with one invoice as with two: 60.00 more was said than
    the paper had. It can be changed and taken back like any other."""
    with db_session():
        sid = _store("once-all")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 16_000)
        _save(sid, number, **_drawer())
        pl = _pl(sid)
        assert _cost(sid) == {LINE: 10_000, "invoices": 6_000}
        line = next(x for x in pl.cost if x.key == "invoices")
        assert (line.auto_cents, line.source, pl.left_out[0].reason) == (
            0, "invoices", "paid_from_register")
        _change(sid, "invoices", 7_000)
        assert _cost(sid) == {LINE: 10_000, "invoices": 7_000}
        _change(sid, "invoices", None)
        assert _cost(sid) == {LINE: 10_000}
        with pytest.raises(LookupError):
            _change(sid, "invoices", 7_000)


def test_the_only_invoice_deleted_what_was_put_on_top_stays():
    with db_session():
        sid = _store("once-only")
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, 12_000)
        _delete(sid, number)
        line = next(x for x in _pl(sid).cost if x.key == LINE)
        assert (line.amount_cents, line.auto_cents) == (2_000, 0)
        assert (line.name, line.source) == ("Cash purchases", "book")


def test_what_was_put_on_top_of_store_use_stays_an_expense():
    """30.00 of bags, 50.00 said, and the bags were not there."""
    with db_session():
        sid = _store("once-bags-gone")
        number = _paper(sid, _good(10_000), _own(3_000))
        _change(sid, "store_use", 5_000)
        _save(sid, number, lines=[_good(10_000)], verify=True)
        pl = _pl(sid)
    assert [(x.key, x.amount_cents) for x in pl.cost] == [("invoices", 10_000)]
    assert [(x.key, x.amount_cents) for x in pl.expenses] == [
        ("store_use", 2_000)]


@pytest.mark.parametrize("typed,cash,bags", [
    (4_000, 6_000, -2_000), (8_000, 10_000, -2_000), (12_000, 14_000, -2_000),
])
def test_bags_sent_back_on_a_day_somebody_typed(typed, cash, bags):
    """100.00 of goods and 20.00 of bags sent back: 80.00 from the
    register. The day comes to what was typed, on both lines together."""
    with db_session():
        sid = _store("once-bags-back")
        _day(sid, paid_out_purchases=typed)
        _paper(sid, _good(10_000), {**_own(2_000), "is_return": True},
               **_drawer())
        assert _halves(sid) == (cash, bags)


def test_register_cash_with_no_paid_day_kept_is_on_the_invoices_day():
    """As old ones are: for the Daily book, and for its bags here."""
    from api.Modules.Catalog.Models import PurchaseInvoice
    with db_session():
        sid = _store("once-no-day")
        number = _paper(sid, _good(10_000), _own(2_000), **_drawer())
        db.session.query(PurchaseInvoice).filter_by(id=number).update(
            {"paid_on": None})
        db.session.commit()
        assert _halves(sid) == (10_000, 2_000)


def test_how_many_invoices_a_line_says():
    """Each line counts the invoices that have money on it."""
    with db_session():
        sid = _store("once-count")
        _paper(sid, _good(10_000))
        _paper(sid, _good(5_000), _own(700))
        _paper(sid, _own(300))
        _paper(sid, _good(2_000), _own(100), **_drawer())
        _paper(sid, _good(2_000), **_drawer())
        pl = _pl(sid)
    assert {x.key: x.count for x in [*pl.cost, *pl.expenses]} == {
        "invoices": 2, "store_use": 3, LINE: 0}


def test_a_figure_from_before_does_not_hide_that_its_line_is_less():
    """Nobody noted what an old one stood on. It was 50.00 below zero for
    a credit; what was said stays, whatever comes."""
    from api.Modules.RetailPL.Models import RetailPLFigure
    with db_session():
        sid = _store("once-old-minus")
        _paper(sid, {**_good(3_000), "is_return": True})
        _change(sid, "invoices", 5_000)
        assert _cost(sid) == {"invoices": 5_000}
        db.session.query(RetailPLFigure).filter_by(store_id=sid).update(
            {"auto_then_cents": None})
        db.session.commit()
        assert _cost(sid) == {"invoices": 5_000}


def test_the_whole_figure_gone_it_is_named():
    with db_session():
        sid = _store("once-named")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 10_000)
        _save(sid, number, **_drawer())
        pl = _pl(sid)
    assert pl.cost_cents == 10_000
    assert _why(pl)[("invoices", "changed")] == 10_000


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


def test_a_figure_from_before_is_named_when_its_line_is_empty():
    """Nobody knows what its line came to then: with the line empty it
    counts nowhere, as until now, and with money on it as it was said."""
    from api.Modules.RetailPL.Models import RetailPLFigure
    with db_session():
        sid = _store("once-old")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 16_000)
        db.session.query(RetailPLFigure).filter_by(store_id=sid).update(
            {"auto_then_cents": None})
        db.session.commit()
        other = _paper(sid, _good(1_000))
        _save(sid, number, **_drawer())
        assert _cost(sid) == {LINE: 10_000, "invoices": 16_000}
        _delete(sid, other)
        pl = _pl(sid)
    assert pl.cost_cents == 10_000
    assert _why(pl)[("invoices", "changed")] == 16_000


def test_register_cash_of_another_month_leaves_the_changed_one():
    """It was the 2nd of December that the register paid it."""
    with db_session():
        sid = _store("once-december")
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, 12_000)
        _save(sid, number, **_drawer(date(2026, 12, 2)))
        assert _halves(sid) == (2_000, 0)
        assert _halves(sid, NOV[0], date(2026, 12, 31)) == (12_000, 0)


@pytest.mark.parametrize("day", [date(2026, 11, 2), date(2026, 9, 30)])
def test_given_a_date_in_another_month_it_leaves_the_changed_one(day):
    """The same line, the month before or after."""
    with db_session():
        sid = _store("once-dated")
        one = _paper(sid, _good(10_000), on=date(2026, 10, 30))
        _paper(sid, _good(5_000), on=date(2026, 10, 20))
        _change(sid, "invoices", 16_000, OCT[0])
        _save(sid, one, invoice_date=day, verify=True)
        assert _halves(sid, *OCT) == (6_000, 0)
        assert _halves(sid, date(2026, 9, 1), NOV[1]) == (16_000, 0)


def test_a_credit_that_leaves_is_more_on_the_line_and_the_figure_stays():
    """Like a new invoice: the figure is what was said, and the amount
    beside it says what the line comes to."""
    with db_session():
        sid = _store("once-credit")
        _paper(sid, _good(15_000))
        credit = _paper(sid, {**_good(2_000), "is_return": True})
        _change(sid, "invoices", 13_500)
        _save(sid, credit, **_drawer())
        assert _cost(sid) == {"invoices": 13_500, LINE: -2_000}
        line = next(x for x in _pl(sid).cost if x.key == "invoices")
        assert line.auto_cents == 15_000


def test_what_was_put_on_top_is_the_persons_to_take_back():
    """Known and left so: 20.00 put on top is in the corrected invoice
    too, and the page shows that by itself the line has nothing."""
    with db_session():
        sid = _store("once-on-top")
        number = _paper(sid, _good(10_000))
        _change(sid, "invoices", 12_000)
        _save(sid, number, lines=[_good(12_000)], verify=True)
        assert _halves(sid) == (12_000, 0)
        _save(sid, number, **_drawer())
        assert _cost(sid) == {LINE: 12_000, "invoices": 2_000}
        line = next(x for x in _pl(sid).cost if x.key == "invoices")
        assert line.auto_cents == 0
        _change(sid, "invoices", None)
        assert _cost(sid) == {LINE: 12_000}


def test_a_month_of_credits_with_a_figure_below_zero():
    """What was said stays; with the line empty it is named."""
    with db_session():
        sid = _store("once-minus")
        credit = _paper(sid, {**_good(3_000), "is_return": True})
        _change(sid, "invoices", -5_000)
        _paper(sid, _good(1_000))
        assert _cost(sid) == {"invoices": -5_000}
        _save(sid, credit, lines=[{**_good(1_000), "is_return": True}],
              verify=True)
        pl = _pl(sid)
    assert pl.cost_cents == 0
    assert _why(pl)[("invoices", "changed")] == -5_000


def test_an_undone_payment_and_a_deleted_paper():
    """160.00 was said for 150.00: with the payment undone it is that
    again; with the paper of 100.00 deleted its 100.00 is gone."""
    with db_session():
        sid = _store("once-gone")
        one, _two = _paper(sid, _good(10_000)), _paper(sid, _good(5_000))
        _change(sid, "invoices", 16_000)
        _save(sid, one, **_drawer())
        assert _halves(sid) == (16_000, 0)
        _save(sid, one, status="open", paid_from_register=False)
        assert _halves(sid) == (16_000, 0)
        _delete(sid, one)
        assert _halves(sid) == (6_000, 0)


def test_what_a_changed_line_came_to_is_kept():
    """Of the lines invoices are on alone, and of the whole month."""
    from api.Modules.RetailPL.Models import RetailPLFigure
    with db_session():
        sid = _store("once-kept")
        _paper(sid, _good(10_000), _own(500))
        _day(sid, NEXT, taxable_sales=100_000, paid_out_purchases=700)
        for key in ("invoices", "store_use", LINE, "taxable_sales"):
            _change(sid, key, 90_000)
        assert {
            row.key: row.auto_then_cents
            for row in db.session.query(RetailPLFigure).filter_by(store_id=sid)
        } == {"invoices": 10_000, "store_use": 500, LINE: 700,
              "taxable_sales": None}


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


def test_a_changed_figure_knows_what_a_locked_day_comes_to():
    """The locked sheet says 0.00 and its invoice 100.00. Said as 120.00
    with that in it, the figure loses it when it was a check."""
    with db_session():
        sid = _store("locked-changed")
        _day(sid, taxable_sales=100_000)
        _lock(sid)
        number = _paper(sid, _good(10_000), **_drawer())
        _change(sid, LINE, 12_000)
        _save(sid, number, **CHECK)
        assert _box(sid) == 0
        assert _cost(sid) == {LINE: 2_000, "invoices": 10_000}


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
        # The same on a day the store kept.
        _day(sid, NEXT, taxable_sales=50_000)
        assert _halves(sid) == (10_000, 0)
        assert _pl(sid).checks.cash_days_differ == []
        _save(sid, number, **CHECK)
        assert _halves(sid) == (10_000, 0)
        assert _pl(sid).days_in_book == 1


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


def test_what_the_register_paid_out_is_a_day_in_the_book():
    """Its day close is there, with nothing but that on it; a larger
    invoice beside it changes nothing of that."""
    from api.Modules.StoreBook.Services import apply_import
    with db_session():
        sid = _store("days-rung")
        entry = get_or_create_entry(db.session, sid, D)
        apply_import(
            db.session, entry, {LINE: 5_000, "cards": 0}, source="passport")
        db.session.commit()
        assert (_pl(sid).days_in_book, _pl(sid).cost_cents) == (1, 5_000)
        _paper(sid, _good(9_000), **_drawer())
        assert (_pl(sid).days_in_book, _pl(sid).cost_cents) == (1, 9_000)


def test_the_registers_other_lines_are_not_its_paid_out():
    from api.Modules.StoreBook.Services import apply_import
    with db_session():
        sid = _store("other-lines")
        entry = get_or_create_entry(db.session, sid, D)
        apply_import(db.session, entry, {
            "taxable_sales": 90_000, LINE: 5_000, "cards": 70_000,
        }, source="passport")
        db.session.commit()
        pl = _pl(sid)
    assert (pl.cost_cents, pl.checks.cash_days_differ) == (5_000, [])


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
        _day(other, taxable_sales=1_000)
        pl = _pl(other)
        assert (pl.cost, pl.expenses) == ([], [])


def test_an_invoice_saved_while_the_page_is_read_is_not_here_yet(monkeypatch):
    """The days are read first, the sheets and the invoices after them. A
    day saved in between is on the next reading; the page still opens."""
    from api.Modules.RetailPL import Services as pl_services
    with db_session():
        sid = _store("meanwhile")
        _day(sid, taxable_sales=100_000)
        _paper(sid, _good(1_000), **_drawer())
        _day(sid, NEXT, taxable_sales=50_000)
        _paper(sid, _good(3_000), **_drawer(NEXT))
        real = pl_services.cash_days

        def before_it_was_saved(*args):
            days = real(*args)
            del days[NEXT]
            return days

        monkeypatch.setattr(pl_services, "cash_days", before_it_was_saved)
        pl = pl_services.automatic_pl(db.session, sid, *NOV)
    assert (sum(x.amount_cents for x in pl.sales), pl.cost_cents) == (100_000, 1_000)
