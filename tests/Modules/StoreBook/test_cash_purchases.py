"""The Daily book's Cash purchases (owner, 2026-12-29): vendors paid
from the register's cash. The register's paid out and the vendor's
invoice are the same money, so the larger figure is in the box and never
the two together; a number a person typed stays.

Every case is a row of ``api/Modules/StoreBook/SCENARIOS.md``, "Cash
purchases: every case".
"""
from datetime import timedelta

import pytest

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


@pytest.fixture
def book(client, test_store_id):
    give_admin_boxes(test_store_id, "purchases.delete")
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
    assert sheet["cash_invoices"] == {"cents": 115_100, "count": 1}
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
    assert book.sheet()["cash_invoices"] == {"cents": 15_125, "count": 2}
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
    assert book.sheet()["cash_invoices"] == {"cents": 10_000, "count": 2}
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


def test_the_register_switched_off_leaves_its_number_as_the_days_own(book, test_store_id):
    """Nothing says any more that it is the register's: it stays, like
    one somebody typed, with the invoices' figure beside it."""
    book.register()
    set_store_modules(test_store_id, REGISTER_DAY_FLAG, enabled=False)
    book.invoice(250)
    sheet = book.sheet()
    assert (sheet["values"][LINE], sheet["originals"]) == (RUNG, {})
    assert sheet["cash_invoices"]["cents"] == 25_000


def test_a_locked_day_does_not_move(book):
    one = book.invoice(100)
    book.lock()
    book.change(one, paper_total=130)
    book.invoice(20)
    sheet = book.sheet()
    # It says what the invoices are, and stays as it was closed.
    assert sheet["values"][LINE] == 10_000
    assert sheet["cash_invoices"] == {"cents": 15_000, "count": 2}
    # Unlocked, the number it was closed with is the day's.
    assert book.lock(False)["values"][LINE] == 10_000
    book.invoice(1)
    assert book.box() == 10_000
    assert book.type(None)["values"][LINE] == 15_100


def test_the_number_a_day_was_closed_with_stays_also_when_the_invoices_meet_it(book):
    book.invoice(100)
    book.lock()
    extra = book.invoice(20)
    book.lock(False)
    book.delete(extra)          # the invoices come to 100.00 again
    book.invoice(5)
    assert book.box() == 10_000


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
    assert book.sheet()["cash_invoices"] == {"cents": 10_000, "count": 1}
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
    assert book.sheet(BEFORE)["cash_invoices"] == {"cents": 10_000, "count": 1}


def test_the_line_is_called_cash_purchases():
    from api.Modules.StoreBook.Models import LINE_LABELS
    assert LINE_LABELS[LINE] == "Cash purchases"
