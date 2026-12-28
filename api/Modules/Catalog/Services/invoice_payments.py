"""What the store owes its vendors, and one payment for several invoices.

A vendor is often paid with one check for the week's invoices, a credit
for goods sent back taken off. ``pay_invoices`` marks them paid in one
go, all or none: each carries the same day, way and check number. An
invoice need not be verified to be paid.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Core.Database.lock_store import lock_store
from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)
from api.Modules.Catalog.Services.invoices import put_payment


@dataclass(frozen=True)
class Owed:
    vendor_id: int
    vendor_name: str
    invoices: int
    total_cents: int
    # The first day one of them is due; None = none says.
    next_due: date | None


def owed_by_vendor(db: Session, store_id: int) -> list[Owed]:
    """Every vendor with an invoice not paid yet, the one due first on
    top."""
    rows = [
        Owed(int(vendor), str(name), int(count), int(cents or 0), due)
        for vendor, name, count, cents, due in
        db.query(
            Vendor.id, Vendor.name, func.count(PurchaseInvoice.id),
            func.sum(PurchaseInvoice.total_cents),
            func.min(PurchaseInvoice.due_date),
        )
        .join(PurchaseInvoice, PurchaseInvoice.vendor_id == Vendor.id)
        .filter(
            Vendor.store_id == store_id,
            PurchaseInvoice.store_id == store_id,
            PurchaseInvoice.is_to_pay,
        )
        .group_by(Vendor.id, Vendor.name)
    ]
    return sorted(rows, key=lambda row: (
        row.next_due or date.max, row.vendor_name.lower(), row.vendor_id,
    ))


def _these(
    db: Session, store_id: int, ids: list[int],
) -> list[PurchaseInvoice]:
    lock_store(db, store_id)
    found = (
        db.query(PurchaseInvoice)
          .filter(
              PurchaseInvoice.store_id == store_id,
              PurchaseInvoice.id.in_(set(ids)),
          )
          .order_by(PurchaseInvoice.invoice_date, PurchaseInvoice.id)
          .populate_existing()
          .all()
    )
    if len(found) != len(set(ids)):
        raise CatalogNotFoundError("Invoice not found.")
    return found


def pay_invoices(
    db: Session, store_id: int, ids: list[int], payment: dict[str, Any], *,
    total_cents: int | None = None,
) -> list[PurchaseInvoice]:
    """``total_cents``: what the person was told they come to. One
    corrected since came to something else: nothing is paid."""
    invoices = _these(db, store_id, ids)
    if len({invoice.vendor_id for invoice in invoices}) > 1:
        raise CatalogConflictError("Pay one vendor at a time.")
    for invoice in invoices:
        if invoice.status == "paid":
            raise CatalogConflictError(
                f'Invoice "{invoice.invoice_number}" is already paid.'
            )
    if total_cents is not None and total_cents != sum(
        int(invoice.total_cents) for invoice in invoices
    ):
        raise CatalogConflictError(
            "An invoice was changed meanwhile. Look at the total again."
        )
    for invoice in invoices:
        put_payment(invoice, {**payment, "status": "paid"})
    db.flush()
    return invoices


def unpay_invoices(
    db: Session, store_id: int, ids: list[int],
) -> list[PurchaseInvoice]:
    """They are not paid after all (Undo)."""
    invoices = _these(db, store_id, ids)
    for invoice in invoices:
        put_payment(invoice, {"status": "open"})
    db.flush()
    return invoices


__all__ = ["Owed", "owed_by_vendor", "pay_invoices", "unpay_invoices"]
