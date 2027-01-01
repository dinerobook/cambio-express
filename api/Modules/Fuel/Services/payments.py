"""Fuel — what the store owes the jobber (owner, 2026-12-15).

A branded station's card money does not reach the store's bank: the
jobber holds it and sets it against the fuel invoices. The owner: every
card the store takes, inside and at the pump ("saare cards"), so the
jobber holds the register's payment numbers that are a card (the Cards
line) or pay at the pump on Chart of accounts → Payment types, the
ready-made ones too. One card row per book day and payment number::

    net    = gross − fee        (fee: an optional box, empty = 0)
    due    = unpaid invoices − unpaid card rows' net + fees of their own

A fee may stand on its own (code NULL: a monthly fee, say); it adds to
what the store owes. A payment settles any mix of invoices (+), card
rows (−) and own fees (+); its amount is that sum. What a payment
settled is never open again; deleting the payment opens it again.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Core.Database import lock_store
from api.Modules.Fuel.Models import (
    FuelCardFee, FuelInvoice, FuelPayment, FuelPaymentItem,
)

INVOICE, CARD, FEE = "invoice", "card", "fee"
TEXT_MAX = {"payee": 80, "ref_no": 40, "bank": 80}


class FuelPaymentError(ValueError):
    """A payment or fee the book cannot take."""


class FuelPaymentChanged(FuelPaymentError):
    """What was ticked is not the amount the person saw (409)."""


class FuelPaymentNotFound(LookupError):
    """Not this store's payment or fee."""


@dataclass
class CardRow:
    day: date
    code: str
    name: str
    gross_cents: int
    fee_cents: int
    # The day was paid already and this is what changed since: its fee
    # went with that payment and cannot be set here.
    fee_locked: bool = False

    @property
    def net_cents(self) -> int:
        return self.gross_cents - self.fee_cents


@dataclass
class OwnFee:
    id: int
    day: date
    fee_cents: int
    note: str


def _jobber_codes(db: Session, store_id: int) -> dict[str, str]:
    """{payment number: its name in this store} the jobber holds."""
    from api.Modules.StoreBook.Services.payment_types import (
        CARD as INSIDE, PUMP, payment_places,
    )
    return {
        code: str(r.name or "")
        for code, r in payment_places(db, store_id).items()
        if str(r.place) in (INSIDE, PUMP)
    }


def _settled(
    db: Session, store_id: int,
) -> tuple[set[int], dict[tuple[date, str], int], set[int]]:
    """What payments settled: invoice ids, the card money settled per
    (day, payment number) in cents (net, summed: a late file can add to
    a day after it was paid, and only the rest is open again), and own
    fee ids."""
    invoices: set[int] = set()
    cards: dict[tuple[date, str], int] = {}
    fees: set[int] = set()
    for item in db.query(FuelPaymentItem).filter(FuelPaymentItem.store_id == store_id):
        if item.kind == INVOICE and item.invoice_id is not None:
            invoices.add(int(item.invoice_id))
        elif item.kind == CARD and item.day is not None and item.code:
            key = (item.day, str(item.code))
            # A card item is stored as minus its net.
            cards[key] = cards.get(key, 0) - int(item.amount_cents or 0)
        elif item.kind == FEE and item.fee_id is not None:
            fees.add(int(item.fee_id))
    return invoices, cards, fees


def paid_invoice_ids(db: Session, store_id: int) -> set[int]:
    """The invoices a payment settled."""
    return {
        int(i) for (i,) in db.query(FuelPaymentItem.invoice_id).filter(
            FuelPaymentItem.store_id == store_id,
            FuelPaymentItem.kind == INVOICE,
            FuelPaymentItem.invoice_id.isnot(None),
        )
    }


def card_rows(db: Session, store_id: int) -> list[CardRow]:
    """Every book day's card money the jobber holds, per payment number,
    with its fee; newest first."""
    from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
    from api.Modules.PosImport.Services.movement_ingest import is_day_report

    codes = _jobber_codes(db, store_id)
    if not codes:
        return []
    rows = (
        db.query(Msm.book_date, Msm.summary_sub_code_modifier, func.sum(Msm.summary_amount_cents))
        .filter(
            Msm.store_id == store_id,
            is_day_report(Msm),
            Msm.summary_code == "sales", Msm.summary_sub_code == "MOP",
            Msm.summary_sub_code_modifier.in_(list(codes)),
            Msm.book_date.isnot(None),
        )
        .group_by(Msm.book_date, Msm.summary_sub_code_modifier)
        .all()
    )
    fees = {
        (f.day, str(f.code)): int(f.fee_cents or 0)
        for f in db.query(FuelCardFee).filter(
            FuelCardFee.store_id == store_id, FuelCardFee.code.isnot(None),
        )
    }
    out = [
        CardRow(day=day, code=str(code), name=codes.get(str(code), ""),
                gross_cents=int(cents or 0), fee_cents=fees.get((day, str(code)), 0))
        for day, code, cents in rows
        if day is not None and int(cents or 0) != 0
    ]
    # Newest day first; within a day, payment numbers in number order.
    return sorted(out, key=lambda r: (
        -r.day.toordinal(), (0, int(r.code), r.code) if r.code.isdigit() else (1, 0, r.code),
    ))


def own_fees(db: Session, store_id: int) -> list[OwnFee]:
    return [
        OwnFee(id=int(f.id), day=f.day, fee_cents=int(f.fee_cents or 0), note=f.note or "")
        for f in db.query(FuelCardFee).filter(
            FuelCardFee.store_id == store_id, FuelCardFee.code.is_(None),
        ).order_by(FuelCardFee.day.desc(), FuelCardFee.id.desc())
    ]


@dataclass
class OpenItems:
    invoices: list[FuelInvoice]
    cards: list[CardRow]
    fees: list[OwnFee]

    @property
    def invoices_cents(self) -> int:
        from api.Modules.Fuel.Services.invoices import invoice_total_cents
        return sum(invoice_total_cents(i) for i in self.invoices)

    @property
    def cards_cents(self) -> int:
        return sum(r.net_cents for r in self.cards)

    @property
    def fees_cents(self) -> int:
        return sum(f.fee_cents for f in self.fees)

    @property
    def due_cents(self) -> int:
        return self.invoices_cents - self.cards_cents + self.fees_cents


def open_items(db: Session, store_id: int) -> OpenItems:
    """What no payment has settled yet."""
    paid_inv, paid_cards, paid_fees = _settled(db, store_id)
    invoices = [
        inv for inv in db.query(FuelInvoice).filter(FuelInvoice.store_id == store_id)
        .order_by(FuelInvoice.invoice_date.desc(), FuelInvoice.id.desc())
        if int(inv.id) not in paid_inv
    ]
    cards: list[CardRow] = []
    rows = {(r.day, r.code): r for r in card_rows(db, store_id)}
    for key, row in rows.items():
        settled = paid_cards.get(key)
        if settled is None:
            cards.append(row)
        elif row.net_cents != settled:
            # Paid, then the register's figure changed (a late file
            # re-booked the day): only the difference is open, with no
            # fee of its own (the fee went with the first payment).
            cards.append(CardRow(
                day=row.day, code=row.code, name=row.name,
                gross_cents=row.net_cents - settled, fee_cents=0,
                fee_locked=True,
            ))
    codes = _jobber_codes(db, store_id)
    lone = {
        (f.day, str(f.code)): int(f.fee_cents)
        for f in db.query(FuelCardFee).filter(
            FuelCardFee.store_id == store_id, FuelCardFee.code.isnot(None),
            FuelCardFee.fee_cents != 0,
        )
        if (f.day, str(f.code)) not in rows
    }
    for (day, code), settled in paid_cards.items():
        if lone.get((day, code)) == -settled:
            continue     # a fee paid with no card money left beside it
        if (day, code) not in rows and settled != 0 and code in codes:
            # Paid, and the register's figure is gone: give it back.
            cards.append(CardRow(
                day=day, code=code, name=codes[code],
                gross_cents=-settled, fee_cents=0, fee_locked=True,
            ))
    for (day, code), fee_cents in lone.items():
        # A fee whose card money is gone (the payment type was moved, a
        # corrected close): it still counts, so it is here to take off.
        if (day, code) not in paid_cards:
            cards.append(CardRow(
                day=day, code=code, name=codes.get(code, ""),
                gross_cents=0, fee_cents=fee_cents,
            ))
    cards.sort(key=lambda r: (
        -r.day.toordinal(), (0, int(r.code), r.code) if r.code.isdigit() else (1, 0, r.code),
    ))
    fees = [f for f in own_fees(db, store_id) if f.id not in paid_fees]
    return OpenItems(invoices=invoices, cards=cards, fees=fees)


def set_card_fee(
    db: Session, store_id: int, day: date, code: str, fee_cents: int, *,
    user_id: int | None,
) -> None:
    """The fee on one day's card row; 0 removes it. A settled row's fee
    cannot change."""
    lock_store(db, store_id)
    code = str(code or "").strip()
    if fee_cents < 0:
        raise FuelPaymentError("A fee cannot be below zero.")
    if (day, code) in _settled(db, store_id)[1]:
        raise FuelPaymentError("That card row is already paid. Undo its payment first.")
    row = db.query(FuelCardFee).filter_by(store_id=store_id, day=day, code=code).first()
    if fee_cents == 0 and row is not None:
        # Taking a fee off is always possible, its card money there or not.
        db.delete(row)
        db.flush()
        return
    if code not in _jobber_codes(db, store_id):
        raise FuelPaymentError("That payment number is not card money the jobber holds.")
    row_ = next(
        (r for r in card_rows(db, store_id) if r.day == day and r.code == code),
        None,
    )
    if row_ is None:
        raise FuelPaymentError("There is no card money on that day for that payment number.")
    if fee_cents > row_.gross_cents:
        raise FuelPaymentError("A fee cannot be more than the card money it comes off.")
    if fee_cents == 0:
        return
    if row is None:
        db.add(FuelCardFee(store_id=store_id, day=day, code=code,
                           fee_cents=fee_cents, updated_by=user_id))
    else:
        row.fee_cents, row.updated_by = fee_cents, user_id
    db.flush()


def add_own_fee(
    db: Session, store_id: int, day: date, fee_cents: int, note: str, *,
    user_id: int | None,
) -> FuelCardFee:
    if fee_cents <= 0:
        raise FuelPaymentError("Give the fee's amount.")
    fee = FuelCardFee(store_id=store_id, day=day, code=None, fee_cents=fee_cents,
                      note=note.strip()[:80], updated_by=user_id)
    db.add(fee)
    db.flush()
    return fee


def delete_own_fee(db: Session, store_id: int, fee_id: int) -> None:
    # One being paid at this moment is not deleted under its payment.
    lock_store(db, store_id)
    fee = db.get(FuelCardFee, fee_id)
    if fee is None or int(fee.store_id) != store_id or fee.code is not None:
        raise FuelPaymentNotFound("That fee was not found.")
    if fee_id in _settled(db, store_id)[2]:
        raise FuelPaymentError("That fee is already paid. Undo its payment first.")
    db.delete(fee)
    db.flush()


def create_payment(
    db: Session, store_id: int, body: dict[str, Any], *, user_id: int | None,
) -> FuelPayment:
    """Settle the open items named in ``body`` (``invoice_ids``,
    ``cards`` [{day, code}], ``fee_ids``); refused whole when one is not
    open, or when they no longer come to ``amount_cents``, the amount
    the person saw."""
    lock_store(db, store_id)
    open_ = open_items(db, store_id)
    invoices = {int(i.id): i for i in open_.invoices}
    cards = {(r.day, r.code): r for r in open_.cards}
    fees = {f.id: f for f in open_.fees}
    from api.Modules.Fuel.Services.invoices import invoice_total_cents

    payment = FuelPayment(store_id=store_id, pay_date=body["pay_date"], updated_by=user_id)
    for key, size in TEXT_MAX.items():
        setattr(payment, key, str(body.get(key) or "").strip()[:size])
    total = 0
    picked = 0
    for iid in body.get("invoice_ids") or []:
        inv = invoices.pop(int(iid), None)
        if inv is None:
            raise FuelPaymentError("An invoice in the payment is not open.")
        cents = invoice_total_cents(inv)
        payment.items.append(FuelPaymentItem(
            store_id=store_id, kind=INVOICE, invoice_id=int(iid), amount_cents=cents,
        ))
        total += cents
        picked += 1
    for c in body.get("cards") or []:
        row = cards.pop((c["day"], str(c["code"])), None)
        if row is None:
            raise FuelPaymentError("A card row in the payment is not open.")
        payment.items.append(FuelPaymentItem(
            store_id=store_id, kind=CARD, day=row.day, code=row.code,
            amount_cents=-row.net_cents,
        ))
        total -= row.net_cents
        picked += 1
    for fid in body.get("fee_ids") or []:
        fee = fees.pop(int(fid), None)
        if fee is None:
            raise FuelPaymentError("A fee in the payment is not open.")
        payment.items.append(FuelPaymentItem(
            store_id=store_id, kind=FEE, fee_id=fee.id, amount_cents=fee.fee_cents,
        ))
        total += fee.fee_cents
        picked += 1
    if picked == 0:
        raise FuelPaymentError("Tick at least one invoice, card row or fee.")
    seen = body.get("amount_cents")
    if seen is not None and int(seen) != total:
        raise FuelPaymentChanged(
            "What this payment settles has changed since you opened it. "
            "Look at the new amount, then save again.",
        )
    payment.amount_cents = total
    db.add(payment)
    db.flush()
    return payment


def delete_payment(db: Session, store_id: int, payment_id: int) -> FuelPayment:
    payment = db.get(FuelPayment, payment_id)
    if payment is None or int(payment.store_id) != store_id:
        raise FuelPaymentNotFound("That payment was not found.")
    db.delete(payment)
    db.flush()
    return payment


def list_payments(db: Session, store_id: int, search: str = "") -> Any:
    """The store's payments, newest first. ``search`` matches who was
    paid, the reference and the bank."""
    query = db.query(FuelPayment).filter(FuelPayment.store_id == store_id)
    needle = search.strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(or_(
            FuelPayment.payee.ilike(like), FuelPayment.ref_no.ilike(like),
            FuelPayment.bank.ilike(like),
        ))
    return query.order_by(FuelPayment.pay_date.desc(), FuelPayment.id.desc())


__all__ = [
    "CardRow", "FuelPaymentChanged", "FuelPaymentError", "FuelPaymentNotFound", "OpenItems", "OwnFee",
    "add_own_fee", "card_rows", "create_payment", "delete_own_fee",
    "delete_payment", "list_payments", "open_items", "own_fees",
    "paid_invoice_ids", "set_card_fee",
]
