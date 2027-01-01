"""Purchase invoices: the vendor's bill, line by line.

* **An invoice counts once it is verified** (owner, 2026-12-26): a
  person compared it with the paper. Until then its goods are not in
  stock, its costs are not the items' and the Retail P&L waits for it;
  it is owed and can be paid all the same.
* Verified, every item on it costs what the bill says from the bill's
  date on (``item_costs.py``) and its goods are in the stock
  (``invoice_lines.put_in_stock``). Both hear it once: corrected or deleted
  later, an invoice moves no cost and no stock, only what the
  store owes and its Retail P&L (owner, 2026-12-28). So does a retail
  price somebody typed on a line (``invoice_lines.put_prices``).
* **A verified invoice that is changed is to be verified again**: its
  vendor, number, date, tax, total or lines. How it was paid, its due
  date and its notes change nothing it counts. Changed and verified in
  one save it never stops counting.
* **The same paper is not typed twice**: one with the same number is
  refused, one that looks like it is asked about (``_ask_if_same``).
* **Paid from the register's cash, it is in the Daily book** on the day
  it was paid, verified or not (owner, 2026-12-29): whatever changes
  that says so to ``StoreBook/Services/cash_purchases.py``.
* **Paid by check or bank, its bank row is joined to it** on Money →
  Reconcile (``bank_rows.py``): every save, payment and delete says so
  there (``follow``).
* **The total is the paper's** once a person typed it; the lines may
  come to something else (shown, never blocked). Not typed, it is what
  the lines and the tax add up to.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from unicodedata import normalize

from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Query, Session, selectinload

from api.Core.Clock import iso_or_none, utc_now
from api.Core.Database.lock_store import lock_store
from api.Core.Money import to_cents
from api.Core.Sorting import order_by_slug
from api.Modules.Catalog.Models import (
    INVOICE_STATUSES, ItemCost, PriceBookItem, PurchaseInvoice,
    PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services import bank_rows
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, SameInvoiceQuestion,
)
from api.Modules.Catalog.Services.invoice_lines import (
    build_lines, check_cases, going_in, make_new_items, put_in_stock,
    put_prices,
)
from api.Modules.Catalog.Services.item_costs import put_costs
from api.Modules.Catalog.Services.items import live_vendor
from api.Modules.Catalog.Services.prices import decided_at
from api.Modules.StoreBook.Services.cash_purchases import (
    cash_part, follow_invoices,
)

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
    "not_paid":  PurchaseInvoice.is_to_pay,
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
    start: date | None = None,
    end: date | None = None,
    sort: str = "",
    direction: str = "desc",
) -> Query:
    """Filtered invoice query for the shared ``paginate()`` helper,
    newest invoice date first unless ``sort`` names a column."""
    needle = q.strip()
    query = (
        db.query(PurchaseInvoice)
          .options(
              selectinload(PurchaseInvoice.vendor),
              selectinload(PurchaseInvoice.lines),
          )
          .filter(PurchaseInvoice.store_id == store_id)
    )
    # Only when it is asked about: the count of a long list reads the
    # index alone then.
    if needle or sort.strip() == "vendor":
        # Its own store said too: else every store's vendors are read.
        query = query.join(Vendor, and_(
            Vendor.id == PurchaseInvoice.vendor_id, Vendor.store_id == store_id,
        ))
    if vendor_id is not None:
        query = query.filter(PurchaseInvoice.vendor_id == vendor_id)
    if tab in INVOICE_TABS:
        query = query.filter(INVOICE_TABS[tab])
    if start is not None:
        query = query.filter(PurchaseInvoice.invoice_date >= start)
    if end is not None:
        query = query.filter(PurchaseInvoice.invoice_date <= end)
    if needle:
        query = query.filter(or_(
            PurchaseInvoice.invoice_number.icontains(needle, autoescape=True),
            PurchaseInvoice.check_number.icontains(needle, autoescape=True),
            Vendor.name.icontains(needle, autoescape=True),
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


# What a paper prints before its number. A single n only as in "N° 12".
_WORDS = "invoice|inv|bill|number|num|no"


def _bare(number: str) -> str:
    """A number without what one person types and the next leaves out:
    "INV-0012", "Invoice 12" and "#12" of a vendor may be one paper."""
    # "Nº" and "№" are "No".
    bare = re.sub(r"[\W_]+", " ", normalize("NFKC", number).lower()).lstrip()
    bare = re.sub(rf"^(?:(?:{_WORDS}|n) )+(?=.)", "", bare)
    bare = re.sub(rf"^(?:(?:{_WORDS}) ?)+(?=\d)", "", bare).replace(" ", "")
    return re.sub(r"(?<!\d)0+(?=\d)", "", bare)


def _ask_if_same(
    db: Session, invoice: PurchaseInvoice, *, numbered: bool, summed: bool,
) -> None:
    """The same paper typed twice counts twice. One of this vendor that
    has the same number but for its marks and zeros (``numbered``: this
    save gave it its number), or another number and the same date and
    total (``summed``), is asked about."""
    others = db.query(
        PurchaseInvoice.id, PurchaseInvoice.invoice_number,
        PurchaseInvoice.invoice_date, PurchaseInvoice.total_cents,
    ).filter(
        PurchaseInvoice.store_id == invoice.store_id,
        PurchaseInvoice.vendor_id == invoice.vendor_id,
        PurchaseInvoice.id != invoice.id,
    ).order_by(PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc())
    number, total = _bare(str(invoice.invoice_number)), int(invoice.total_cents)
    for row_id, theirs, day, cents in others:
        if (numbered and number and _bare(theirs) == number) or (
            summed and total and (day, int(cents)) == (invoice.invoice_date, total)
        ):
            raise SameInvoiceQuestion(int(row_id), str(theirs), day, int(cents))


def live_invoice(db: Session, store_id: int, invoice_id: int) -> PurchaseInvoice:
    """One invoice with its lines and their items, read in one go."""
    invoice = (
        db.query(PurchaseInvoice)
          .options(
              selectinload(PurchaseInvoice.lines)
              .selectinload(PurchaseInvoiceLine.item)
              .selectinload(PriceBookItem.price_group),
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
    """An invoice that was written, the items that cost something else
    now, and the ones that have another retail price."""

    invoice: PurchaseInvoice
    cost_changed: list[int] = field(default_factory=list)
    prices_changed: list[int] = field(default_factory=list)
    # This save verified it, or it is to be verified again since.
    verified_now: bool = False
    taken_back: bool = False
    # The days whose Cash Purchases in the Daily book this save changed.
    book_days: list[date] = field(default_factory=list)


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
            bool(line.store_use),
            int(line.unit_cost_cents or 0), int(line.discount_cents or 0),
            int(line.line_total_cents or 0),
        ) for line in invoice.lines),
    )


def _verify(
    db: Session, invoice: PurchaseInvoice, by_name: str,
    answer: bool | None,
) -> tuple[list[int], list[int]]:
    """The price book and the stock hear what it says, once for each
    line. Which items cost something else now, and which have another
    price."""
    made = make_new_items(db, invoice, by_name)
    check_cases(invoice)
    fresh = going_in(invoice)
    put_in_stock(db, invoice, fresh, answer)
    invoice.verified_at = utc_now()
    invoice.verified_by_name = by_name[:120]
    if invoice.first_verified_at is None:
        invoice.first_verified_at = invoice.verified_at
    changed = put_costs(db, invoice, fresh, by_name)
    for item in made:
        # Its price was typed on the invoice, beside what it costs there:
        # it is decided.
        item.price_cost_cents = decided_at(item, int(item.cost_cents or 0))
    return changed, put_prices(db, fresh, by_name)


def create_invoice(
    db: Session, store_id: int, fields: dict[str, Any], *,
    created_by: int | None, by_name: str = "", may_price: bool = True,
) -> Saved:
    """``may_price``: this person may give an item another price."""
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
    invoice.lines = build_lines(
        db, store_id, fields.get("lines") or [], may_price=may_price,
    )
    _put_money(invoice, fields)
    db.add(invoice)
    db.flush()
    if not fields.get("another_paper"):
        _ask_if_same(db, invoice, numbered=True, summed=True)
    saved = Saved(invoice)
    if fields.get("verify"):
        saved.cost_changed, saved.prices_changed = _verify(
            db, invoice, by_name, fields.get("came_after_count"),
        )
        saved.verified_now = True
    saved.book_days = follow_invoices(
        db, store_id, was=[], now=[cash_part(invoice)],
    )
    bank_rows.follow(db, store_id, was=[], now=[invoice])
    return saved


def update_invoice(
    db: Session, store_id: int, invoice_id: int,
    changes: dict[str, Any], *, by_name: str = "",
    seen_at: str | None = None, may_price: bool = True,
) -> Saved:
    """PATCH-style update. ``lines`` replaces the full set when
    present. ``verify``: it matches the paper; without it a verified one
    that changed is to be verified again.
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
    paper, cash = _paper(invoice), cash_part(invoice)
    bill = bank_rows.bill_of(invoice)
    numbered = (int(invoice.vendor_id), str(invoice.invoice_number))
    summed = (int(invoice.vendor_id), invoice.invoice_date, int(invoice.total_cents))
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
    if changes.get("invoice_date") is not None:
        invoice.invoice_date = changes["invoice_date"]
    if "due_date" in changes:
        invoice.due_date = changes["due_date"]
    if changes.get("notes") is not None:
        invoice.notes = str(changes["notes"]).strip()
    put_payment(invoice, changes)
    if changes.get("lines") is not None:
        invoice.lines = build_lines(
            db, store_id, changes["lines"], before=invoice.lines,
            may_price=may_price,
        )
    _put_money(invoice, changes)
    if not changes.get("another_paper"):
        _ask_if_same(
            db, invoice, numbered=numbered != (vendor_id, number),
            summed=summed != (
                vendor_id, invoice.invoice_date, int(invoice.total_cents),
            ),
        )

    changed = _paper(invoice) != paper
    verified_now = bool(changes.get("verify")) and (changed or not counted)
    changed_costs: list[int] = []
    prices_changed: list[int] = []
    if verified_now:
        changed_costs, prices_changed = _verify(
            db, invoice, by_name, changes.get("came_after_count"),
        )
    elif counted and changed:
        # Out of the Retail P&L till then. The stock and the price book
        # stay as they are.
        invoice.verified_at = None
        invoice.verified_by_name = ""
    db.flush()
    bank_rows.follow(db, store_id, was=[bill], now=[invoice])
    return Saved(
        invoice, changed_costs, prices_changed, verified_now=verified_now,
        taken_back=counted and invoice.verified_at is None,
        book_days=follow_invoices(
            db, store_id, was=[cash], now=[cash_part(invoice)],
        ),
    )


def delete_invoice(
    db: Session, store_id: int, invoice_id: int,
) -> Saved:
    """The stock and the price book stay as they are."""
    lock_store(db, store_id)
    invoice = live_invoice(db, store_id, invoice_id)
    db.query(ItemCost).filter_by(invoice_id=invoice.id).update(
        {ItemCost.invoice_id: None}, synchronize_session=False)
    cash, bill = cash_part(invoice), bank_rows.bill_of(invoice)
    forgot = bank_rows.forget(db, invoice)
    db.delete(invoice)
    db.flush()
    bank_rows.follow(db, store_id, was=[bill], now=[], forgot=forgot)
    return Saved(
        invoice, book_days=follow_invoices(db, store_id, was=[cash], now=[]),
    )


__all__ = [
    "INVOICE_TABS", "Saved", "count_to_verify", "create_invoice",
    "delete_invoice", "invoices_query", "lines_cents", "live_invoice",
    "put_payment", "tab_counts", "update_invoice",
]
