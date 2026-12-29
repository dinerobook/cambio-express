"""Fuel — the jobber's invoices (owner, 2026-12-15).

A store types each fuel delivery's invoice: date, payee, invoice and
bill-of-lading numbers, and one line per tank grade (net gallons, the
line's amount). The owner chose no fee / freight breakdown: the amount
typed is what the line costs, and the invoice's total is its lines.

An invoice's gallons are the Fuel book's Delivered for its date and
grade (``deliveries``), unless a person typed another number on the
day (a typed number is kept, as everywhere in the books). Cost per
gallon (``amount / net gallons``) is what the Retail P&L's fuel profit
and its over / short at cost read (``Services/cost.py``).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Core.Database import lock_store
from api.Modules.Fuel.Models import TANK, FuelInvoice, FuelInvoiceLine
from api.Modules.Fuel.Services.ready_grades import (
    GRADES_CHANGED, make_own, own_grades, stored_id,
)

TEXT_MAX = {"payee": 80, "invoice_no": 40, "bol_no": 40}
MAX_GALLONS = 1_000_000.0


class FuelInvoiceError(ValueError):
    """An invoice the book cannot take."""


class FuelInvoiceTwin(FuelInvoiceError):
    """The same number from the same payee is saved already (409)."""


class FuelInvoiceNotFound(LookupError):
    """Not this store's invoice."""


def get_invoice(db: Session, store_id: int, invoice_id: int) -> FuelInvoice:
    inv = db.get(FuelInvoice, invoice_id)
    if inv is None or int(inv.store_id) != store_id:
        raise FuelInvoiceNotFound("That fuel invoice was not found.")
    return inv


def invoice_total_cents(inv: FuelInvoice) -> int:
    return sum(int(line.amount_cents or 0) for line in inv.lines)


def invoice_gallons(inv: FuelInvoice) -> float:
    return round(sum(float(line.net_gallons or 0) for line in inv.lines), 3)


def cost_per_gallon_cents(amount_cents: int, gallons: float) -> int | None:
    """A line's cost per gallon in cents (rounded), None without gallons."""
    if gallons <= 0:
        return None
    # Half up, like the invoice popup: Python's round() goes to even
    # (262.5 -> 262), so the popup said $2.63 and the day $2.62.
    from decimal import ROUND_HALF_UP, Decimal
    return int(
        (Decimal(amount_cents) / Decimal(str(gallons)))
        .quantize(Decimal(1), rounding=ROUND_HALF_UP),
    )


def list_invoices(
    db: Session, store_id: int, *, q: str = "",
) -> Any:
    """The store's invoices, newest first, as a query for the list's
    paging. ``q`` matches the payee, invoice or bill-of-lading number."""
    query = db.query(FuelInvoice).filter(FuelInvoice.store_id == store_id)
    text = q.strip().lower()
    if text:
        like = f"%{text}%"
        query = query.filter(or_(
            func.lower(FuelInvoice.payee).like(like),
            func.lower(FuelInvoice.invoice_no).like(like),
            func.lower(FuelInvoice.bol_no).like(like),
        ))
    return query.order_by(FuelInvoice.invoice_date.desc(), FuelInvoice.id.desc())


def _clean_lines(
    db: Session, store_id: int, lines: list[dict[str, Any]],
    user_id: int | None,
) -> list[tuple[int, float, int]]:
    if not lines:
        raise FuelInvoiceError("An invoice needs at least one grade.")
    make_own(db, store_id, user_id)
    tanks = {
        int(g.id): g for g in own_grades(db, store_id) if g.kind == TANK
    }
    out: list[tuple[int, float, int]] = []
    seen: set[int] = set()
    for line in lines:
        gid = stored_id(db, store_id, int(line.get("grade_id") or 0))
        if gid == 0 and int(line.get("grade_id") or 0) < 0:
            raise FuelInvoiceError(GRADES_CHANGED)
        if gid not in tanks:
            raise FuelInvoiceError(
                "An invoice line must be one of the store's tank grades.",
            )
        if gid in seen:
            raise FuelInvoiceError(f"{tanks[gid].name} is on the invoice twice.")
        seen.add(gid)
        gallons = round(float(line.get("net_gallons") or 0), 3)
        if not 0 < gallons <= MAX_GALLONS:
            raise FuelInvoiceError(f"Give the gallons for {tanks[gid].name}.")
        cents = int(line.get("amount_cents") or 0)
        if cents < 0:
            raise FuelInvoiceError("An amount cannot be below zero.")
        out.append((gid, gallons, cents))
    return out


def _refuse_twin(
    db: Session, store_id: int, body: dict[str, Any], but: int | None,
) -> None:
    """The same number from the same payee is the same invoice: saved
    twice, its gallons and its amount would count twice."""
    number = str(body.get("invoice_no") or "").strip()[:TEXT_MAX["invoice_no"]]
    payee = str(body.get("payee") or "").strip()[:TEXT_MAX["payee"]]
    if not number:
        return
    twins = db.query(FuelInvoice).filter(
        FuelInvoice.store_id == store_id,
        func.lower(FuelInvoice.invoice_no) == number.lower(),
        func.lower(FuelInvoice.payee) == payee.lower(),
    )
    for twin in twins:
        if but is None or int(twin.id) != but:
            raise FuelInvoiceTwin(
                f"Invoice {number} is already saved, dated "
                f"{twin.invoice_date.isoformat()}.",
            )


def _apply(
    db: Session, inv: FuelInvoice, store_id: int, body: dict[str, Any],
    user_id: int | None,
) -> None:
    inv.invoice_date = body["invoice_date"]
    for key, size in TEXT_MAX.items():
        setattr(inv, key, str(body.get(key) or "").strip()[:size])
    lines = _clean_lines(db, store_id, list(body.get("lines") or []), user_id)
    inv.lines.clear()
    db.flush()
    for gid, gallons, cents in lines:
        inv.lines.append(FuelInvoiceLine(
            store_id=store_id, grade_id=gid, net_gallons=gallons,
            amount_cents=cents,
        ))


def create_invoice(
    db: Session, store_id: int, body: dict[str, Any], *, user_id: int | None,
) -> FuelInvoice:
    lock_store(db, store_id)
    _refuse_twin(db, store_id, body, None)
    inv = FuelInvoice(store_id=store_id, updated_by=user_id)
    db.add(inv)
    _apply(db, inv, store_id, body, user_id)
    db.flush()
    return inv


def _not_paid(db: Session, inv: FuelInvoice) -> None:
    from api.Modules.Fuel.Models import FuelPaymentItem
    if db.query(FuelPaymentItem.id).filter(
        FuelPaymentItem.invoice_id == inv.id,
    ).first() is not None:
        raise FuelInvoiceError(
            "That invoice is already paid. Undo its payment on the Payments tab first.",
        )


def update_invoice(
    db: Session, store_id: int, invoice_id: int, body: dict[str, Any], *,
    user_id: int | None,
) -> FuelInvoice:
    lock_store(db, store_id)
    inv = get_invoice(db, store_id, invoice_id)
    _not_paid(db, inv)
    _refuse_twin(db, store_id, body, invoice_id)
    _apply(db, inv, store_id, body, user_id)
    inv.updated_by = user_id
    db.flush()
    return inv


def delete_invoice(db: Session, store_id: int, invoice_id: int) -> str:
    lock_store(db, store_id)
    inv = get_invoice(db, store_id, invoice_id)
    _not_paid(db, inv)
    label = describe(inv)
    db.delete(inv)
    db.flush()
    return label


def describe(inv: FuelInvoice) -> str:
    """One line for the audit log."""
    return (
        f"{inv.invoice_date.isoformat()} {inv.payee or '-'} #{inv.invoice_no or '-'}: "
        f"{invoice_gallons(inv)} gal, {invoice_total_cents(inv)} cents"
    )


def deliveries(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, dict[int, tuple[float, int]]]:
    """Day → grade id → (net gallons, amount cents) the store's
    invoices dated between ``start`` and ``end`` delivered."""
    rows = (
        db.query(
            FuelInvoice.invoice_date, FuelInvoiceLine.grade_id,
            func.sum(FuelInvoiceLine.net_gallons),
            func.sum(FuelInvoiceLine.amount_cents),
        )
        .join(FuelInvoiceLine, FuelInvoiceLine.invoice_id == FuelInvoice.id)
        .filter(
            FuelInvoice.store_id == store_id,
            FuelInvoice.invoice_date >= start, FuelInvoice.invoice_date <= end,
        )
        .group_by(FuelInvoice.invoice_date, FuelInvoiceLine.grade_id)
        .all()
    )
    out: dict[date, dict[int, tuple[float, int]]] = {}
    for day, gid, gallons, cents in rows:
        out.setdefault(day, {})[int(gid)] = (
            round(float(gallons or 0), 3), int(cents or 0),
        )
    return out


def priced_gallons(
    db: Session, store_id: int, end: date,
) -> dict[date, dict[int, float]]:
    """``deliveries`` up to ``end``, only the gallons on a line with an
    amount: a line typed without one says nothing about the price."""
    out: dict[date, dict[int, float]] = {}
    for day, gid, gallons in (
        db.query(
            FuelInvoice.invoice_date, FuelInvoiceLine.grade_id,
            func.sum(FuelInvoiceLine.net_gallons),
        )
        .join(FuelInvoiceLine, FuelInvoiceLine.invoice_id == FuelInvoice.id)
        .filter(
            FuelInvoice.store_id == store_id, FuelInvoice.invoice_date <= end,
            FuelInvoiceLine.amount_cents > 0,
        )
        .group_by(FuelInvoice.invoice_date, FuelInvoiceLine.grade_id)
    ):
        out.setdefault(day, {})[int(gid)] = round(float(gallons or 0), 3)
    return out


__all__ = [
    "FuelInvoiceError", "FuelInvoiceNotFound", "cost_per_gallon_cents",
    "create_invoice", "delete_invoice", "deliveries", "describe",
    "get_invoice", "invoice_gallons", "invoice_total_cents", "list_invoices",
    "priced_gallons",
    "update_invoice",
]
