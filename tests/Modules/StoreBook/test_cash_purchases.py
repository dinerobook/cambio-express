"""The Daily book's Cash purchases (owner, 2026-12-29): vendors paid
from the register's cash. The register's paid out and the vendor's
invoice are the same money, so the larger figure is in the box and never
the two together; a number a person typed stays.

Every case is a row of ``api/Modules/StoreBook/SCENARIOS.md``, "Cash
purchases: every case".
"""
from datetime import timedelta

import pytest
from sqlalchemy import event

from api.Modules.StoreBook.Services.cash_purchases import LINE, larger
from api.Modules.StoreBook.Services.register_day import REGISTER_DAY_FLAG
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, make_employee_client
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _seed_reports, _setup_departments,
)

ISO = DAY.isoformat()
NEXT = (DAY + timedelta(days=1)).isoformat()
BEFORE = (DAY - timedelta(days=1)).isoformat()
RUNG = 20_000       # what the register's day close says it paid out
_number = iter(range(1, 10_000))


class Book:
    """One store's Daily book and its invoices, over the real routes."""

    def __init__(self, client, store_id):
        self.client, self.store_id = client, store_id
        self.h = {"Authorization": f"Bearer {login_admin(client, store_id)}"}
        self.vendor = self.call(
            "post", "/catalog/vendors", 201, name="Frio")["vendor"]["id"]

    def call(self, method, path, code=200, /, **body):
        kwargs = {"json": body} if method in ("post", "put", "patch") else {}
        got = getattr(self.client, method)(
            f"/api/v2{path}", headers=self.h, **kwargs)
        assert got.status_code == code, got.text
        return got.json()

    def invoice(self, total, day=ISO, *lines, **fields):
        """One paid from the register's cash, unless told otherwise."""
        return self.call("post", "/catalog/invoices", 201, **{
            "vendor_id": self.vendor, "invoice_number": str(next(_number)),
            "invoice_date": day, "paper_total": total, "lines": list(lines),
            "status": "paid", "paid_from_register": True, "paid_on": day,
            "another_paper": True, **fields,
        })["invoice"]

    def change(self, invoice, **fields):
        return self.call(
            "put", f"/catalog/invoices/{invoice['id']}", **fields)["invoice"]

    def pay(self, *invoices, day=ISO, code=200, **fields):
        return self.call("post", "/catalog/invoices/pay", code, **{
            "invoice_ids": [i["id"] for i in invoices], "paid_how": "cash",
            "paid_from_register": True, "paid_on": day, **fields,
        })

    def unpay(self, *invoices):
        return self.call("post", "/catalog/invoices/unpay",
                         invoice_ids=[i["id"] for i in invoices])

    def delete(self, invoice):
        return self.call("delete", f"/catalog/invoices/{invoice['id']}")

    def sheet(self, day=ISO):
        return self.call("get", f"/storebook/{day}")

    def box(self, day=ISO):
        return self.sheet(day)["values"][LINE]

    def type(self, cents, day=ISO):
        return self.call("patch", f"/storebook/{day}", values={LINE: cents})

    def lock(self, on=True, day=ISO):
        return self.call("post", f"/storebook/{day}/lock", locked=on)

    def register(self):
        """The register's day close arrives and the day takes it."""
        with db_session():
            _setup_departments(self.store_id)
            _seed_reports(self.store_id)
            _flag_on(self.store_id)
        return self.take()

    def take(self):
        return self.call("post", f"/storebook/{ISO}/register")

    def rings(self, cents):
        """The register sends its day again, with this paid out."""
        from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
        with db_session():
            db.session.query(Msm).filter_by(
                store_id=self.store_id, summary_code="payouts",
            ).update({"summary_amount_cents": -cents})
            db.session.commit()
        return self.take()

    def use_the_registers(self):
        return self.call("post", f"/storebook/{ISO}/restore", field_key=LINE)

    def switch_line(self, *, off):
        self.call("patch", f"/storebook/lines/{LINE}", hidden=off)


@pytest.mark.parametrize("sheet_first", [True, False])
def test_typed_on_a_field_of_its_name_deleted_since_it_is_not_put_here_too(
    book, sheet_first,
):
    """The store typed its cash purchases on a field of its own. That one
    is deleted and this line switched on: a day it typed them on has them
    there, its invoice is the same money. Every other day takes its own."""
    from api.Modules.RetailPL.Services import retail_pl
    give_admin_boxes(
        book.store_id, "purchases.delete", "custom_fields.update", "custom_fields.delete")
    book.switch_line(off=True)
    lines = book.call("post", "/storebook/lines", name="Cash purchases",
                      column="tenders", category="expense")["lines"]
    mine = next(x["key"] for x in lines if x["custom"])
    if sheet_first:
        book.call("patch", f"/storebook/{ISO}", values={mine: 9_000})
    book.invoice("90.00")
    book.invoice("40.00", NEXT)
    if not sheet_first:
        book.call("patch", f"/storebook/{ISO}", values={mine: 9_000})
    before = book.sheet()["totals"]
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    assert (book.box(), book.box(NEXT)) == (0, 4_000)
    assert book.sheet()["totals"] == before
    # A second invoice of that day, a lock and an unlock: still there once.
    more = book.invoice("10.00")
    book.lock()
    book.lock(False)
    assert (book.box(), book.sheet()["totals"]) == (0, before)
    book.delete(more)
    with db_session():
        pl = retail_pl(db.session, book.store_id, DAY, DAY + timedelta(days=1))
        assert sum(x.amount_cents for x in [*pl.cost, *pl.expenses]) == 13_000


def _typed_on_its_own(book, cents, day=ISO, *, delete=True, back=True):
    """Cash purchases typed on a field of the store's own of that name,
    which is deleted since and the built-in line switched on again."""
    give_admin_boxes(
        book.store_id, "purchases.delete", "custom_fields.update", "custom_fields.delete")
    book.switch_line(off=True)
    lines = book.call("post", "/storebook/lines", name="Cash purchases",
                      column="tenders", category="expense")["lines"]
    mine = next(
        x["key"] for x in lines if x["custom"] and x["name"] == "Cash purchases")
    book.call("patch", f"/storebook/{day}", values={mine: cents})
    if delete:
        book.call("delete", f"/storebook/lines/{mine}")
    if back:
        book.switch_line(off=False)
    return mine


def _on_the_pl(book):
    from api.Modules.RetailPL.Services import retail_pl
    with db_session():
        pl = retail_pl(db.session, book.store_id, DAY, DAY)
        return sum(x.amount_cents for x in [*pl.cost, *pl.expenses])


def _sends_again(book, paid_out, *, cards=0):
    """The register sends its day again; nobody presses anything."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    with db_session():
        db.session.query(Msm).filter_by(
            store_id=book.store_id, summary_code="payouts",
        ).update({"summary_amount_cents": -paid_out})
        db.session.query(Msm).filter_by(
            store_id=book.store_id, summary_sub_code="MOP", summary_sub_code_modifier="3",
        ).update({"summary_amount_cents": Msm.summary_amount_cents + cards})
        db.session.commit()


@pytest.mark.parametrize("feed", [False, True])
def test_emptied_the_invoice_goes_on_the_line_at_once(book, feed):
    if feed:
        book.register()
        book.rings(0)
    mine = _typed_on_its_own(book, 7_000)
    book.invoice("90.00")
    sheet = book.call("patch", f"/storebook/{ISO}", values={mine: None})
    assert (sheet["values"][LINE], sheet["values"][mine]) == (9_000, 0)
    assert sheet["cash_invoices"] == {"cents": 9_000, "count": 1, "line": LINE}
    # And follows them from now on, as if it had always been there.
    book.invoice("10.00")
    assert book.box() == 10_000 and _on_the_pl(book) == 10_000


def test_the_registers_0_used_beside_an_invoice_is_a_0_typed(book):
    """As on the line itself: with an invoice there by itself, the
    register's 0.00 is the person's choice."""
    book.register()
    book.rings(0)
    mine = _typed_on_its_own(book, 7_000)
    book.invoice("90.00")
    sheet = book.call("post", f"/storebook/{ISO}/restore", field_key=mine)
    for sheet in (sheet, book.take()):
        assert (sheet["values"][LINE], sheet["values"][mine]) == (0, 0)
        assert sheet["typed_zeros"] == [LINE] and sheet["cash_invoices"]["line"] == LINE
    assert _on_the_pl(book) == 0


def test_invoices_of_another_amount_show_under_the_deleted_field(book):
    mine = _typed_on_its_own(book, 4_000)
    book.invoice("90.00")
    sheet = book.sheet()
    assert sheet["cash_invoices"] == {"cents": 9_000, "count": 1, "line": mine}
    assert (sheet["values"][LINE], sheet["values"][mine]) == (0, 4_000)
    keys = [f["key"] for c in sheet["layout"] for s in c["sections"] for f in s["fields"]]
    assert mine in keys and LINE not in keys
    assert _on_the_pl(book) == 4_000


@pytest.mark.parametrize("by", ["a person", "itself"])
@pytest.mark.parametrize("rung,again,cards", [
    (0, 9_000, 0), (0, 9_000, 100), (0, 0, 100), (9_000, 9_500, 0), (9_000, 0, 0),
])
def test_a_day_sent_again_does_not_fill_the_line_beside_a_deleted_field(
    book, rung, again, cards, by,
):
    """The register's day comes a second time, with an invoice of the
    same money on it: opened, taken by itself, and with Refresh."""
    from api.Modules.StoreBook.Services.register_day import take_register_days
    book.register()
    book.rings(rung)
    book.switch_line(off=True)
    book.type(None)
    mine = _typed_on_its_own(book, 9_000)
    book.invoice("90.00")
    if by == "a person":
        book.take()
    _sends_again(book, again, cards=cards)
    if by == "a person":
        book.take()
    else:
        with db_session():
            take_register_days(db.session, book.store_id, [DAY])
            db.session.commit()
    for sheet in (book.sheet(), book.take()):
        assert (sheet["values"][LINE], sheet["values"][mine]) == (0, 9_000)
        assert not sheet["register_day"]["pending"]
        assert sheet["originals"].get(mine, 0) == again and LINE not in sheet["originals"]
    assert _on_the_pl(book) == 9_000


def test_a_locked_day_with_a_deleted_field_and_a_later_invoice(book):
    mine = _typed_on_its_own(book, 4_000, delete=False, back=False)
    before = book.lock()
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    book.invoice("90.00")
    for sheet in (book.sheet(), book.lock(False)):
        assert (sheet["values"], sheet["totals"]) == (before["values"], before["totals"])
        assert sheet["cash_invoices"]["line"] == mine
        assert _on_the_pl(book) == 4_000


def test_two_on_together_from_before_are_one_line_once_one_is_deleted(book):
    """Since 2026-12-29 the two are never on together. In a store that
    had both, a cash invoice for a locked day was counted beside the
    money typed on its own field."""
    from api.Modules.StoreBook.Models import StoreBookLine
    give_admin_boxes(
        book.store_id, "purchases.delete", "custom_fields.update", "custom_fields.delete")
    with db_session():
        line = StoreBookLine(
            store_id=book.store_id, name="Cash purchases", column="tenders",
            category="expense", code="CP", source="entry", in_total=True, sort_order=1)
        db.session.add(line)
        db.session.commit()
        mine = f"line:{line.id}"
    book.call("patch", f"/storebook/{ISO}", values={mine: 4_000})
    book.call("patch", f"/storebook/{NEXT}", values={mine: 4_000})
    book.invoice("90.00", NEXT)
    book.lock()
    book.invoice("90.00")
    assert _on_the_pl(book) == 13_000
    book.call("delete", f"/storebook/lines/{mine}")
    assert _on_the_pl(book) == 4_000
    # The next day has money on both: both stay.
    sheet = book.sheet(NEXT)
    assert (sheet["values"][LINE], sheet["values"][mine]) == (9_000, 4_000)
    assert sheet["cash_invoices"]["line"] == LINE


def test_emptied_beside_the_same_money_on_a_deleted_field_it_stays_empty(book):
    """A day held both: the line filled, then switched off, then the money
    typed on a field of the store's own. That one is deleted and the line
    on again; a person empties its box."""
    give_admin_boxes(
        book.store_id, "purchases.delete", "custom_fields.update", "custom_fields.delete")
    book.invoice("90.00")
    book.switch_line(off=True)
    lines = book.call("post", "/storebook/lines", name="Cash purchases",
                      column="tenders", category="expense")["lines"]
    mine = next(x["key"] for x in lines if x["custom"])
    book.call("patch", f"/storebook/{ISO}", values={mine: 9_000})
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    assert book.box() == 9_000
    book.type(None)
    sheet = book.sheet()
    assert (sheet["values"][LINE], sheet["values"][mine]) == (0, 9_000)


@pytest.fixture
def book(client, test_store_id):
    # The line is switched off as a field, on the Chart of accounts.
    give_admin_boxes(test_store_id, "purchases.delete", "custom_fields.update")
    return Book(client, test_store_id)


def _rows(store_id):
    from api.Modules.StoreBook.Models import StoreDailyEntry
    with db_session():
        return db.session.query(StoreDailyEntry).filter_by(
            store_id=store_id).count()


# ── The rule ───────────────────────────────────────────────


@pytest.mark.parametrize("register, invoices, box", [
    (0, 115_100, 115_100), (115_100, 115_100, 115_100),
    (120_000, 115_100, 120_000), (100_000, 115_100, 115_100),
    (20_000, 0, 20_000), (0, 0, 0),
    (0, -5_000, -5_000), (20_000, -5_000, 20_000),
])
def test_the_same_money_said_twice_is_never_added(register, invoices, box):
    assert larger(register, invoices) == box


def test_an_invoice_paid_from_the_register_fills_the_day_it_was_paid(book):
    book.invoice(1151, BEFORE, paid_on=ISO)
    sheet = book.sheet()
    assert sheet["values"][LINE] == 115_100
    assert sheet["cash_invoices"] == {"cents": 115_100, "count": 1, "line": LINE}
    assert sheet["totals"]["tenders_cents"] == 115_100
    # A figure of nobody's typing, and no figure of the register's.
    assert (sheet["typed_zeros"], sheet["originals"]) == ([], {})
    before = book.sheet(BEFORE)
    assert (before["values"][LINE], before["cash_invoices"]) == (0, None)


@pytest.mark.parametrize("paid", [
    {"paid_how": "check", "check_number": "1042"},
    {"paid_how": "bank"},
    {"paid_how": "cash"},
    {"status": "open", "paid_on": None},
])
def test_paid_any_other_way_is_not_in_the_daily_book(book, test_store_id, paid):
    book.invoice(1151, **{"paid_from_register": False, **paid})
    assert _rows(test_store_id) == 0
    assert (book.box(), book.sheet()["cash_invoices"]) == (0, None)


def test_verified_or_not_the_cash_left_the_drawer(book):
    one = book.invoice(100, ISO, {"description": "Bags", "quantity": 1,
                                  "unit_cost": 100})
    assert (one["verified_at"], book.box()) == (None, 10_000)
    book.change(one, verify=True)
    assert book.box() == 10_000


def test_several_on_one_day_add_up(book):
    book.invoice(100)
    book.invoice(51.25)
    assert book.sheet()["cash_invoices"] == {"cents": 15_125, "count": 2, "line": LINE}
    assert book.box() == 15_125


# ── The invoice is changed afterwards ──────────────────────


def test_a_corrected_total_and_another_day_move_with_the_invoice(book, test_store_id):
    one = book.invoice(100)
    book.change(one, paper_total=120)
    assert book.box() == 12_000
    book.change(one, paid_on=NEXT)
    assert (book.box(), book.box(NEXT)) == (0, 12_000)
    # The day the invoice alone made is gone with it.
    assert _rows(test_store_id) == 1


@pytest.mark.parametrize("gone", ["check", "open", "delete", "unpay"])
def test_not_from_the_register_after_all_empties_the_box(book, test_store_id, gone):
    one, other = book.invoice(100), book.invoice(30)
    if gone == "check":
        book.change(one, paid_how="check", paid_from_register=False)
    elif gone == "open":
        book.change(one, status="open")
    elif gone == "delete":
        book.delete(one)
    else:
        book.unpay(one)
    assert book.box() == 3_000
    book.unpay(other)
    assert (book.box(), _rows(test_store_id)) == (0, 0)


def test_saved_again_as_it_was_changes_nothing(book):
    one = book.invoice(100)
    book.type(9_000)
    book.change(one, notes="At the back door", paid_from_register=True)
    assert book.box() == 9_000


def test_several_paid_at_once_and_undone(book):
    bills = [book.invoice(n, status="open", paid_from_register=False,
                          paid_on=None) for n in (40, 60)]
    assert book.box() == 0
    book.pay(*bills)
    assert book.sheet()["cash_invoices"] == {"cents": 10_000, "count": 2, "line": LINE}
    assert book.box() == 10_000
    book.unpay(*bills)
    assert book.box() == 0


def test_a_vendor_who_gives_cash_back_takes_it_off(book):
    book.invoice(100)
    book.invoice(-30)
    assert book.box() == 7_000
    # Alone it is cash that came in.
    book.invoice(-30, NEXT)
    assert book.box(NEXT) == -3_000


# ── A person's number stays ────────────────────────────────


@pytest.mark.parametrize("typed", [0, 9_000, 12_000])
def test_a_number_a_person_typed_stays(book, typed):
    book.invoice(100)
    book.type(typed)
    book.invoice(20)
    assert book.box() == typed
    assert book.sheet()["cash_invoices"]["cents"] == 12_000
    # Emptied again it takes what the invoices are now.
    assert book.type(None)["values"][LINE] == 12_000
    book.invoice(5)
    assert book.box() == 12_500


@pytest.mark.parametrize("typed", [0, 9_000, 10_000])
def test_typed_before_the_invoice_it_stays_too(book, typed):
    book.type(typed)
    one = book.invoice(100)
    assert book.box() == typed
    # And when the invoice comes to that very number and moves on.
    book.change(one, paper_total=130)
    assert book.box() == typed


def test_the_invoices_figure_taken_with_use_follows_them_again(book):
    one = book.invoice(100)
    book.type(9_000)
    book.type(10_000)       # what the "Use" beside the figure sends
    book.change(one, paper_total=130)
    assert book.box() == 13_000


def test_a_typed_zero_is_only_a_zero_on_the_page(book):
    """``typed_zeros`` says which boxes show 0.00, not which are typed."""
    assert book.type(9_000)["typed_zeros"] == []
    assert book.type(0)["typed_zeros"] == [LINE]
    assert book.type(None)["typed_zeros"] == []


# ── Beside the register ────────────────────────────────────


def test_the_invoice_first_then_the_register(book):
    book.invoice(150)
    assert book.box() == 15_000
    sheet = book.register()
    assert (sheet["values"][LINE], sheet["originals"][LINE]) == (RUNG, RUNG)
    book.invoice(100)
    assert book.box() == 25_000
    assert book.sheet()["originals"][LINE] == RUNG


def test_the_register_first_then_the_invoice(book):
    assert book.register()["values"][LINE] == RUNG
    one = book.invoice(200)     # the very same money
    assert book.box() == RUNG
    book.change(one, paper_total=250)
    assert book.box() == 25_000
    book.delete(one)
    assert book.box() == RUNG   # the register's own stays


def test_a_second_day_close_keeps_what_a_person_typed(book):
    book.invoice(250)
    book.register()
    assert book.box() == 25_000
    book.type(21_000)
    book.take()
    assert book.box() == 21_000
    assert book.type(None)["values"][LINE] == 25_000


def test_the_registers_smaller_figure_taken_by_a_person_stays(book):
    one = book.invoice(250)
    book.register()
    book.type(RUNG)             # "Use" beside the register's figure
    book.change(one, paper_total=260)
    assert book.box() == RUNG


def test_restore_puts_the_registers_figure_and_keeps_it(book):
    one = book.invoice(250)
    book.register()
    book.call("post", f"/storebook/{ISO}/restore", field_key=LINE)
    assert book.box() == RUNG
    book.change(one, paper_total=260)
    assert book.box() == RUNG


def test_the_registers_zero_taken_with_use_is_an_empty_box(book):
    """"Use" beside $0.00 says "as the register has it", not "I counted
    0": what comes later still fills the box."""
    book.register()
    book.rings(0)
    book.type(5_000)
    sheet = book.use_the_registers()
    assert (sheet["values"][LINE], sheet["typed_zeros"]) == (0, [])
    assert book.rings(8_000)["values"][LINE] == 8_000
    book.invoice(120)
    assert book.box() == 12_000


def test_the_registers_zero_taken_beside_an_invoice_is_a_persons_choice(book):
    book.register()
    book.rings(0)
    book.invoice(120)
    assert book.box() == 12_000
    sheet = book.use_the_registers()
    assert (sheet["values"][LINE], sheet["typed_zeros"]) == (0, [LINE])
    book.invoice(30)
    assert book.box() == 0


def test_a_day_from_before_this_follows_when_the_register_sends_it_again(
    book, test_store_id,
):
    """The box took the register's 100.00 alone, an older invoice of
    120.00 beside it: nobody typed that number."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    book.register()
    book.rings(10_000)
    paper = book.invoice(120)
    with db_session():
        db.session.query(StoreDailyEntry).filter_by(
            store_id=test_store_id, entry_date=DAY,
        ).update({"paid_out_purchases_cents": 10_000})
        db.session.commit()
    assert book.rings(11_000)["values"][LINE] == 12_000
    # The same day hears a correction of the paper too.
    with db_session():
        db.session.query(StoreDailyEntry).filter_by(
            store_id=test_store_id, entry_date=DAY,
        ).update({"paid_out_purchases_cents": 11_000})
        db.session.commit()
    book.change(paper, paper_total=130)
    assert book.box() == 13_000


def test_a_day_the_register_does_not_fill_hears_only_the_invoices(book):
    """Before the register Daily book was switched on: its day close is
    there, and the day does not take it."""
    from api.Modules.StoreBook.Services.register_day import (
        record_register_start,
    )
    with db_session():
        record_register_start(
            db.session, book.store_id, DAY + timedelta(days=5), user_id=None)
        db.session.commit()
        _setup_departments(book.store_id)
        _seed_reports(book.store_id)
        _flag_on(book.store_id)
    book.invoice(50)
    assert book.box() == 5_000


# ── Locks, switches and people ─────────────────────────────


def test_what_the_register_said_is_known_after_it_is_switched_off(book, test_store_id):
    """200.00 rung and invoices of 150.00 are still the same money, and
    never added; a larger invoice is still the larger."""
    book.register()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    paper = book.invoice(150)
    sheet = book.sheet()
    assert (sheet["values"][LINE], sheet["originals"]) == (RUNG, {})
    book.change(paper, paper_total=250)
    assert book.box() == 25_000


def test_an_emptied_box_takes_the_registers_figure_back(book):
    book.register()
    book.type(700)
    assert book.type(None)["values"][LINE] == RUNG
    assert book.sheet()["originals"][LINE] == RUNG


def test_a_box_emptied_with_the_register_off_does_not_bring_its_figure_back(
    book, test_store_id,
):
    """Nobody sees the register's old figure there. Its next day close
    gives it again, once the feed is on."""
    book.register()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    assert book.type(None)["values"][LINE] == 0
    book.invoice(150)
    assert book.box() == 15_000
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=True)
    sheet = book.sheet()
    assert sheet["register_day"]["pending"] is True
    # Only that line's figure was let go.
    assert LINE not in sheet["originals"] and sheet["originals"]
    assert book.take()["values"][LINE] == RUNG
    book.invoice(100)
    assert book.box() == 25_000


def test_a_locked_day_does_not_move(book):
    one = book.invoice(100)
    book.lock()
    book.change(one, paper_total=130)
    book.invoice(20)
    sheet = book.sheet()
    # It says what the invoices are, and stays as it was closed.
    assert sheet["values"][LINE] == 10_000
    assert sheet["cash_invoices"] == {"cents": 15_000, "count": 2, "line": LINE}
    # Unlocked, it takes what it missed: nobody typed the 100.00.
    assert book.lock(False)["values"][LINE] == 15_000
    book.invoice(1)
    assert book.box() == 15_100


@pytest.mark.parametrize("typed", [10_000, 9_000])
def test_a_number_typed_before_the_lock_is_the_days_after_it(book, typed):
    """Also one the invoices came to meet while it was locked."""
    book.invoice(80)
    book.type(typed)
    book.lock()
    book.invoice(20)
    assert book.lock(False)["values"][LINE] == typed
    book.invoice(5)
    assert book.box() == typed


def test_an_empty_box_fills_when_its_day_is_unlocked(book):
    book.call("patch", f"/storebook/{ISO}", notes="Closed early")
    book.lock()
    book.invoice(100)
    assert book.box() == 0
    assert book.lock(False)["values"][LINE] == 10_000
    book.invoice(5)
    assert book.box() == 10_500


def test_a_zero_typed_before_the_lock_is_still_a_zero_after_it(book):
    book.type(0)
    book.lock()
    book.invoice(100)
    assert book.lock(False)["values"][LINE] == 0


def test_a_line_the_store_switched_off_gets_nothing(book, test_store_id):
    """It pays vendors on a line of its own, say: the invoice must not
    bring the built-in line back, nor count a second time."""
    book.switch_line(off=True)
    book.invoice(120)
    assert (book.box(), _rows(test_store_id)) == (0, 0)
    # Nor on a day that has a sheet, emptied, locked and unlocked.
    book.call("patch", f"/storebook/{ISO}", values={"closing_cash": 100})
    book.type(None)
    book.lock()
    book.lock(on=False)
    book.invoice(30)
    sheet = book.sheet()
    assert sheet["values"][LINE] == 0
    assert LINE not in [
        f["key"] for c in sheet["layout"] for s in c["sections"]
        for f in s["fields"]
    ]


def test_a_day_filled_before_the_line_went_off_still_follows(book):
    paper = book.invoice(120)
    book.switch_line(off=True)
    book.change(paper, paper_total=130)
    assert book.box() == 13_000
    book.delete(paper)
    assert book.box() == 0


@pytest.mark.parametrize("invoices,left", [(None, 0), ("90.00", 9_000)])
def test_a_line_that_went_off_keeps_no_figure_the_register_took_back(book, invoices, left):
    """The day has the register's 200.00 there; the line goes off, and
    the register sends the day again with 50.00: that is named, and what
    is left in the box is the invoices'."""
    book.register()
    if invoices:
        book.invoice(invoices)
    assert book.box() == RUNG
    book.switch_line(off=True)
    assert book.take()["values"][LINE] == RUNG
    sheet = book.rings(5_000)
    assert sheet["values"][LINE] == left and LINE not in sheet["originals"]
    assert (LINE, 5_000) in [
        (x["code"], x["amount_cents"]) for x in sheet["register_day"]["unplaced"]]
    assert not sheet["register_day"]["pending"]


def test_the_line_switched_on_again_takes_what_its_days_missed(book, test_store_id):
    """Every day, sheet or not; never one that is locked, or a number
    somebody typed."""
    from api.Modules.Audit.Models import OperatorAuditLog
    third = (DAY + timedelta(days=2)).isoformat()
    fourth = (DAY + timedelta(days=3)).isoformat()
    book.type(700, day=NEXT)
    book.switch_line(off=True)
    for day in (ISO, NEXT, third, fourth):
        book.invoice(120, day=day)
    book.call("patch", f"/storebook/{third}", values={"closing_cash": 100})
    book.call("patch", f"/storebook/{fourth}", values={"closing_cash": 100})
    book.lock(day=fourth)
    book.switch_line(off=False)
    assert [book.box(d) for d in (ISO, NEXT, third, fourth)] == [
        12_000, 700, 12_000, 0]
    assert book.lock(False, day=fourth)["values"][LINE] == 12_000
    with db_session():
        said = [r.summary for r in db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id) if "cash invoices" in (r.summary or "")]
    assert said == [
        f"daily book line {LINE}: on, 2 day(s) took their cash invoices"]


def test_a_day_only_an_invoice_made_is_not_the_day_before(book, test_store_id):
    """Nobody kept that day: the next one still opens with the cash
    counted before it, and a carried line still reads it."""
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        carried = add_line(
            db.session, test_store_id, name="Cash carried", column="sales",
            user_id=None, source="carry", carry_from="closing_cash")
        key = f"line:{carried.id}"
        db.session.commit()
    book.call("patch", f"/storebook/{BEFORE}", values={"closing_cash": 50_000})
    paper = book.invoice(120)
    book.call("patch", f"/storebook/{NEXT}", values={"closing_cash": 100})

    def opens_with():
        sheet = book.sheet(NEXT)
        rows = book.call(
            "get", f"/storebook/month?year={DAY.year}&month={DAY.month}")["rows"]
        return (
            (sheet["previous_closing"] or {}).get("cents"),
            sheet["values"][key],
            # The month works the same day out beside the others.
            next(r["over_short_cents"] for r in rows
                 if r["entry_date"] == NEXT) == sheet["totals"]["over_short_cents"],
        )

    assert opens_with() == (50_000, 50_000, True)
    # A person's word on that day makes it one the store kept.
    book.type(9_000)
    assert opens_with() == (None, 0, True)
    book.type(None)
    assert opens_with() == (50_000, 50_000, True)
    book.lock()
    assert opens_with() == (None, 0, True)
    book.lock(on=False)
    book.delete(paper)
    assert opens_with() == (50_000, 50_000, True)


def test_what_else_is_on_a_sheet_stays_when_its_invoice_goes(book, test_store_id):
    """The day's work is nobody's to delete with an invoice."""
    paper = book.invoice(120)
    book.call("patch", f"/storebook/{ISO}", values={"closing_cash": 50_000})
    noted = book.invoice(80, day=NEXT)
    book.call("patch", f"/storebook/{NEXT}", notes="Closed early")
    book.delete(paper)
    book.delete(noted)
    assert (book.box(), book.box(NEXT), _rows(test_store_id)) == (0, 0, 2)
    assert book.sheet()["values"]["closing_cash"] == 50_000
    assert book.sheet(NEXT)["notes"] == "Closed early"


def test_a_figure_on_the_stores_own_line_is_somebodys_day(book, test_store_id):
    from api.Modules.StoreBook.Services.lines import add_line
    with db_session():
        line = add_line(db.session, test_store_id, name="ATM", column="sales",
                        user_id=None)
        key = f"line:{line.id}"
        db.session.commit()
    book.call("patch", f"/storebook/{BEFORE}", values={"closing_cash": 50_000})
    paper = book.invoice(120)
    book.call("patch", f"/storebook/{ISO}", values={key: 900})
    assert book.sheet(NEXT)["previous_closing"] is None
    book.delete(paper)
    assert book.sheet()["values"][key] == 900


def test_no_sheet_is_made_by_an_invoice_that_leaves(book, test_store_id):
    """One from before the box followed: its day never had a sheet."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    paper = book.invoice(120)
    with db_session():
        db.session.query(StoreDailyEntry).delete()
        db.session.commit()
    book.delete(paper)
    assert _rows(test_store_id) == 0


def test_a_day_of_the_registers_paid_out_alone_is_the_day_before(book):
    """The register closed that day, so the store worked it."""
    from api.Modules.StoreBook.Services import apply_import, get_or_create_entry
    book.call("patch", f"/storebook/{BEFORE}", values={"closing_cash": 50_000})
    with db_session():
        entry = get_or_create_entry(db.session, book.store_id, DAY)
        apply_import(db.session, entry, {LINE: RUNG}, source="passport")
        db.session.commit()
    assert book.sheet(NEXT)["previous_closing"] is None


def test_a_day_opened_and_left_empty_is_the_day_before(book):
    book.call("patch", f"/storebook/{BEFORE}", values={"closing_cash": 50_000})
    book.call("patch", f"/storebook/{ISO}", values={"closing_cash": 100})
    book.call("patch", f"/storebook/{ISO}", values={"closing_cash": None})
    assert book.sheet(NEXT)["previous_closing"] is None


def test_the_day_before_is_one_question_however_many_invoices(book):
    from api.Modules.StoreBook.Models import StoreDailyEntry
    from api.Modules.StoreBook.Services.formulas import previous_entry
    with db_session():
        kept = StoreDailyEntry(store_id=book.store_id, notes="Closed early",
                               entry_date=DAY - timedelta(days=60))
        db.session.add_all([kept, *(StoreDailyEntry(
            store_id=book.store_id, entry_date=DAY - timedelta(days=n),
            paid_out_purchases_cents=1_000,
        ) for n in range(1, 60))])
        db.session.commit()
        first, asked = kept.entry_date, []
        entry = StoreDailyEntry(store_id=book.store_id, entry_date=DAY)

        def note(*_):
            asked.append(1)

        engine = db.session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        try:
            assert previous_entry(db.session, entry).entry_date == first
        finally:
            event.remove(engine, "before_cursor_execute", note)
    assert len(asked) == 1


def test_a_day_somebody_closed_or_typed_on_is_the_day_before(book):
    book.call("patch", f"/storebook/{BEFORE}", values={"closing_cash": 50_000})
    paper = book.invoice(120)
    assert book.sheet(NEXT)["previous_closing"]["cents"] == 50_000
    book.lock()
    assert book.sheet(NEXT)["previous_closing"] is None
    book.lock(on=False)
    book.type(9_000)
    assert book.sheet(NEXT)["previous_closing"] is None
    book.delete(paper)
    assert book.sheet(NEXT)["previous_closing"] is None


@pytest.mark.parametrize("write", [
    "type", "use_the_registers", "lock", "take", "invoice",
])
def test_two_people_on_one_day_wait_for_each_other(book, write):
    """Every write holds the day's sheet before it reads it (Postgres;
    SQLite has one writer anyway)."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    from api.Modules.StoreBook.Models import StoreDailyEntry
    book.register()
    book.type(5_000)
    held = []

    def note(state):
        if state.is_select and any(
            d.get("entity") is StoreDailyEntry
            for d in state.statement.column_descriptions
        ):
            held.append(state.statement._for_update_arg is not None)

    event.listen(Session, "do_orm_execute", note)
    try:
        {"type": lambda: book.type(7_000), "invoice": lambda: book.invoice(120)}.get(
            write, getattr(book, write))()
    finally:
        event.remove(Session, "do_orm_execute", note)
    assert held[0], held


def test_a_store_without_the_daily_book_gets_no_sheet(book, test_store_id):
    set_store_modules(test_store_id, "module_day_close", enabled=False)
    book.invoice(100)
    assert _rows(test_store_id) == 0


def test_the_book_follows_whoever_saved_the_invoice(book, test_store_id):
    """A person with the Purchases boxes and none of the Daily book's:
    the invoice says it, not the person."""
    admin = book.h
    _buyer, token = make_employee_client(test_store_id, permissions={
        "purchases": {"read": True, "create": True, "update": True, "delete": False},
        "day_close": {"read": False, "create": False, "update": False, "delete": False},
    })
    book.h = {"Authorization": f"Bearer {token}"}
    book.invoice(100)
    book.call("get", f"/storebook/{ISO}", 403)
    book.h = admin
    assert book.box() == 10_000


def test_a_day_that_did_not_change_is_not_in_the_audit_log(book, test_store_id):
    """The register paid out more than the invoice says, or somebody
    typed the number: the box is as it was."""
    from api.Modules.Audit.Models import OperatorAuditLog
    book.register()
    book.type(700, day=NEXT)
    with db_session():
        db.session.query(OperatorAuditLog).delete()
        db.session.commit()
    book.invoice(100)
    book.invoice(100, day=NEXT)
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            target_type="store_daily_entry").count() == 0


def test_every_day_it_changed_is_in_the_audit_log(book, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    one = book.invoice(100)
    book.change(one, paid_on=NEXT)
    book.delete(one)
    with db_session():
        said = [
            (row.target_id, row.summary) for row in
            db.session.query(OperatorAuditLog)
            .filter_by(store_id=test_store_id, target_type="store_daily_entry")
            .order_by(OperatorAuditLog.id)
        ]
    assert [day for day, _ in said] == [ISO, ISO, NEXT, NEXT]
    assert all("Cash purchases" in words for _, words in said)


def test_another_stores_invoice_is_not_in_this_book(book, test_store_id):
    from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other", slug="cash-other", email="o@x.com", plan="basic")
        db.session.add(other)
        db.session.flush()
        vendor = Vendor(store_id=other.id, name="V")
        db.session.add(vendor)
        db.session.flush()
        db.session.add(PurchaseInvoice(
            store_id=other.id, vendor_id=vendor.id, invoice_number="1",
            invoice_date=DAY, paid_on=DAY, subtotal_cents=5_000, tax_cents=0,
            other_cents=0, status="paid", paid_from_register=True,
        ))
        db.session.commit()
    book.invoice(100)
    assert book.sheet()["cash_invoices"] == {"cents": 10_000, "count": 1, "line": LINE}
    assert book.box() == 10_000


def test_an_invoice_saved_before_this_shows_and_waits_for_a_person(book, test_store_id):
    """Saved before 2026-12-29: nothing filled its day. The day says its
    figure beside the box, and takes it when somebody presses Use."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    book.invoice(100)
    with db_session():
        db.session.query(StoreDailyEntry).filter_by(store_id=test_store_id).delete()
        db.session.commit()
    sheet = book.sheet()
    assert (sheet["values"][LINE], sheet["cash_invoices"]["cents"]) == (0, 10_000)
    assert book.type(10_000)["values"][LINE] == 10_000


def test_the_day_answers_one_dated_as_the_invoice_when_no_paid_day_was_kept(book):
    """Old rows ticked "from the register" have no paid day."""
    from api.Modules.Catalog.Models import PurchaseInvoice
    one = book.invoice(100, BEFORE)
    with db_session():
        db.session.get(PurchaseInvoice, one["id"]).paid_on = None
        db.session.commit()
    assert book.sheet(BEFORE)["cash_invoices"] == {"cents": 10_000, "count": 1, "line": LINE}


def test_the_line_is_called_cash_purchases():
    from api.Modules.StoreBook.Models import LINE_LABELS
    assert LINE_LABELS[LINE] == "Cash purchases"


@pytest.mark.parametrize("sheets", [False, True])
def test_a_year_of_missed_days_asks_a_few_questions_a_day(test_store_id, sheets):
    """The line switched on again: the invoices, the switch and what the
    register said are read once, not again for every day."""
    from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
    from api.Modules.StoreBook.Models import StoreDailyEntry
    from api.Modules.StoreBook.Services.cash_purchases import line_is_back
    days = [DAY - timedelta(days=n) for n in range(40)]
    with db_session():
        vendor = Vendor(store_id=test_store_id, name="Frio")
        db.session.add(vendor)
        db.session.flush()
        for n, day in enumerate(days):
            db.session.add(PurchaseInvoice(
                store_id=test_store_id, vendor_id=vendor.id, invoice_date=day,
                invoice_number=str(n), subtotal_cents=1_000,
                paid_from_register=True, paid_on=day,
            ))
            if sheets:
                db.session.add(StoreDailyEntry(
                    store_id=test_store_id, entry_date=day, cards_cents=500))
        db.session.commit()
        asked = []

        def note(*_):
            asked.append(1)

        engine = db.session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        try:
            assert line_is_back(db.session, test_store_id) == sorted(days)
        finally:
            event.remove(engine, "before_cursor_execute", note)
        assert len(asked) <= 20 + len(days) * (2 if sheets else 10), len(asked)


@pytest.mark.parametrize("locked", [False, True], ids=["open", "locked"])
def test_the_feed_on_again_counts_a_deleted_fields_money_once(book, locked):
    """Payment type 6 (5.00 that day) is on the store's own field, which is
    deleted while the register does not fill the book. The feed switched on
    again moves no figure, whoever opens the day or not, nor does another
    invoice of that day."""
    from api.Modules.StoreBook.Services.register_day import take_register_days
    from tests.Modules.StoreBook.test_custom_fields import _number_on
    book.register()
    book.rings(9_000)
    set_store_modules(book.store_id, REGISTER_DAY_FLAG, enabled=False)
    book.type(None)
    mine = _typed_on_its_own(book, 9_000, delete=False, back=False)
    _number_on(book.store_id, "6", mine)
    book.invoice("90.00")
    if locked:
        book.lock()
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    set_store_modules(book.store_id, REGISTER_DAY_FLAG)
    with db_session():
        take_register_days(db.session, book.store_id, [DAY])
        db.session.commit()
    book.invoice("10.00")
    book.lock(False)
    for sheet in (book.sheet(), book.take()):
        assert (sheet["values"][LINE], sheet["values"][mine]) == (0, 9_000)
        assert sheet["cash_invoices"] == {"cents": 10_000, "count": 2, "line": mine}
        assert _on_the_pl(book) == 9_000


@pytest.mark.parametrize("state", ["open", "locked", "feed off"])
def test_the_registers_own_figure_on_a_deleted_field_and_its_invoice(book, state):
    """Payment number 6 filled the store's own field (5.00), and the
    vendor's invoice is that money. The number goes elsewhere, the field
    is deleted, the line switched on: 5.00 at every moment."""
    from api.Modules.StoreBook.Models import StorePaymentType
    book.register()
    book.rings(0)
    book.switch_line(off=True)
    book.type(None)
    mine = _typed_on_its_own(book, None, delete=False, back=False)
    with db_session():
        number = db.session.query(StorePaymentType).filter_by(
            store_id=book.store_id, code="6")
        number.delete()
        db.session.add(StorePaymentType(
            store_id=book.store_id, code="6", place="own", name="Six", line=mine))
        db.session.commit()
    book.take()
    book.invoice("5.00")
    if state == "locked":
        book.lock()
    if state == "feed off":
        set_store_modules(book.store_id, REGISTER_DAY_FLAG, enabled=False)
    was = book.sheet()
    assert (was["values"][LINE], was["values"][mine], _on_the_pl(book)) == (0, 500, 500)
    with db_session():
        db.session.query(StorePaymentType).filter_by(
            store_id=book.store_id, code="6").delete()
        db.session.commit()
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    now = book.sheet()
    assert (now["values"][LINE], now["values"][mine], _on_the_pl(book)) == (0, 500, 500)
    assert now["totals"] == was["totals"]
    if state == "open":
        # The next take: the register says it of no line any more, so the
        # built-in one has the day, with the invoice, at once.
        now = book.take()
        assert (now["values"][LINE], now["values"][mine], _on_the_pl(book)) == (500, 0, 500)
        assert now["totals"] == was["totals"]
        assert not now["register_day"]["pending"]


@pytest.mark.parametrize("papers", ["the invoice first", "the register first"])
@pytest.mark.parametrize("invoice", [500, 5_000])
def test_one_the_register_still_fills_and_an_invoice_are_two(book, papers, invoice):
    """Payment type 6 (5.00) goes on filling the store's own field, which
    was switched off before 2026-12-30, and the built-in line is on: two
    lines. The day is the same whichever paper came first."""
    from api.Modules.StoreBook.Models import StoreBookLine
    from tests.Modules.StoreBook.test_custom_fields import _number_on
    book.register()
    book.rings(0)
    book.type(None)
    set_store_modules(book.store_id, REGISTER_DAY_FLAG, enabled=False)
    mine = _typed_on_its_own(book, None, delete=False, back=False)
    _number_on(book.store_id, "6", mine)
    with db_session():
        db.session.get(StoreBookLine, int(mine.partition(":")[2])).hidden = True
        db.session.commit()
    book.switch_line(off=False)
    paid = f"{invoice / 100:.2f}"
    if papers == "the invoice first":
        book.invoice(paid)
    set_store_modules(book.store_id, REGISTER_DAY_FLAG)
    book.take()
    if papers == "the register first":
        book.invoice(paid)
    for sheet in (book.sheet(), book.take()):
        assert (sheet["values"][LINE], sheet["values"][mine]) == (invoice, 500)
        assert sheet["cash_invoices"]["line"] == LINE
        assert not sheet["register_day"]["pending"]
        assert _on_the_pl(book) == invoice + 500


def test_a_deleted_field_that_was_not_on_the_retail_pl(book):
    """90.00 typed on the store's own Cash purchases with its P&L tick off.
    Deleted, with the vendor's invoice of that money: the statement has
    what it had. Taken off the field, the built-in line has the invoice."""
    mine = _typed_on_its_own(book, 9_000, delete=False, back=False)
    book.call("patch", f"/storebook/lines/{mine}", category="tender")
    book.invoice("90.00")
    was = book.sheet()
    assert _on_the_pl(book) == 0
    book.call("delete", f"/storebook/lines/{mine}")
    book.switch_line(off=False)
    now = book.sheet()
    assert (now["values"][LINE], now["values"][mine]) == (0, 9_000)
    assert now["totals"] == was["totals"] and _on_the_pl(book) == 0
    now = book.call("patch", f"/storebook/{ISO}", values={mine: None})
    assert (now["values"][LINE], now["values"].get(mine, 0)) == (9_000, 0)
    assert now["totals"] == was["totals"] and _on_the_pl(book) == 9_000


def test_a_day_with_money_on_both_loses_the_built_in_one_once_it_is_0(book):
    """40.00 on the store's own and an invoice of 90.00 on the built-in
    one, from when both were on. The invoice is taken back: the day has
    one Cash purchases from then on, and the invoice, paid again, stands
    under it."""
    from api.Modules.StoreBook.Models import StoreBookLine
    with db_session():
        line = StoreBookLine(
            store_id=book.store_id, name="Cash purchases", column="tenders",
            category="expense", code="CP", source="entry", in_total=True,
            sort_order=1)
        db.session.add(line)
        db.session.commit()
        mine = f"line:{line.id}"
    give_admin_boxes(
        book.store_id, "purchases.delete", "custom_fields.update", "custom_fields.delete")
    book.call("patch", f"/storebook/{ISO}", values={mine: 4_000})
    bill = book.invoice("90.00")
    book.call("delete", f"/storebook/lines/{mine}")
    assert (book.box(), _on_the_pl(book)) == (9_000, 13_000)
    book.unpay(bill)
    assert (book.box(), _on_the_pl(book)) == (0, 4_000)
    book.pay(bill)
    assert (book.box(), _on_the_pl(book)) == (0, 4_000)
    assert book.sheet()["cash_invoices"]["line"] == mine


def test_typed_on_a_deleted_field_from_a_page_open_before_is_in_sight(book):
    """One computer emptied the field, so the line has the day; another
    still showed the field and types on it. Both are on the day, each to
    be emptied."""
    book.register()
    book.rings(9_000)
    book.switch_line(off=True)
    book.type(None)
    mine = _typed_on_its_own(book, 7_000)
    book.call("patch", f"/storebook/{ISO}", values={mine: None})
    assert book.box() == 9_000
    sheet = book.call("patch", f"/storebook/{ISO}", values={mine: 8_000})
    shown = {
        box["key"] for column in sheet["layout"]
        for section in column["sections"] for box in section["fields"]}
    assert {LINE, mine} <= shown
    sheet = book.call("patch", f"/storebook/{ISO}", values={mine: None})
    assert (sheet["values"][LINE], sheet["values"][mine]) == (9_000, 0)


def test_many_days_on_a_deleted_field_are_read_at_once(book):
    """The Retail P&L of a year asks for them once, not for each day."""
    from api.Modules.StoreBook.Services import get_or_create_entry, set_cents
    from api.Modules.StoreBook.Services.stand_ins import stand_ins_by_day
    mine = _typed_on_its_own(book, 4_000)
    days = [DAY - timedelta(days=n) for n in range(40)]
    with db_session():
        for day in days:
            set_cents(get_or_create_entry(db.session, book.store_id, day), mine, 4_000)
        db.session.commit()
        db.session.expire_all()
        asked = []

        def note(*_):
            asked.append(1)

        engine = db.session.get_bind()
        event.listen(engine, "before_cursor_execute", note)
        try:
            found = stand_ins_by_day(db.session, book.store_id, days[-1], days[0])
        finally:
            event.remove(engine, "before_cursor_execute", note)
        assert found == {day: {LINE: mine} for day in days}
        assert len(asked) < 15, len(asked)
