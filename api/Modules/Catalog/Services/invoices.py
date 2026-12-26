"""Purchase invoices: the vendor's bill, line by line.

* A line was bought by the case or by the piece (``buy_unit``); its
  quantity and unit cost count that, ``units_per_case`` how many a case
  holds. Goods sent back (``is_return``) keep plus figures.
* Every item on it costs what the bill says from the bill's date on
  (``item_costs.py``).
* An item counted on the bill's own date: were these goods on the shelf
  by then, or did they come (or go back) after it? The person says it
  once (``CountQuestion``,
  ``came_after_count``), so stock never counts them twice. The answer
  is each line's own: an item added later is asked about alone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Query, Session, selectinload

from api.Core.Clock import utc_now
from api.Core.Database.lock_store import lock_store
from api.Core.Money import to_cents
from api.Core.Sorting import order_by_slug
from api.Modules.Catalog.Models import (
    INVOICE_STATUSES, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, CountQuestion,
)
from api.Modules.Catalog.Services.item_costs import (
    drop_invoice_costs, lines_by_family, settle_costs,
)
from api.Modules.Catalog.Services.items import live_vendor
from api.Modules.Catalog.Services.stock import counted_on_day

# Column slugs the invoice log sorts by (``?sort=``); anything else =
# newest invoice date first.
INVOICE_SORT_COLUMNS: dict[str, Any] = {
    "number": PurchaseInvoice.invoice_number,
    "date":   PurchaseInvoice.invoice_date,
    "due":    PurchaseInvoice.due_date,
    "status": PurchaseInvoice.status,
    "total":  (
        PurchaseInvoice.subtotal_cents + PurchaseInvoice.tax_cents
        + PurchaseInvoice.other_cents
    ),
}


def invoices_query(
    db: Session,
    store_id: int,
    *,
    vendor_id: int | None = None,
    status: str | None = None,
    q: str = "",
    sort: str = "",
    direction: str = "desc",
) -> Query:
    """Filtered invoice query for the shared ``paginate()`` helper,
    newest invoice date first unless ``sort`` names a column."""
    query = (
        db.query(PurchaseInvoice)
          .filter(PurchaseInvoice.store_id == store_id)
    )
    if vendor_id is not None:
        query = query.filter(PurchaseInvoice.vendor_id == vendor_id)
    if status is not None:
        query = query.filter(PurchaseInvoice.status == status)
    needle = q.strip()
    if needle:
        query = query.filter(
            PurchaseInvoice.invoice_number.ilike(f"%{needle}%")
        )
    return order_by_slug(
        query, INVOICE_SORT_COLUMNS, sort, direction,
        default=(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc()),
        tiebreak=(PurchaseInvoice.id.desc(),),
    )


def _invoice_number_taken(
    db: Session, store_id: int, vendor_id: int, invoice_number: str, *,
    exclude_id: int | None = None,
) -> bool:
    # The same bill typed "INV-1" and "inv-1" is one bill.
    q = db.query(PurchaseInvoice.id).filter(
        PurchaseInvoice.store_id == store_id,
        PurchaseInvoice.vendor_id == vendor_id,
        func.lower(PurchaseInvoice.invoice_number) == invoice_number.lower(),
    )
    if exclude_id is not None:
        q = q.filter(PurchaseInvoice.id != exclude_id)
    return q.first() is not None


def _build_lines(
    db: Session, store_id: int, lines: list[dict[str, Any]],
    before: Iterable[PurchaseInvoiceLine] = (),
) -> list[PurchaseInvoiceLine]:
    """``before``: the lines these replace. Goods that were on it stay on
    the shelf they went on, also when the item became a carton since."""
    shelf_was = {
        int(line.item_id): (line.shelf_item_id, line.shelf_units)
        for line in before if line.item_id is not None
    }
    wanted = {int(line["item_id"]) for line in lines if line.get("item_id")}
    items = {
        int(item.id): item for item in db.query(PriceBookItem).filter(
            PriceBookItem.store_id == store_id, PriceBookItem.id.in_(wanted),
        )
    }
    if wanted - set(items):
        raise CatalogNotFoundError("Item not found.")
    out: list[PurchaseInvoiceLine] = []
    for line in lines:
        item = items.get(int(line["item_id"])) if line.get("item_id") else None
        by_case = line.get("buy_unit") == "case"
        units = line.get("units_per_case") if by_case else None
        if by_case and item is not None and not units:
            raise CatalogConflictError(
                f'Type how many are in a case of "{item.name}".'
            )
        shelf, holds = shelf_was.get(int(item.id), (
            item.pack_of_item_id, item.pack_units,
        )) if item is not None else (None, None)
        quantity = float(line.get("quantity") or 1.0)
        unit_cost_cents = to_cents(line.get("unit_cost") or 0)
        line_total = line.get("line_total")
        out.append(PurchaseInvoiceLine(
            store_id=store_id,
            item_id=item.id if item is not None else None,
            item=item,
            shelf_item_id=shelf,
            shelf_units=holds if shelf is not None else None,
            description=str(line.get("description") or "").strip(),
            quantity=quantity,
            buy_unit="case" if by_case else "each",
            units_per_case=units,
            is_return=bool(line.get("is_return")),
            unit_cost_cents=unit_cost_cents,
            # The printed extended amount wins when keyed; otherwise
            # quantity × unit cost.
            line_total_cents=(
                to_cents(line_total) if line_total is not None
                else round(quantity * unit_cost_cents)
            ),
        ))
    return out


def _settled(invoice: PurchaseInvoice) -> dict[int, datetime | None]:
    """Shelf → what an earlier save said about the count."""
    return {
        line.shelf: line.came_after_count_at
        for line in invoice.lines if line.item is not None
    }


def _ask_about_the_count(
    db: Session, invoice: PurchaseInvoice, answer: bool | None,
    known: dict[int, datetime | None],
) -> None:
    """Some of its goods were counted on its own date: did they come
    after? ``known``: what an earlier save already settled."""
    fresh: dict[int, list[PurchaseInvoiceLine]] = {}
    for line in invoice.lines:
        if line.item is None:
            continue
        root = line.shelf
        line.came_after_count_at = known.get(root)
        if root not in known:
            fresh.setdefault(root, []).append(line)
    counted = counted_on_day(
        db, int(invoice.store_id), set(fresh), invoice.invoice_date,
    ) if fresh else {}
    if not counted:
        return
    if answer is None:
        raise CountQuestion(min(counted.values()), len(counted) - 1)
    now = utc_now()
    for root in counted:
        for line in fresh[root]:
            line.came_after_count_at = now if answer else None


def live_invoice(db: Session, store_id: int, invoice_id: int) -> PurchaseInvoice:
    """One invoice with its lines and their items, read in one go."""
    invoice = (
        db.query(PurchaseInvoice)
          .options(
              selectinload(PurchaseInvoice.lines)
              .selectinload(PurchaseInvoiceLine.item),
          )
          .filter_by(id=invoice_id, store_id=store_id)
          .populate_existing()
          .first()
    )
    if invoice is None:
        raise CatalogNotFoundError("Invoice not found.")
    return invoice


@dataclass
class Saved:
    """An invoice that was written, and the items that cost something
    else now."""

    invoice: PurchaseInvoice
    cost_changed: list[int] = field(default_factory=list)


def create_invoice(
    db: Session, store_id: int, fields: dict[str, Any], *,
    created_by: int | None, by_name: str = "",
) -> Saved:
    lock_store(db, store_id)
    vendor_id = int(
        live_vendor(db, store_id, int(fields["vendor_id"])).id
    )
    invoice_number = str(fields["invoice_number"]).strip()
    if not invoice_number:
        raise CatalogConflictError("Invoice number is required.")
    if _invoice_number_taken(db, store_id, vendor_id, invoice_number):
        raise CatalogConflictError(
            f'Invoice "{invoice_number}" already exists for this vendor.'
        )
    status = str(fields.get("status") or "open")
    if status not in INVOICE_STATUSES:
        raise CatalogConflictError("Unknown invoice status.")
    invoice = PurchaseInvoice(
        store_id=store_id,
        vendor_id=vendor_id,
        invoice_number=invoice_number,
        invoice_date=fields["invoice_date"],
        due_date=fields.get("due_date"),
        subtotal_cents=to_cents(fields.get("subtotal") or 0),
        tax_cents=to_cents(fields.get("tax") or 0),
        other_cents=to_cents(fields.get("other") or 0),
        status=status,
        # Not paid: it came out of nothing yet.
        paid_on=fields.get("paid_on") if status == "paid" else None,
        notes=str(fields.get("notes") or "").strip(),
        paid_from_register=(
            status == "paid" and bool(fields.get("paid_from_register"))
        ),
        created_by=created_by,
    )
    invoice.lines = _build_lines(db, store_id, fields.get("lines") or [])
    db.add(invoice)
    _ask_about_the_count(db, invoice, fields.get("came_after_count"), {})
    db.flush()
    return Saved(invoice, settle_costs(
        db, store_id, set(lines_by_family(invoice)), by_name=by_name,
        bill_id=int(invoice.id),
    ))


def update_invoice(
    db: Session, store_id: int, invoice_id: int,
    changes: dict[str, Any], *, by_name: str = "",
) -> Saved:
    """PATCH-style update. ``lines`` replaces the full set when
    present."""
    lock_store(db, store_id)
    invoice = live_invoice(db, store_id, invoice_id)
    # (vendor, number) is unique per store, so the duplicate check
    # runs on the pair the invoice ENDS UP with whenever either
    # side changes — moving an invoice to a vendor that already has
    # its number used to slip past and 500 on the constraint.
    vendor_id = int(invoice.vendor_id)
    number = str(invoice.invoice_number)
    if (
        changes.get("vendor_id") is not None
        # Its own vendor stays its vendor, deleted since or not.
        and int(changes["vendor_id"]) != vendor_id
    ):
        vendor_id = int(live_vendor(
            db, store_id, int(changes["vendor_id"]),
        ).id)
    if changes.get("invoice_number") is not None:
        number = str(changes["invoice_number"]).strip()
        if not number:
            raise CatalogConflictError("Invoice number is required.")
    if (
        (vendor_id, number)
        != (int(invoice.vendor_id), str(invoice.invoice_number))
        and _invoice_number_taken(
            db, store_id, vendor_id, number, exclude_id=invoice.id,
        )
    ):
        raise CatalogConflictError(
            f'Invoice "{number}" already exists for this vendor.'
        )
    invoice.vendor_id = vendor_id
    invoice.invoice_number = number
    known, was = _settled(invoice), lines_by_family(invoice)
    moved = changes.get("invoice_date") not in (None, invoice.invoice_date)
    if moved:
        invoice.invoice_date = changes["invoice_date"]
        known = {}
    if "due_date" in changes:
        invoice.due_date = changes["due_date"]
    for money_field in ("subtotal", "tax", "other"):
        if changes.get(money_field) is not None:
            setattr(
                invoice, f"{money_field}_cents",
                to_cents(changes[money_field]),
            )
    if changes.get("status") is not None:
        status = str(changes["status"])
        if status not in INVOICE_STATUSES:
            raise CatalogConflictError("Unknown invoice status.")
        invoice.status = status
        if status != "paid":
            # Not paid: it did not come out of the register either.
            invoice.paid_on = None
            invoice.paid_from_register = False
    if invoice.status == "paid" and "paid_on" in changes:
        invoice.paid_on = changes["paid_on"]
    if changes.get("notes") is not None:
        invoice.notes = str(changes["notes"]).strip()
    if changes.get("paid_from_register") is not None:
        invoice.paid_from_register = (
            invoice.status == "paid" and bool(changes["paid_from_register"])
        )
    if changes.get("lines") is not None:
        invoice.lines = _build_lines(
            db, store_id, changes["lines"], before=invoice.lines,
        )
    _ask_about_the_count(db, invoice, changes.get("came_after_count"), known)
    db.flush()
    # What this save changed nothing about is left alone.
    now = lines_by_family(invoice)
    return Saved(invoice, settle_costs(db, store_id, {
        root for root in {*was, *now} if moved or was.get(root) != now.get(root)
    }, by_name=by_name, bill_id=int(invoice.id)))


def delete_invoice(
    db: Session, store_id: int, invoice_id: int, *, by_name: str = "",
) -> PurchaseInvoice:
    lock_store(db, store_id)
    invoice = live_invoice(db, store_id, invoice_id)
    drop_invoice_costs(db, invoice, by_name)
    db.delete(invoice)
    db.flush()
    return invoice


__all__ = [
    "Saved", "create_invoice", "delete_invoice", "invoices_query",
    "live_invoice", "update_invoice",
]
