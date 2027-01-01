"""A bank row and the vendor invoices it paid (owner, 2026-12-31: "map
kare k yeh jo bank se paise minus huway is invoice k ha"). Every case:
SCENARIOS.md "The bank row that paid it".

* **The money is on the Retail P&L through the invoice**, by its own
  date. The bank row takes the name ``vendor_invoice``, which counts
  nowhere, so nothing here moves a figure.
* **What fits a row is a ``Payment``**: one invoice, or every invoice of
  a vendor on one check number, that comes to the row's amount to the
  cent, has no other check number and was not paid in cash.
* **By itself** only when the check number and the amount are both the
  same, for one payment and one row. Anything less is a person's yes.
  ``join_sure`` writes nothing on the invoice; a yes (``join``) marks it
  paid and fills what was empty, and notes what it wrote.
* **A row and its invoices belong together only while their money is the
  same** (``_still_the_same``). An invoice that was changed (``follow``)
  keeps what the person saved, and its row waits for a person, whatever a
  rule says (``AGAIN``). A row that ends it (Undo, another category, the
  bank cancelled it) takes back what the yes wrote (``release``, ``_part``).
* **A rule is not a person.** Of the rows a rule puts on the Retail P&L,
  one waits for each payment the bank's words name, never all of its
  amount (``Papers.keep_back``); also one the rule took before the invoice
  was there (``ask_again``). What a person said stays.
* Retail's own: a store without Purchases is asked nothing. Switched off,
  the links stay and are not shown.

The row has the name if and only if a link holds it (``HELD``). Whoever
writes a link, or gives a row another name at a store with Purchases,
holds the store first (``hold``).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session

from api.Core.Database.lock_store import lock_store
from api.Modules.BankSync.Models import BankTransaction
from api.Modules.Catalog.Models import (
    InvoiceBankLink, PurchaseInvoice, Vendor,
)
from api.Modules.Catalog.Services.errors import CatalogNotFoundError

# The name such a bank row has (BankSync ``categories.py``, ONLY_A_LINK).
SLUG = "vendor_invoice"
# A link's states: joined by itself, by a person; a person said no; were
# joined until one of the two was changed, so a person is asked.
AUTO, YES, NO, AGAIN = "auto", "yes", "no", "again"
HELD = (AUTO, YES)
# The invoice's day (the day it was paid, once it is) may be this far
# before the bank's, or after it.
BACK_DAYS, AHEAD_DAYS = 90, 20
# A check the bank has not taken this long after it was written is late.
LATE_DAYS = 20
# How many of a vendor's invoices a person picks from, nearest day first.
MOST_SHOWN = 100

_WORD = re.compile(r"[A-Z0-9]+")
_NO_NAME = frozenset((
    "THE", "INC", "LLC", "LP", "LTD", "CO", "CORP", "COMPANY",
))


class JoinError(ValueError):
    """Why this row and these invoices can't be one payment. ``code`` is
    the 409's."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def on(db: Session, store_id: int) -> bool:
    from api.Modules.Billing.Services.feature_flags import module_on
    return module_on(db, store_id, "module_price_book")


def check_no(typed: str | None) -> int | None:
    """The number of a check as a person types it: "1042", "#01042"."""
    found = re.fullmatch(r"\D*(\d+)\D*", typed or "")
    return int(found[1]) if found else None


def _bank_no(txn: Any) -> int | None:
    """Only behind the word for a check: "SAMS CLUB #4721" is a shop."""
    from api.Modules.BankSync.Services.reconcile import written_check_number
    return written_check_number(txn.description)


def bank_day(txn: Any) -> date:
    from api.Modules.BankSync.Services.categorize import bank_date_for
    return bank_date_for(txn)


# ── What one check, or one bank pull, pays ─────────────────


@dataclass(frozen=True)
class Bill:
    """An invoice as the bank's side reads it."""

    id: int
    vendor_id: int
    vendor: str
    number: str
    day: date
    cents: int
    paid: bool
    paid_on: date | None
    how: str
    check_number: str

    @property
    def check(self) -> int | None:
        return check_no(self.check_number) if self.how == "check" else None

    @property
    def bank_day(self) -> date:
        """The day the bank is expected to have it around."""
        return self.paid_on or self.day


@dataclass(frozen=True)
class Payment:
    bills: tuple[Bill, ...]

    @property
    def ids(self) -> list[int]:
        return [bill.id for bill in self.bills]

    @property
    def cents(self) -> int:
        return sum(bill.cents for bill in self.bills)

    @property
    def day(self) -> date:
        return max(bill.bank_day for bill in self.bills)

    @property
    def check(self) -> int | None:
        return self.bills[0].check

    @property
    def vendor(self) -> str:
        return self.bills[0].vendor

    @property
    def vendor_id(self) -> int:
        return self.bills[0].vendor_id

    def same_check(self, txn: Any) -> bool:
        return self.check is not None and self.check == _bank_no(txn)

    def named_by(self, txn: Any) -> bool:
        """The bank's words say whose it is: this check, or this vendor."""
        return self.same_check(txn) or names_vendor(self.vendor, txn.description)


def names_vendor(vendor: str, text: str | None) -> bool:
    """"COCA-COLA BOTTLING ACH" names "Coca Cola Bottling Co."."""
    said = _WORD.findall((text or "").upper())
    name = [w for w in _WORD.findall(vendor.upper()) if w not in _NO_NAME]
    whole = "".join(name)
    return bool(name) and (
        whole in said
        or len(whole) >= 4 and whole in "".join(said)
        or len(name[0]) >= 4 and name[0] in said
    )


_BANK_DAY = func.coalesce(PurchaseInvoice.paid_on, PurchaseInvoice.invoice_date)


def _bill(invoice: Any, vendor: str) -> Bill:
    """From an invoice, or a row with its columns."""
    return Bill(
        int(invoice.id), int(invoice.vendor_id), vendor,
        str(invoice.invoice_number), invoice.invoice_date,
        int(invoice.total_cents), invoice.status == "paid",
        invoice.paid_on, str(invoice.paid_how or ""),
        str(invoice.check_number or ""),
    )


def bill_of(invoice: PurchaseInvoice) -> Bill:
    """It as it stands now: ``follow`` is told what it was."""
    return _bill(invoice, str(invoice.vendor.name or ""))


def _bills(db: Session, *filters: Any) -> list[Bill]:
    return [
        _bill(row, str(row.vendor or "")) for row in
        db.query(
            PurchaseInvoice.id, PurchaseInvoice.vendor_id,
            Vendor.name.label("vendor"), PurchaseInvoice.invoice_number,
            PurchaseInvoice.invoice_date,
            PurchaseInvoice.total_cents.label("total_cents"),
            PurchaseInvoice.status, PurchaseInvoice.paid_on,
            PurchaseInvoice.paid_how, PurchaseInvoice.check_number,
        )
        .join(Vendor, and_(
            Vendor.id == PurchaseInvoice.vendor_id,
            Vendor.store_id == PurchaseInvoice.store_id,
        ))
        .filter(*filters)
        .order_by(PurchaseInvoice.invoice_date, PurchaseInvoice.id)
    ]


def _waiting(db: Session, store_id: int, *filters: Any) -> list[Bill]:
    """Invoices the bank may still have: not paid yet or paid by check or
    bank, and no bank row holds them."""
    return _bills(
        db, PurchaseInvoice.store_id == store_id,
        PurchaseInvoice.total_cents != 0,
        PurchaseInvoice.paid_how != "cash",
        ~exists().where(
            InvoiceBankLink.invoice_id == PurchaseInvoice.id,
            InvoiceBankLink.state.in_(HELD),
        ),
        *filters,
    )


def _payments(bills: Iterable[Bill]) -> list[Payment]:
    """One check is one payment, whatever the number of its invoices."""
    found: dict[tuple[int, int | None], list[Bill]] = defaultdict(list)
    for bill in bills:
        found[
            (bill.id, None) if bill.check is None
            else (bill.vendor_id, bill.check)
        ].append(bill)
    return [Payment(tuple(bills)) for bills in found.values()]


class Papers:
    """The payments these bank rows may be. A fixed number of queries,
    whatever the number of rows, and none at a store without Purchases."""

    def __init__(self, db: Session, store_id: int, txns: Sequence[Any]) -> None:
        self._by_cents: dict[int, list[Payment]] = defaultdict(list)
        self._refused: set[tuple[int, int]] = set()
        self._was: dict[int, set[int]] = defaultdict(set)
        self._kept_back: set[int] = set()
        txns = [t for t in txns if _is_open(t)]
        self._on = bool(txns) and on(db, store_id)
        if not self._on:
            return
        days = [bank_day(t) for t in txns]
        amounts = {-int(t.amount_cents) for t in txns}
        for payment in _payments(_waiting(
            db, store_id,
            _BANK_DAY >= min(days) - timedelta(days=BACK_DAYS),
            _BANK_DAY <= max(days) + timedelta(days=AHEAD_DAYS),
        )):
            if payment.cents in amounts:
                self._by_cents[payment.cents].append(payment)
        for txn_id, invoice_id, state in db.query(
            InvoiceBankLink.bank_transaction_id, InvoiceBankLink.invoice_id,
            InvoiceBankLink.state,
        ).filter(
            InvoiceBankLink.store_id == store_id,
            InvoiceBankLink.state.notin_(HELD),
        ):
            if state == NO:
                self._refused.add((int(txn_id), int(invoice_id)))
            else:
                self._was[int(txn_id)].add(int(invoice_id))

    def fits(self, txn: Any, *, every: bool = False) -> list[Payment]:
        """The likeliest first. With its very check number there, nothing
        else is asked about (``every``: also what is only as much)."""
        payments = self._by_cents.get(-int(txn.amount_cents or 0))
        if not payments or not _is_open(txn):
            return []
        number, day = _bank_no(txn), bank_day(txn)
        found = [
            p for p in payments
            if (p.check is None or number is None or p.check == number)
            and day - timedelta(days=BACK_DAYS) <= p.day
            and p.day <= day + timedelta(days=AHEAD_DAYS)
            and not any((int(txn.id), i) in self._refused for i in p.ids)
        ]
        sure = [] if every else [p for p in found if p.same_check(txn)]
        return sorted(sure or found, key=lambda p: (
            not p.named_by(txn), abs((p.day - day).days), p.ids,
        ))

    def asks_again(self, txn: Any) -> bool:
        """It paid an invoice until one of the two was changed: a person
        says what it is now, no rule and no guess."""
        return int(txn.id) in self._was

    def needs_its_own_answer(self, txn: Any) -> bool:
        """What was picked last time is no answer for it. "CHECK 1046" says
        nothing of whom it was written to."""
        return self.asks_again(txn) or (
            self._on and int(txn.amount_cents or 0) < 0
            and _bank_no(txn) is not None)

    def keep_back(
        self, txns: Sequence[Any], target: Callable[[Any], str],
    ) -> None:
        """Which of these rows a rule (``target``) must not put, or leave,
        on the Retail P&L: the invoice is that money. **One payment is one
        bank row**: of three rents and one invoice of the same amount one
        waits, the nearest, and two are counted. Only where the bank names
        the check or the vendor: the amount alone keeps nothing back, so a
        store that never opens Reconcile has its rent counted. ``txns`` are
        all the rows of their amounts that no person answered. The row that
        was this payment before has it first, then one that waits already."""
        from api.Modules.BankSync.Services.categories import is_retail_name
        from api.Modules.BankSync.Services.reconcile import OneEach

        before, waiting, ruled = {}, {}, {}
        for txn in txns:
            fits = self.fits(txn)
            its_own = [p for p in fits if self._was.get(int(txn.id), set()) & {*p.ids}]
            found = its_own or [p for p in fits if p.named_by(txn)]
            if not found or not (its_own or is_retail_name(target(txn))):
                continue
            (before if its_own else ruled if txn.category_slug else waiting)[
                int(txn.id)] = [
                    (False, abs((p.day - bank_day(txn)).days), p.ids[0])
                    for p in found]
        shared = OneEach()
        for group in (before, waiting, ruled):
            shared.share(group)
        self._kept_back = set(shared.entry_of)

    def keeps_back(self, txn: Any) -> bool:
        return int(txn.id) in self._kept_back


def _is_open(txn: Any) -> bool:
    return (
        bool(txn.amount_cents) and txn.dismissed_at is None
        and (txn.status or "") != "void"
    )


# ── Joined ─────────────────────────────────────────────────


def _links_of(db: Session, txn_ids: Iterable[int]) -> dict[int, list[InvoiceBankLink]]:
    """bank row → the links that hold it."""
    ids = sorted({int(i) for i in txn_ids})
    out: dict[int, list[InvoiceBankLink]] = defaultdict(list)
    if ids:
        for link in db.query(InvoiceBankLink).filter(
            InvoiceBankLink.bank_transaction_id.in_(ids),
            InvoiceBankLink.state.in_(HELD),
        ).order_by(InvoiceBankLink.id):
            out[int(link.bank_transaction_id)].append(link)
    return out


def joined(db: Session, txn_ids: Iterable[int]) -> dict[int, Payment]:
    """bank row → the invoices it paid."""
    links = _links_of(db, txn_ids)
    if not links:
        return {}
    bills = {bill.id: bill for bill in _bills(db, PurchaseInvoice.id.in_(
        {int(link.invoice_id) for held in links.values() for link in held}))}
    return {
        txn_id: Payment(tuple(sorted(
            (bills[int(link.invoice_id)] for link in held),
            key=lambda bill: (bill.day, bill.id))))
        for txn_id, held in links.items()
    }


def bank_row_of(db: Session, invoice_id: int) -> BankTransaction | None:
    """The bank row that paid this invoice."""
    return (
        db.query(BankTransaction)
          .join(InvoiceBankLink, InvoiceBankLink.bank_transaction_id == BankTransaction.id)
          .filter(InvoiceBankLink.invoice_id == invoice_id,
                  InvoiceBankLink.state.in_(HELD))
          .first()
    )


def vendors_papers(
    db: Session, store_id: int, txn: Any, vendor_id: int,
) -> tuple[list[Bill], int]:
    """What a person ticks: the vendor's invoices that are not paid, of
    any age, and the ones paid by check or bank around the bank's day. The
    nearest to it, nearest first, and how many there are."""
    day = bank_day(txn)
    bills = _waiting(
        db, store_id, PurchaseInvoice.vendor_id == vendor_id,
        or_(PurchaseInvoice.status == "open", and_(
            _BANK_DAY >= day - timedelta(days=BACK_DAYS),
            _BANK_DAY <= day + timedelta(days=AHEAD_DAYS),
        )),
    )
    near = sorted(bills, key=lambda bill: abs((bill.bank_day - day).days))
    return near[:MOST_SHOWN], len(near)


def _tie(
    db: Session, txn: Any, invoices: Sequence[PurchaseInvoice], state: str,
) -> None:
    from api.Modules.BankSync.Services.categorize import categorize_transaction

    categorize_transaction(db, txn, SLUG, post_to_daily=False, match=False)
    old = {
        int(link.invoice_id): link for link in
        db.query(InvoiceBankLink).filter_by(bank_transaction_id=int(txn.id))
    }
    for invoice in invoices:
        link = old.get(int(invoice.id))
        if link is None:
            link = InvoiceBankLink(
                store_id=int(txn.store_id), bank_transaction_id=int(txn.id),
                invoice_id=int(invoice.id),
            )
            db.add(link)
        link.state = state
        if state == YES:
            _give(link, invoice, txn)
    for link in old.values():
        if link.state == AGAIN:
            db.delete(link)         # answered: it was these
    db.flush()


def _give(link: InvoiceBankLink, invoice: PurchaseInvoice, txn: Any) -> None:
    """The invoice was paid, on the bank's day and with its number, as far
    as nobody said it yet."""
    from api.Modules.Catalog.Services.invoices import put_payment

    number = _bank_no(txn)
    was_open = invoice.status != "paid"
    how, paid_on, check = invoice.paid_how, invoice.paid_on, invoice.check_number
    put_payment(invoice, {
        "status": "paid",
        "paid_how": how or ("bank" if number is None else "check"),
        "paid_on": paid_on or bank_day(txn),
        "check_number": check or ("" if number is None else str(number)),
    })
    link.gave_paid = was_open
    link.gave_how = "" if how else invoice.paid_how
    link.gave_on = None if paid_on else invoice.paid_on
    link.gave_number = "" if check else invoice.check_number


def _take_back(link: InvoiceBankLink, invoice: PurchaseInvoice) -> None:
    """What the yes wrote; what a person typed since stays."""
    from api.Modules.Catalog.Services.invoices import put_payment

    how = bool(link.gave_how) and invoice.paid_how == link.gave_how
    day = link.gave_on is not None and invoice.paid_on == link.gave_on
    number = invoice.check_number == link.gave_number
    if link.gave_paid:
        if how and day and number:
            put_payment(invoice, {"status": "open"})
        return
    if link.gave_number and number:
        invoice.check_number = ""
    if day:
        invoice.paid_on = None
    if how:
        invoice.paid_how = ""


def _let_go(
    db: Session, txn: Any, links: Sequence[InvoiceBankLink], state: str | None,
    *, take_back: bool,
) -> None:
    """The row has no invoice any more. ``state``: NO when a person said so
    (the two are not joined by themselves again), AGAIN when a person is to
    be asked, None when the row needs no answer."""
    for link in links:
        invoice = db.get(PurchaseInvoice, int(link.invoice_id))
        if take_back and invoice is not None:
            _take_back(link, invoice)
        if state is None:
            db.delete(link)
            continue
        link.state = state
        link.gave_paid, link.gave_on = False, None
        link.gave_how = link.gave_number = ""
    if txn.category_slug == SLUG:
        txn.category_slug = ""
        txn.matched_rule_id = None
    db.flush()


def hold(db: Session, store_id: int, txn: Any = None) -> bool:
    """Before a person gives a bank row another answer: a colleague may be
    joining it to its invoice. Waits for them and reads the row as they
    left it. False at a store without Purchases: nobody is."""
    if not on(db, store_id):
        return False
    lock_store(db, store_id)
    if txn is not None:
        db.refresh(txn)
    return True


def release(db: Session, txn: Any) -> None:
    """The row gets another category, or none (Undo). Called before
    either is written (``categorize.py``), with Purchases switched off
    too. Does nothing for a row without an invoice."""
    if (txn.category_slug or "") != SLUG:
        return
    lock_store(db, int(txn.store_id))
    links = _links_of(db, [int(txn.id)]).get(int(txn.id), [])
    _let_go(db, txn, links, NO, take_back=True)


# ── A person's answer ──────────────────────────────────────


def _dollars(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) / 100:,.2f}"


def _check(
    db: Session, txn: Any, invoices: Sequence[PurchaseInvoice],
) -> None:
    from api.Modules.BankSync.Services import engine
    from api.Modules.BankSync.Services.reconcile import (
        books_states, matching_enabled,
    )

    store_id = int(txn.store_id)
    states = (
        books_states(db, store_id, [txn])
        if matching_enabled(db, store_id) else None
    )
    answer = engine.answers(db, store_id, [txn], states)[int(txn.id)]
    if answer.kind == engine.VOID:
        raise JoinError("transaction_void", "The bank cancelled this transaction.")
    if answer.kind == engine.DISMISSED:
        raise JoinError(
            "transaction_dismissed",
            "This transaction was dismissed as already handled. Restore it first.")
    if answer.kind not in (
        engine.TO_REVIEW, engine.PL_LINE, engine.TAG,
    ) or answer.ach is not None:
        raise JoinError(
            "already_answered",
            "This transaction has another answer already. Undo that first.")
    for invoice in invoices:
        if invoice.paid_how == "cash":
            raise JoinError(
                "paid_in_cash",
                f'Invoice "{invoice.invoice_number}" was paid in cash. '
                "Change how it was paid first.")
        if bank_row_of(db, int(invoice.id)) is not None:
            raise JoinError(
                "invoice_taken",
                f'Invoice "{invoice.invoice_number}" has its bank '
                "transaction already.")
    if len({int(invoice.vendor_id) for invoice in invoices}) > 1:
        raise JoinError("one_vendor", "Pick the invoices of one vendor.")
    total, amount = (
        sum(int(i.total_cents) for i in invoices), -int(txn.amount_cents or 0),
    )
    if total != amount:
        raise JoinError(
            "amount_differs",
            f"The invoices come to {_dollars(total)} and the bank "
            f"transaction to {_dollars(amount)}.")


def join(
    db: Session, txn: Any, invoice_ids: Iterable[int],
) -> tuple[list[PurchaseInvoice], list[Any]]:
    """"Yes, this invoice." Returns the invoices, none when the row has
    them already, and the other rows a rule goes on with: they waited for
    one of these. Caller commits."""
    store_id, want = int(txn.store_id), sorted(set(invoice_ids))
    lock_store(db, store_id)
    db.refresh(txn)
    invoices = (
        db.query(PurchaseInvoice)
          .filter(PurchaseInvoice.store_id == store_id, PurchaseInvoice.id.in_(want))
          .order_by(PurchaseInvoice.id)
          .populate_existing()
          .all()
    )
    if len(invoices) != len(want):
        raise CatalogNotFoundError("Invoice not found.")
    _part(db, store_id, BankTransaction.id == int(txn.id))
    held = _links_of(db, [int(txn.id)]).get(int(txn.id), [])
    if sorted(int(link.invoice_id) for link in held) == want:
        return [], []
    _check(db, txn, invoices)
    bills = [bill_of(invoice) for invoice in invoices]
    _tie(db, txn, invoices, YES)
    return invoices, _rules_go_on(db, store_id, bills)


def refuse(db: Session, txn: Any) -> tuple[list[int], list[Any]]:
    """"No": the row is none of the invoices that fit it, whatever name it
    has: one tagged for the daily book and not entered there still asks. A
    rule that waited for the answer goes on. Returns those invoices, and
    the rows that ask about them now (``ask_again``). Caller commits."""
    from api.Modules.BankSync.Services import engine

    store_id = int(txn.store_id)
    lock_store(db, store_id)
    db.refresh(txn)
    if txn.category_slug == SLUG or not _is_open(txn):
        raise JoinError(
            "already_answered",
            "This transaction has another answer already. Undo that first.")
    ids = [
        i for p in Papers(db, store_id, [txn]).fits(txn, every=True)
        for i in p.ids
    ]
    known = set()
    for link in db.query(InvoiceBankLink).filter_by(bank_transaction_id=int(txn.id)):
        known.add(int(link.invoice_id))
        if link.state == AGAIN:
            link.state = NO
    db.add_all(
        InvoiceBankLink(
            store_id=store_id, bank_transaction_id=int(txn.id),
            invoice_id=i, state=NO,
        ) for i in ids if i not in known
    )
    db.flush()
    asked = ask_again(db, store_id)
    engine.release_rows(db, store_id, [int(txn.id)])
    return ids, asked


def _ruled_rows(db: Session, store_id: int, *filters: Any) -> list[Any]:
    """The rows a rule put on the Retail P&L by itself: no person said
    what they are."""
    from api.Modules.RetailPL.Services.expense_categories import PREFIX
    return [
        t for t in db.query(BankTransaction).filter(
            BankTransaction.store_id == store_id,
            BankTransaction.matched_rule_id.isnot(None),
            BankTransaction.category_slug.startswith(PREFIX, autoescape=True),
            *filters,
        ).order_by(BankTransaction.posted_at, BankTransaction.id)
        if _is_open(t)
    ]


def ask_again(db: Session, store_id: int, *filters: Any) -> list[Any]:
    """A rule put the row on the Retail P&L, and there is an invoice now
    that it may have paid: the money would count twice. So it goes back to
    Needs you, one row for each such payment (``Papers.keep_back``), and is
    returned. The daily book does the same with a check typed later
    (BankSync ``reconcile.ask_again``). Left alone: what a person picked,
    and a row whose rule is gone or says something else now (nothing could
    put it back). ``filters``: only these invoices. Caller commits."""
    from api.Modules.BankSync.Services import engine, reconcile
    from api.Modules.BankSync.Services.categorize import uncategorize_transaction

    if not on(db, store_id):
        return []
    amounts = {-p.cents for p in _payments(_waiting(db, store_id, *filters))}
    ruled = _ruled_rows(db, store_id, or_(
        BankTransaction.amount_cents.in_(amounts),
        BankTransaction.id.in_(
            db.query(InvoiceBankLink.bank_transaction_id).filter(
                InvoiceBankLink.store_id == store_id,
                InvoiceBankLink.state == AGAIN)),
    ))
    target = engine.rule_targets(db, store_id) if ruled else None
    ruled = [t for t in ruled if target and target(t) == t.category_slug]
    if not target or not ruled:
        return []
    papers = reconcile.plan_twins(db, store_id, reconcile.untagged_rows(
        db, store_id,
        BankTransaction.amount_cents.in_({int(t.amount_cents) for t in ruled}),
    ), target, ruled).papers
    back = [t for t in ruled if papers.keeps_back(t) or papers.asks_again(t)]
    for txn in back:
        uncategorize_transaction(db, txn)
    db.flush()
    return back


def _open_rows_near(db: Session, store_id: int, bills: Sequence[Bill]) -> list[Any]:
    """The unanswered rows these could have been the payment of, by day."""
    from api.Modules.BankSync.Services.reconcile import untagged_rows

    days = [bill.bank_day for bill in bills]
    return untagged_rows(
        db, store_id,
        BankTransaction.posted_at >= min(days) - timedelta(days=AHEAD_DAYS),
        BankTransaction.posted_at < max(days) + timedelta(days=BACK_DAYS + 1),
    )


def _rows_numbered(db: Session, store_id: int, bills: Sequence[Bill]) -> list[Any]:
    """Every unanswered row that may have the check number of one of
    these."""
    from api.Modules.BankSync.Services.reconcile import untagged_rows

    numbers = {bill.check for bill in bills if bill.check is not None}
    return untagged_rows(db, store_id, or_(*(
        BankTransaction.description.contains(str(n)) for n in sorted(numbers)
    ))) if numbers else []


def _rules_go_on(
    db: Session, store_id: int, bills: Sequence[Bill],
    forgot: Iterable[int] = (),
) -> list[Any]:
    """What a rule waited for (``Papers.keep_back``) may be gone: an
    unanswered row whose words name one of these, or whose invoice was
    deleted (``forgot``). Returns the rows tagged."""
    from api.Modules.BankSync.Services import engine

    return engine.release_rows(db, store_id, [*forgot, *(
        int(t.id) for t in _open_rows_near(db, store_id, bills)
        if any(Payment((b,)).named_by(t) for b in bills)
    )])


# ── By itself ──────────────────────────────────────────────


def _money_services_ask(db: Session, store_id: int, txns: Sequence[Any]) -> set[int]:
    """The rows a store's money services could want too: a person says
    whose it is."""
    from api.Modules.BankSync.Services import reconcile, return_checks
    from api.Modules.BankSync.Services.categories import money_services_on

    if not txns or not money_services_on(db, store_id):
        return set()
    checks = return_checks.CheckIndex(db, store_id, txns)
    entries = reconcile.CandidateIndex(db, store_id, txns)
    return {
        int(t.id) for t in txns
        if return_checks.looks_returned(t) or checks.fits(t) or entries.candidates(t)
    }


def join_sure(db: Session, store_id: int, txns: Sequence[Any]) -> int:
    """Join each of these untagged rows that is surely one check: its
    number and its amount, nothing else fits it, and no other row could be
    that check, one a rule took neither. So ``txns`` are ALL the untagged
    rows of their numbers, of any day. Returns how many."""
    txns = [t for t in txns if _is_open(t) and _bank_no(t) is not None]
    if not txns:
        return 0
    rivals = [*txns, *_ruled_rows(
        db, store_id,
        BankTransaction.amount_cents.in_({int(t.amount_cents) for t in txns}))]
    papers = Papers(db, store_id, rivals)
    fitting = {
        int(t.id): [p for p in papers.fits(t) if p.same_check(t)] for t in rivals
    }
    wanted = Counter(i for found in fitting.values() for p in found for i in p.ids)
    sure = [
        t for t in txns
        if len(fitting[int(t.id)]) == 1
        and all(wanted[i] == 1 for i in fitting[int(t.id)][0].ids)
    ]
    ask = _money_services_ask(db, store_id, sure)
    done = 0
    for txn in sure:
        if int(txn.id) not in ask:
            _tie(db, txn, [
                invoice for i in fitting[int(txn.id)][0].ids
                if (invoice := db.get(PurchaseInvoice, i)) is not None
            ], AUTO)
            done += 1
    return done


def _part(db: Session, store_id: int, *filters: Any) -> None:
    """A row lets go of its invoices when the bank cancelled it or gave it
    another amount, or when it has another name."""
    gone = [
        int(i) for (i,) in
        db.query(BankTransaction.id)
          .join(InvoiceBankLink, InvoiceBankLink.bank_transaction_id == BankTransaction.id)
          .join(PurchaseInvoice, PurchaseInvoice.id == InvoiceBankLink.invoice_id)
          .filter(
              BankTransaction.store_id == store_id,
              InvoiceBankLink.store_id == store_id,
              InvoiceBankLink.state.in_(HELD),
              *filters,
          )
          .group_by(
              BankTransaction.id, BankTransaction.status,
              BankTransaction.amount_cents, BankTransaction.category_slug)
          .having(or_(
              BankTransaction.status == "void",
              func.coalesce(BankTransaction.category_slug, "") != SLUG,
              func.sum(PurchaseInvoice.total_cents) != -BankTransaction.amount_cents,
          ))
    ]
    for txn_id, links in _links_of(db, gone).items():
        txn: Any = db.get(BankTransaction, txn_id)
        asks = _is_open(txn) and txn.category_slug == SLUG
        _let_go(db, txn, links, AGAIN if asks else None, take_back=True)


def after_sync(db: Session, store_id: int) -> int:
    """The bank's side moved (``engine.run``, which holds the store).
    Returns how many were joined by themselves. Caller commits."""
    from api.Modules.BankSync.Services.reconcile import untagged_rows

    _part(db, store_id)
    ask_again(db, store_id)
    return join_sure(db, store_id, untagged_rows(db, store_id))


# ── The invoice's side ─────────────────────────────────────


def _still_the_same(
    txn: Any, links: Sequence[InvoiceBankLink],
    invoices: Sequence[PurchaseInvoice],
) -> bool:
    by_itself = any(link.state == AUTO for link in links)
    return (
        len(invoices) == len(links)
        and sum(int(i.total_cents) for i in invoices) == -int(txn.amount_cents or 0)
        and len({int(i.vendor_id) for i in invoices}) == 1
        and all(i.status == "paid" and i.paid_how != "cash" for i in invoices)
        and not (by_itself and any(
            check_no(i.check_number) != _bank_no(txn) for i in invoices))
    )


def _held_rows(db: Session, invoice_ids: Iterable[int]) -> list[BankTransaction]:
    return (
        db.query(BankTransaction)
          .join(InvoiceBankLink, InvoiceBankLink.bank_transaction_id == BankTransaction.id)
          .filter(
              InvoiceBankLink.invoice_id.in_([int(i) for i in invoice_ids]),
              InvoiceBankLink.state.in_(HELD),
          )
          .distinct()
          .all()
    )


def _has_bank(db: Session, store_id: int) -> bool:
    return db.query(BankTransaction.id).filter_by(store_id=store_id).first() is not None


def forget(db: Session, invoice: PurchaseInvoice) -> list[int]:
    """It is about to be deleted, and nothing points at it any more. Its
    bank row goes by its rule, or asks a person when the check paid another
    one too. Returns the rows it was a question or an answer of, for
    ``follow``."""
    for txn in _held_rows(db, [int(invoice.id)]):
        _let_go(
            db, txn, _links_of(db, [int(txn.id)])[int(txn.id)], AGAIN,
            take_back=False)
    links = db.query(InvoiceBankLink).filter_by(invoice_id=int(invoice.id)).all()
    for link in links:
        db.delete(link)
    db.flush()                      # before the invoice they point at
    return [int(link.bank_transaction_id) for link in links]


def follow(
    db: Session, store_id: int, *, was: Sequence[Bill],
    now: Sequence[PurchaseInvoice], forgot: Iterable[int] = (),
) -> None:
    """Invoices were saved, paid, made not paid or deleted (``forgot``). A
    row whose money is not theirs any more asks again, and so does one a
    rule took before its invoice came; a check finds the invoice it paid,
    and a rule that waited for one of these goes on."""
    if not _has_bank(db, store_id):
        return
    db.flush()
    for txn in _held_rows(db, [int(i.id) for i in now]):
        links = _links_of(db, [int(txn.id)])[int(txn.id)]
        theirs = [
            invoice for link in links
            if (invoice := db.get(PurchaseInvoice, int(link.invoice_id))) is not None
        ]
        if not _still_the_same(txn, links, theirs):
            _let_go(db, txn, links, AGAIN, take_back=False)
    # Read again: one of another vendor now still has the old one's name.
    bills = [*was, *_bills(db, PurchaseInvoice.id.in_([int(i.id) for i in now]))]
    ask_again(db, store_id, PurchaseInvoice.vendor_id.in_(
        {bill.vendor_id for bill in bills}))
    join_sure(db, store_id, _rows_numbered(db, store_id, bills))
    _rules_go_on(db, store_id, bills, forgot)


# ── Written, and not in the bank yet ───────────────────────


def checks_not_seen(
    db: Session, store_id: int, today: date,
) -> list[tuple[Payment, bool]]:
    """The checks written to vendors that no bank row took yet, and
    whether that is late. Only from the day the store's first bank row
    came: an older check was never going to be seen."""
    first = db.query(func.min(BankTransaction.posted_at)).filter(
        BankTransaction.store_id == store_id).scalar()
    if first is None or not on(db, store_id):
        return []
    since = max(first.date(), today - timedelta(days=BACK_DAYS))
    return [
        (payment, today > payment.day + timedelta(days=LATE_DAYS))
        for payment in _payments(_waiting(
            db, store_id, PurchaseInvoice.status == "paid",
            PurchaseInvoice.paid_how == "check", PurchaseInvoice.paid_on >= since,
        ))
        if payment.cents > 0
    ]


__all__ = [
    "AGAIN", "AUTO", "HELD", "NO", "SLUG", "YES", "Bill", "JoinError", "Papers",
    "Payment", "after_sync", "ask_again", "bank_day", "bank_row_of", "bill_of",
    "check_no", "checks_not_seen",
    "follow", "forget", "hold", "join", "join_sure", "joined", "names_vendor", "on",
    "refuse", "release", "vendors_papers",
]
