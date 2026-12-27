"""Purchase invoices: the vendor's bill, line by line.

* **An invoice counts once it is verified** (owner, 2026-12-26): a
  person compared it with the paper. Until then its goods are not in
  stock, its costs are not the items' and the Retail P&L waits for it;
  it is owed and can be paid all the same.
* Verified, every item on it costs what the bill says from the bill's
  date on (``item_costs.py``) and its goods are on the shelf
  (``invoice_lines.py``).
* **A verified invoice that is changed is to be verified again**: its
  vendor, number, date, tax, total or lines. How it was paid, its due
  date and its notes change nothing it counts. Changed and verified in
  one save it never stops counting.
* **The total is the paper's** once a person typed it; the lines may
  come to something else (shown, never blocked). Not typed, it is what
  the lines and the tax add up to.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Query, Session, contains_eager, selectinload

from api.Core.Clock import iso_or_none, utc_now
from api.Core.Database.lock_store import lock_store
from api.Core.Money import to_cents
from api.Core.Sorting import order_by_slug
from api.Modules.Catalog.Models import (
    INVOICE_STATUSES, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)
from api.Modules.Catalog.Services.invoice_lines import (
    build_lines, check_cases, make_new_items, off_the_shelves, put_on_shelves,
)
from api.Modules.Catalog.Services.item_costs import (
    drop_invoice_costs, lines_by_family, settle_costs, shared_on,
)
from api.Modules.Catalog.Services.items import live_vendor
from api.Modules.Catalog.Services.prices import decided_at

# Column slugs the invoice log sorts by (``?sort=``); anything else =
# newest invoice date first.
INVOICE_SORT_COLUMNS: dict[str, Any] = {
    "vendor": func.lower(Vendor.name),
    "date":   PurchaseInvoice.invoice_date,
    "due":    PurchaseInvoice.due_date,
    "total":  PurchaseInvoice.total_cents,
}

# The tabs of the invoice list; none = every invoice.
INVOICE_TABS: dict[str, Any] = {
    "to_verify": PurchaseInvoice.verified_at.is_(None),
    "not_paid":  PurchaseInvoice.status == "open",
    "cash":      PurchaseInvoice.paid_how == "cash",
    "check":     PurchaseInvoice.paid_how == "check",
    "bank":      PurchaseInvoice.paid_how == "bank",
}


def invoices_query(
    db: Session,
    store_id: int,
    *,
    vendor_id: int | None = None,
    tab: str = "",
    q: str = "",
    sort: str = "",
    direction: str = "desc",
) -> Query:
    """Filtered invoice query for the shared ``paginate()`` helper,
    newest invoice date first unless ``sort`` names a column."""
    query = (
        db.query(PurchaseInvoice)
          .join(Vendor, Vendor.id == PurchaseInvoice.vendor_id)
          .options(
              contains_eager(PurchaseInvoice.vendor),
              selectinload(PurchaseInvoice.lines),
          )
          .filter(PurchaseInvoice.store_id == store_id)
    )
    if vendor_id is not None:
        query = query.filter(PurchaseInvoice.vendor_id == vendor_id)
    if tab in INVOICE_TABS:
        query = query.filter(INVOICE_TABS[tab])
    needle = q.strip()
    if needle:
        query = query.filter(or_(
            PurchaseInvoice.invoice_number.ilike(f"%{needle}%"),
            PurchaseInvoice.check_number.ilike(f"%{needle}%"),
            Vendor.name.ilike(f"%{needle}%"),
        ))
    return order_by_slug(
        query, INVOICE_SORT_COLUMNS, sort, direction,
        default=(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc()),
        tiebreak=(PurchaseInvoice.id.desc(),),
    )


def tab_counts(db: Session, store_id: int) -> dict[str, int]:
    """How many invoices each tab has, ``all`` of them first."""
    row = db.query(
        func.count(PurchaseInvoice.id),
        *(func.sum(case((rule, 1), else_=0)) for rule in INVOICE_TABS.values()),
    ).filter(PurchaseInvoice.store_id == store_id).one()
    return dict(zip(("all", *INVOICE_TABS), (int(n or 0) for n in row)))


def count_to_verify(db: Session, store_id: int) -> int:
    return db.query(PurchaseInvoice.id).filter(
        PurchaseInvoice.store_id == store_id, INVOICE_TABS["to_verify"],
    ).count()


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
    # This save verified it, or it is to be verified again since.
    verified_now: bool = False
    taken_back: bool = False


def lines_cents(invoice: PurchaseInvoice) -> int:
    """What the lines add up to, goods sent back taken off."""
    return sum(line.signed_cents for line in invoice.lines)


def _put_money(invoice: PurchaseInvoice, changes: dict[str, Any]) -> None:
    total = int(invoice.total_cents)
    if changes.get("tax") is not None:
        invoice.tax_cents = to_cents(changes["tax"])
    if "paper_total" in changes:
        invoice.total_typed = changes["paper_total"] is not None
        total = to_cents(changes["paper_total"])
    invoice.other_cents = 0
    invoice.subtotal_cents = (
        total - int(invoice.tax_cents or 0) if invoice.total_typed
        else lines_cents(invoice)
    )


def put_payment(invoice: PurchaseInvoice, changes: dict[str, Any]) -> None:
    """How it was paid. Not paid = it came out of nothing yet; only cash
    comes from the register, only a check has a number."""
    status = str(changes.get("status") or invoice.status or "open")
    if status not in INVOICE_STATUSES:
        raise CatalogConflictError("Unknown invoice status.")
    invoice.status = status
    if status != "paid":
        invoice.paid_on = None
        invoice.paid_how = invoice.check_number = ""
        invoice.paid_from_register = False
        return
    if "paid_on" in changes:
        invoice.paid_on = changes["paid_on"]
    if changes.get("paid_from_register") is not None:
        invoice.paid_from_register = bool(changes["paid_from_register"])
    if changes.get("paid_how"):
        invoice.paid_how = changes["paid_how"]
    elif invoice.paid_from_register and not invoice.paid_how:
        invoice.paid_how = "cash"
    if changes.get("check_number") is not None:
        invoice.check_number = str(changes["check_number"]).strip()
    if invoice.paid_how != "cash":
        invoice.paid_from_register = False
    if invoice.paid_how != "check":
        invoice.check_number = ""


def _paper(invoice: PurchaseInvoice) -> tuple[Any, ...]:
    """What was compared with the paper. Another order of the lines is
    the same paper, and so is an item's new name."""
    return (
        int(invoice.vendor_id), str(invoice.invoice_number),
        invoice.invoice_date, int(invoice.tax_cents or 0),
        int(invoice.total_cents),
        sorted((
            int(line.item_id or 0), str(line.new_code or ""),
            "" if line.item_id else str(line.description or ""),
            float(line.quantity or 0), str(line.buy_unit),
            int(line.units_per_case or 0), bool(line.is_return),
            int(line.unit_cost_cents or 0), int(line.line_total_cents or 0),
        ) for line in invoice.lines),
    )


def _verify(
    db: Session, invoice: PurchaseInvoice, by_name: str,
    answer: bool | None, *, moved: bool = False,
) -> list[PriceBookItem]:
    """The items it made."""
    made = make_new_items(db, invoice, by_name)
    check_cases(invoice)
    put_on_shelves(db, invoice, answer, moved=moved)
    invoice.verified_at = utc_now()
    invoice.verified_by_name = by_name[:120]
    if invoice.first_verified_at is None:
        invoice.first_verified_at = invoice.verified_at
    return made


def _new_prices(items: list[PriceBookItem]) -> None:
    """The price of a new item was typed on the invoice, beside what the
    item costs there: it is decided."""
    for item in items:
        item.price_cost_cents = decided_at(item, int(item.cost_cents or 0))


def _take_back(invoice: PurchaseInvoice, *, undone: bool) -> None:
    """To be verified again. ``undone``: the person pressed Undo; was it
    the first time, it is as if it never was verified."""
    if undone and invoice.first_verified_at == invoice.verified_at:
        invoice.first_verified_at = None
        off_the_shelves(invoice)
    invoice.verified_at = None
    invoice.verified_by_name = ""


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
    invoice = PurchaseInvoice(
        store_id=store_id,
        vendor_id=vendor_id,
        invoice_number=invoice_number,
        invoice_date=fields["invoice_date"],
        due_date=fields.get("due_date"),
        notes=str(fields.get("notes") or "").strip(),
        created_by=created_by,
        created_by_name=by_name[:120],
    )
    put_payment(invoice, fields)
    invoice.lines = build_lines(db, store_id, fields.get("lines") or [])
    _put_money(invoice, fields)
    db.add(invoice)
    if not fields.get("verify"):
        db.flush()
        return Saved(invoice)
    made = _verify(db, invoice, by_name, fields.get("came_after_count"))
    db.flush()
    changed_costs = settle_costs(
        db, store_id, set(lines_by_family(invoice)), by_name=by_name,
        bill_id=int(invoice.id),
    )
    _new_prices(made)
    return Saved(invoice, changed_costs, verified_now=True)


def update_invoice(
    db: Session, store_id: int, invoice_id: int,
    changes: dict[str, Any], *, by_name: str = "",
    seen_at: str | None = None,
) -> Saved:
    """PATCH-style update. ``lines`` replaces the full set when
    present. ``verify``: True = it matches the paper, False = take that
    back, None = a plain save (a changed one is to be verified again).
    ``seen_at``: the ``updated_at`` the person's page was opened at. One
    changed since is refused: the page would put back what it was."""
    lock_store(db, store_id)
    invoice = live_invoice(db, store_id, invoice_id)
    if seen_at is not None and seen_at != iso_or_none(invoice.updated_at):
        raise CatalogConflictError(
            "This invoice was changed meanwhile. Open it again to see it "
            "as it is now."
        )
    # A changed line alone does not touch the invoice's own row.
    invoice.updated_at = utc_now()
    counted = invoice.verified_at is not None
    was = lines_by_family(invoice) if counted else {}
    paper = _paper(invoice)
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
    moved = changes.get("invoice_date") not in (None, invoice.invoice_date)
    if moved:
        invoice.invoice_date = changes["invoice_date"]
    if "due_date" in changes:
        invoice.due_date = changes["due_date"]
    if changes.get("notes") is not None:
        invoice.notes = str(changes["notes"]).strip()
    put_payment(invoice, changes)
    if changes.get("lines") is not None:
        invoice.lines = build_lines(
            db, store_id, changes["lines"], before=invoice.lines,
        )
    _put_money(invoice, changes)

    changed = _paper(invoice) != paper
    verify = changes.get("verify")
    verified_now = bool(verify) and (changed or not counted)
    made: list[PriceBookItem] = []
    if verified_now:
        made = _verify(
            db, invoice, by_name, changes.get("came_after_count"), moved=moved,
        )
    elif counted and (changed or verify is False):
        _take_back(invoice, undone=not changed)
    if moved and invoice.verified_at is None:
        off_the_shelves(invoice)
    db.flush()
    # What this save changed nothing about is left alone.
    now = lines_by_family(invoice) if invoice.verified_at is not None else {}
    other = {
        root for root in {*was, *now} if moved or was.get(root) != now.get(root)
    }
    # One that is not on this invoice itself goes on as it is.
    other |= shared_on(db, int(invoice.id), other) & {*was, *now}
    changed_costs = settle_costs(
        db, store_id, other, by_name=by_name, bill_id=int(invoice.id),
    )
    _new_prices(made)
    return Saved(
        invoice, changed_costs, verified_now=verified_now,
        taken_back=counted and invoice.verified_at is None,
    )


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
    "INVOICE_TABS", "Saved", "count_to_verify", "create_invoice",
    "delete_invoice", "invoices_query", "lines_cents", "live_invoice",
    "put_payment", "tab_counts", "update_invoice",
]
