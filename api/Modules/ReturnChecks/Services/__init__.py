"""ReturnChecks — Services."""
from datetime import date, time
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DailyBook.Models import DailyLineItem
from api.Modules.DailyBook.Services.line_items import (
    recompute_line_items_total,
)
from api.Modules.DailyBook.Services.locks import is_locked
from api.Modules.ReturnChecks.Models import (
    ReturnCheck, ReturnCheckPayment,
)
from api.Modules.ReturnChecks.Repositories import (
    find_batch, find_payment, find_return_check,
)
from api.Core.Clock import store_local_today, utc_now


class ReturnCheckNotFoundError(LookupError):
    pass


class ReturnCheckPaymentNotFoundError(LookupError):
    pass


class ReturnCheckStateError(ValueError):
    """Raised on illegal state transitions (e.g. marking a recovered
    row as loss without first reopening it)."""


class ReturnCheckDateError(ValueError):
    """The loss / fraud date can't be this day."""


class ReturnCheckBatchNotFoundError(LookupError):
    pass


class _Unset:
    """Marks a field the caller did not send, so an edit from a page
    that predates batches leaves the check's batch and routing /
    account number as they are instead of clearing them."""

    def __repr__(self) -> str:
        return "UNSET"


UNSET = _Unset()


@dataclass
class ReturnCheckWriteInput:
    bounced_on: date
    customer_name: str
    company_name: str
    check_number: str
    payer_bank: str
    amount: float
    return_check_fee: float = 0.0
    notes: str = ""
    batch_id: "int | None | _Unset" = UNSET
    routing_number: "str | _Unset" = UNSET
    account_number: "str | _Unset" = UNSET


def _apply_optional_fields(
    db: Session, row: ReturnCheck, store_id: int,
    payload: ReturnCheckWriteInput,
) -> None:
    """Batch and routing / account number, only when sent. A check in
    a batch takes the batch's returned date — the batch owns it."""
    if not isinstance(payload.routing_number, _Unset):
        row.routing_number = payload.routing_number.strip() or None
    if not isinstance(payload.account_number, _Unset):
        row.account_number = payload.account_number.strip() or None
    if not isinstance(payload.batch_id, _Unset):
        if payload.batch_id is None:
            row.batch_id = None
        else:
            batch = find_batch(db, store_id, payload.batch_id)
            if batch is None:
                raise ReturnCheckBatchNotFoundError(f"id={payload.batch_id}")
            row.batch_id = batch.id
    if row.batch_id is not None:
        batch = find_batch(db, store_id, int(row.batch_id))
        if batch is not None:
            row.bounced_on = batch.returned_on


def create_return_check(
    db: Session, *, store_id: int, created_by: int | None,
    payload: ReturnCheckWriteInput,
) -> ReturnCheck:
    """Insert a new ReturnCheck row in pending status. Caller commits."""
    row = ReturnCheck(
        store_id=store_id,
        bounced_on=payload.bounced_on,
        customer_name=payload.customer_name,
        company_name=payload.company_name,
        check_number=payload.check_number,
        payer_bank=payload.payer_bank,
        amount=float(payload.amount or 0),
        return_check_fee=float(payload.return_check_fee or 0),
        status="pending",
        notes=payload.notes,
        created_by=created_by,
    )
    _apply_optional_fields(db, row, store_id, payload)
    db.add(row)
    db.flush()
    return row


def update_return_check(
    db: Session, *, store_id: int, rc_id: int,
    payload: ReturnCheckWriteInput,
) -> ReturnCheck:
    """Edit the core fields. Status / status_changed_on stay
    out of this path — those flow through the dedicated transition
    helpers below — EXCEPT the payment-driven pending ↔ recovered
    flip: the amount owed is edited here, so the payments already
    recorded are re-checked against it (lowering it under what was
    paid recovers the check; raising a recovered one past what was
    paid reopens it). Loss / fraud are never touched.
    Cross-tenant lookups raise NotFound."""
    row = find_return_check(db, store_id, rc_id)
    if row is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    row.bounced_on = payload.bounced_on
    row.customer_name = payload.customer_name
    row.company_name = payload.company_name
    row.check_number = payload.check_number
    row.payer_bank = payload.payer_bank
    row.amount = float(payload.amount or 0)
    row.return_check_fee = float(payload.return_check_fee or 0)
    row.notes = payload.notes
    _apply_optional_fields(db, row, store_id, payload)
    db.flush()
    _maybe_auto_recover(db, row)
    _bank_side_changed(db, row.bank_transaction_id)
    db.flush()
    return row


def _bank_side_changed(db: Session, bank_transaction_id: int | None) -> None:
    """A check linked to a bank row changed or went: a row whose checks
    no longer add up to it is asked again (BankSync INVARIANTS
    "Returned checks")."""
    if bank_transaction_id is None:
        return
    from api.Modules.BankSync.Services.return_checks import unlink_if_changed
    unlink_if_changed(db, int(bank_transaction_id))


def delete_return_check(
    db: Session, *, store_id: int, rc_id: int,
) -> ReturnCheck:
    """Delete a check entered by mistake. Refused while it has
    paybacks: each payback is a line on that day's daily book (and a
    locked day can't change), so they are removed first, one by one,
    through ``delete_payment`` with its lock check. A loss / fraud
    check leaves the month it was written off in. Caller audits the
    snapshot and commits."""
    row = find_return_check(db, store_id, rc_id)
    if row is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    paybacks = db.query(ReturnCheckPayment).filter_by(return_check_id=rc_id).count()
    lines = db.query(DailyLineItem).filter_by(return_check_id=rc_id).count()
    if paybacks or lines:
        raise ReturnCheckStateError(
            "Remove this check's paybacks before deleting it.",
        )
    bank_row = row.bank_transaction_id
    db.delete(row)
    db.flush()
    _bank_side_changed(db, bank_row)
    db.flush()
    return row


def _set_status(
    db: Session, store_id: int, rc_id: int,
    *, target_status: str, allowed_from: tuple[str, ...],
    on: date | None = None,
) -> ReturnCheck:
    row = find_return_check(db, store_id, rc_id)
    if row is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    if row.status not in allowed_from:
        raise ReturnCheckStateError(
            f"Cannot move from {row.status} to {target_status}.",
        )
    today = store_local_today(db, store_id)
    if on is not None and on > today:
        raise ReturnCheckDateError("The date can't be in the future.")
    if on is not None and row.bounced_on and on < row.bounced_on:
        raise ReturnCheckDateError("The date can't be before the check came back.")
    row.status = target_status
    row.status_changed_on = on or today
    row.updated_at = utc_now()
    db.flush()
    return row


def mark_loss(
    db: Session, store_id: int, rc_id: int, *, on: date | None = None,
) -> ReturnCheck:
    """Move pending → loss. What is still unpaid of `amount` becomes
    the loss in the month of `on` (default today), which is the check's
    `status_changed_on`."""
    return _set_status(
        db, store_id, rc_id,
        target_status="loss", on=on,
        allowed_from=("pending",),
    )


def mark_fraud(
    db: Session, store_id: int, rc_id: int, *, on: date | None = None,
) -> ReturnCheck:
    """Move pending → fraud. Same accounting as loss; tracked
    distinctly for fraud reporting."""
    return _set_status(
        db, store_id, rc_id,
        target_status="fraud", on=on,
        allowed_from=("pending",),
    )


def reopen(db: Session, store_id: int, rc_id: int) -> ReturnCheck:
    """Reopen a written-off (loss / fraud) row back to pending — the
    "customer paid after we wrote it off" case. Clears
    status_changed_on so the row no longer contributes to any month's
    P&L until re-closed.

    A ``recovered`` check is deliberately NOT reopenable: recovery is
    payment-driven, so the way to undo it is to remove a payment
    (``delete_payment`` auto-reverts recovered → pending once the
    running total drops below the amount owed). Reopening a fully-paid
    check would strand it — pending but with no remaining balance to
    record against and no manual "mark recovered" path back.
    """
    row = find_return_check(db, store_id, rc_id)
    if row is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    if row.status not in ("loss", "fraud"):
        raise ReturnCheckStateError(
            f"Cannot reopen from status {row.status}. Recovered checks "
            f"are reverted by removing a payment.",
        )
    row.status = "pending"
    row.status_changed_on = None
    row.updated_at = utc_now()
    db.flush()
    return row


# ── Payments ────────────────────────────────────────────────────
#
# Each ``ReturnCheckPayment`` row mirrors one ``DailyLineItem
# (kind='return_payback')`` on its ``paid_on`` date. The shadow
# line item keeps the daily-book "Return Check Paid Back" total
# in sync without double-entry.
#
# We sync the line items via a recompute strategy rather than a
# 1:1 row reference: on every add/delete we wipe the line items
# linked to this return-check on the affected ``paid_on`` and
# re-insert from the surviving payments. That sidesteps the need
# for an FK column linking each payment to its specific line
# item, and survives bulk imports + manual SQL fixups.


@dataclass
class RecordPaymentInput:
    paid_on: date
    amount: float
    method: str = ""
    note: str = ""


# Default time-of-day stamped on the auto-generated DailyLineItem
# rows. The line items roll up into daily totals so the exact
# wall-clock doesn't matter — we just need a deterministic value
# so re-syncs are stable.
_DEFAULT_PAYBACK_TIME = time(9, 0)


def _refuse_locked_day(db: Session, rc: ReturnCheck, day: date) -> None:
    """A payment mirrors a line on the daily book of the day it was
    paid, and a locked day is view only — so a payment can't be
    added to or removed from it until the day is unlocked
    (DailyBook/INVARIANTS.md "Lock rules")."""
    if is_locked(db, int(rc.store_id), day):
        raise ReturnCheckStateError(
            f"The daily book for {day.isoformat()} is locked — unlock "
            "it before changing paybacks on that day.",
        )


def _resync_paybacks_for_day(
    db: Session, rc: ReturnCheck, report_date: date,
) -> None:
    """Wipe + re-create the DailyLineItem(kind='return_payback')
    rows for ``rc`` on ``report_date``, then re-derive the matching
    DailyReport total. Caller flushes / commits.
    """
    db.query(DailyLineItem).filter_by(
        return_check_id=rc.id,
        report_date=report_date,
        kind="return_payback",
    ).delete(synchronize_session=False)
    payments = (
        db.query(ReturnCheckPayment)
          .filter_by(return_check_id=rc.id, paid_on=report_date)
          .filter(ReturnCheckPayment.on_daily_book.isnot(False))
          .all()
    )
    note = f"Payback on {rc.customer_name}'s returned check"[:120]
    for p in payments:
        db.add(DailyLineItem(
            store_id=rc.store_id,
            report_date=p.paid_on,
            kind="return_payback",
            at_time=_DEFAULT_PAYBACK_TIME,
            amount=float(p.amount or 0.0),
            note=note,
            return_check_id=rc.id,
            created_by=p.created_by,
        ))
    db.flush()
    recompute_line_items_total(
        db, rc.store_id, report_date,
        kind="return_payback",
        daily_report_field="return_check_paid_back",
    )


def _maybe_auto_recover(
    db: Session, rc: ReturnCheck,
) -> None:
    """Auto-flip pending → recovered when payments meet the amount,
    or recovered → pending when a delete drops below it. Other
    closed statuses (loss / fraud) aren't touched — the cashier
    has to explicitly Reopen those before payments matter.

    Computes the running total via direct query rather than reading
    ``rc.recovered_total`` (the model property) because the parent
    ``rc.payments`` relationship doesn't auto-refresh after a flush
    that adds/removes a child row.
    """
    total = float(
        db.query(func.coalesce(func.sum(ReturnCheckPayment.amount_cents), 0) / 100.0)
          .filter_by(return_check_id=rc.id)
          .scalar() or 0.0
    )
    # Recovery target is the full balance owed — face amount plus the
    # returned-check fee — so a check stays pending until the fee is
    # paid off too.
    full = float(rc.total_due)
    if rc.status == "pending" and total >= full and full > 0:
        rc.status = "recovered"
        rc.status_changed_on = store_local_today(db, int(rc.store_id))
        rc.updated_at = utc_now()
    elif rc.status == "recovered" and total < full:
        rc.status = "pending"
        rc.status_changed_on = None
        rc.updated_at = utc_now()


def record_payment(
    db: Session, *, store_id: int, rc_id: int,
    created_by: int | None, payload: RecordPaymentInput,
) -> ReturnCheckPayment:
    """Insert a ReturnCheckPayment + the matching DailyLineItem,
    then re-derive the DailyReport total + parent status.

    Each installment is capped at ``rc.remaining`` so a cashier
    can't overpay; the legacy form enforced this at submit time
    and we match that. Caller commits the surrounding transaction.
    """
    rc = find_return_check(db, store_id, rc_id)
    if rc is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    if rc.status in ("loss", "fraud"):
        raise ReturnCheckStateError(
            f"Reopen the check before recording a payback "
            f"(current status: {rc.status}).",
        )
    amount = float(payload.amount or 0.0)
    if amount <= 0:
        raise ReturnCheckStateError("Payment amount must be > 0.")
    method = (payload.method or "").strip()[:20]
    # Only cash moves the drawer: money paid any other way goes to the
    # bank, so it never touches the daily book (or its lock).
    cash = method.lower() in ("", "cash")
    if cash:
        _refuse_locked_day(db, rc, payload.paid_on)
    # Direct query so the cap accounts for payments added in the
    # same session that haven't yet been reloaded into the
    # ``rc.payments`` relationship.
    existing = float(
        db.query(func.coalesce(func.sum(ReturnCheckPayment.amount_cents), 0) / 100.0)
          .filter_by(return_check_id=rc.id)
          .scalar() or 0.0
    )
    cap = max(0.0, float(rc.total_due) - existing)
    if cap <= 0:
        raise ReturnCheckStateError(
            "Return check is already fully recovered.",
        )
    amount = min(amount, cap)
    row = ReturnCheckPayment(
        return_check_id=rc.id,
        amount=amount,
        paid_on=payload.paid_on,
        payment_method=method,
        on_daily_book=cash,
        note=(payload.note or "").strip()[:200],
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    if cash:
        _resync_paybacks_for_day(db, rc, payload.paid_on)
    _maybe_auto_recover(db, rc)
    db.flush()
    return row


def delete_payment(
    db: Session, *, store_id: int, rc_id: int, payment_id: int,
) -> ReturnCheck:
    """Remove one installment + its matching DailyLineItem.

    If the parent was 'recovered' and the delete drops payments
    below the full amount, status reverts to 'pending'. Caller
    commits.
    """
    rc = find_return_check(db, store_id, rc_id)
    if rc is None:
        raise ReturnCheckNotFoundError(f"id={rc_id}")
    payment = find_payment(db, store_id, rc_id, payment_id)
    if payment is None:
        raise ReturnCheckPaymentNotFoundError(f"id={payment_id}")
    paid_on = payment.paid_on
    on_book = payment.on_daily_book is not False
    if on_book:
        _refuse_locked_day(db, rc, paid_on)
    db.delete(payment)
    db.flush()
    if on_book:
        _resync_paybacks_for_day(db, rc, paid_on)
    _maybe_auto_recover(db, rc)
    db.flush()
    return rc


__all__ = [
    "UNSET",
    "RecordPaymentInput",
    "ReturnCheckBatchNotFoundError",
    "ReturnCheckDateError",
    "ReturnCheckNotFoundError",
    "ReturnCheckPaymentNotFoundError",
    "ReturnCheckStateError",
    "ReturnCheckWriteInput",
    "create_return_check",
    "delete_payment",
    "delete_return_check",
    "mark_fraud",
    "mark_loss",
    "record_payment",
    "reopen",
    "update_return_check",
]
