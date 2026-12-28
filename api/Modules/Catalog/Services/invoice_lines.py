"""The lines of a purchase invoice, from the scan to the shelf.

* A line was bought by the case or by the piece (``buy_unit``); its
  quantity and unit cost count that, ``units_per_case`` how many a case
  holds. Goods sent back (``is_return``) keep plus figures.
* A scanned code the store has no item for waits on its line
  (``new_code``, with the name, department and price typed so far). The
  item is made when the invoice is verified, once per code however many
  lines have it. Made somewhere else meanwhile: the line is that item's.
* An item deleted while its goods wait on an unverified invoice is such
  a code again (``waiting_lines.py``).
* The goods go on a shelf when the invoice is verified
  (``shelf_item_id``: the item's own, or its single's for a carton).
  Empty = never verified yet. Goods once on a shelf stay on that one,
  also when the item becomes a carton later.
* An item counted on the invoice's own date: were these goods on the
  shelf by then, or did they come (or go back) after it? The person says
  it once (``CountQuestion``, ``came_after_count``), so stock never
  counts them twice. The answer is each line's own.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Core.Money import to_cents
from api.Modules.Catalog.Models import (
    PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services.barcodes import clean_code, keys_of
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, CountQuestion,
)
from api.Modules.Catalog.Services.items import create_item
from api.Modules.Catalog.Services.prices import By
from api.Modules.Catalog.Services.products import lookup_scan_codes
from api.Modules.Catalog.Services.register_items import sold_as_they_are
from api.Modules.Catalog.Services.stock import counted_on_day
from api.Modules.Catalog.Services.waiting_lines import as_new
from api.Modules.DayClose.Models import Department


def _items_of(
    db: Session, store_id: int, lines: list[dict[str, Any]],
) -> list[PriceBookItem | None]:
    """The item of each line: the one picked, else the one its scanned
    code is by now."""
    wanted = {int(line["item_id"]) for line in lines if line.get("item_id")}
    items = {
        int(item.id): item for item in db.query(PriceBookItem).filter(
            PriceBookItem.store_id == store_id, PriceBookItem.id.in_(wanted),
        )
    }
    if wanted - set(items):
        raise CatalogNotFoundError("Item not found.")
    codes = [
        "" if line.get("item_id") else clean_code(line.get("new_code"))
        for line in lines
    ]
    known = _sold(db, store_id, codes)
    return [
        items[int(line["item_id"])] if line.get("item_id") else known.get(code)
        for line, code in zip(lines, codes)
    ]


def _sold(
    db: Session, store_id: int, codes: Iterable[str],
) -> dict[str, PriceBookItem]:
    """Code → the item the store sells under it."""
    found = lookup_scan_codes(db, store_id, {code for code in codes if code})
    return {
        code: one.item for code, one in found.items() if one.item is not None
    }


def sold_by_now(
    db: Session, invoice: PurchaseInvoice,
) -> dict[str, PriceBookItem]:
    """The new codes of an invoice that became items since it was saved:
    on another invoice, or in the price book. To read it only: its lines
    take them when it is saved or verified."""
    return _sold(db, int(invoice.store_id), (
        str(line.new_code or "") for line in invoice.lines
        if line.item_id is None
    ))


def build_lines(
    db: Session, store_id: int, lines: list[dict[str, Any]],
    before: Iterable[PurchaseInvoiceLine] = (),
) -> list[PurchaseInvoiceLine]:
    """``before``: the lines these replace. Goods already on a shelf
    stay on it, with what was said about the count."""
    on_shelf = {
        int(line.item_id): line for line in before
        if line.item_id is not None and line.shelf_item_id is not None
    }
    out: list[PurchaseInvoiceLine] = []
    for line, item in zip(lines, _items_of(db, store_id, lines)):
        by_case = line.get("buy_unit") == "case"
        quantity = float(line.get("quantity") or 1.0)
        unit_cost_cents = to_cents(line.get("unit_cost") or 0)
        line_total, price = line.get("line_total"), line.get("new_price")
        was = on_shelf.get(int(item.id)) if item is not None else None
        code = "" if item is not None else clean_code(line.get("new_code"))
        out.append(PurchaseInvoiceLine(
            store_id=store_id,
            item_id=item.id if item is not None else None,
            item=item,
            shelf_item_id=was.shelf_item_id if was is not None else None,
            shelf_units=was.shelf_units if was is not None else None,
            came_after_count_at=(
                was.came_after_count_at if was is not None else None
            ),
            description=str(line.get("description") or "").strip(),
            new_code=code,
            new_department_id=line.get("new_department_id") if code else None,
            new_price_cents=(
                to_cents(price) if code and price is not None else None
            ),
            quantity=quantity,
            buy_unit="case" if by_case else "each",
            units_per_case=line.get("units_per_case") if by_case else None,
            boxed=(by_case and bool(line.get("boxed"))) or None,
            is_return=bool(line.get("is_return")),
            unit_cost_cents=unit_cost_cents,
            # The printed extended amount wins when keyed; otherwise
            # quantity × unit cost.
            line_total_cents=(
                to_cents(line_total) if line_total is not None
                else round(quantity * unit_cost_cents)
            ),
        ))
    for line in as_new(out):
        line.item_gone = True
    return out


# ── New items ──────────────────────────────────────────────


@dataclass
class NewItem:
    """A scanned code the store does not sell yet, from all the lines
    that have it."""

    code: str
    name: str = ""
    department_id: int | None = None
    price_cents: int = 0
    lines: list[PurchaseInvoiceLine] = field(default_factory=list)

    def finished(self, departments: set[int]) -> bool:
        """It has a name, a price and a department. A store without any
        department is not asked for one."""
        return bool(
            self.name and self.price_cents > 0
            and (not departments or self.department_id in departments)
        )


def new_items(db: Session, invoice: PurchaseInvoice) -> list[NewItem]:
    """One barcode is one item, whichever way its lines write it."""
    lines = [
        line for line in invoice.lines if line.item_id is None and line.new_code
    ]
    own = sold_as_they_are(
        db, int(invoice.store_id), [str(line.new_code) for line in lines],
    )
    ways = {
        code: keys_of(code, own) or [code]
        for code in (str(line.new_code) for line in lines)
    }
    # 11 digits may be read two ways: they are the barcode another line
    # says in full, so those come first.
    found: dict[str, NewItem] = {}
    for line in sorted(lines, key=lambda line: len(ways[str(line.new_code)])):
        code = str(line.new_code)
        keys = ways[code]
        new = next((found[key] for key in keys if key in found), None)
        if new is None:
            new = NewItem(code)
            found.update(dict.fromkeys(keys, new))
        new.name = new.name or str(line.description or "")
        new.department_id = new.department_id or line.new_department_id
        new.price_cents = new.price_cents or int(line.new_price_cents or 0)
        new.lines.append(line)
    return list({id(new): new for new in found.values()}.values())


def live_departments(db: Session, store_id: int) -> set[int]:
    return {
        int(row_id) for (row_id,) in db.query(Department.id).filter(
            Department.store_id == store_id, Department.is_active.is_(True),
        )
    }


def to_finish(
    db: Session, invoice: PurchaseInvoice, departments: set[int],
    sold: dict[str, PriceBookItem],
) -> int:
    """How many new items still miss a name, a department or a price.
    One of ``sold`` (``sold_by_now``) is new no more."""
    return sum(
        not new.finished(departments) for new in new_items(db, invoice)
        if not any(str(line.new_code) in sold for line in new.lines)
    )


def make_new_items(
    db: Session, invoice: PurchaseInvoice, by_name: str,
) -> list[PriceBookItem]:
    """Every scanned code nobody sells yet becomes an item of the store.
    Those it made, or brought back."""
    store_id = int(invoice.store_id)
    departments = live_departments(db, store_id)
    vendor = db.get(Vendor, invoice.vendor_id)
    of_line: list[tuple[NewItem, PriceBookItem]] = []
    made: list[PriceBookItem] = []
    missing: list[NewItem] = []
    sold = sold_by_now(db, invoice)
    for new in new_items(db, invoice):
        item = next((
            sold[str(line.new_code)] for line in new.lines
            if str(line.new_code) in sold
        ), None)
        if item is None and not new.finished(departments):
            missing.append(new)
        elif item is None:
            item = create_item(db, store_id, {
                "pos_code": new.code, "name": new.name,
                "department_id": new.department_id if departments else None,
                "price": new.price_cents / 100.0,
                "vendor_id": vendor.id if vendor and vendor.is_active else None,
            }, by=By("invoice", by_name))
            made.append(item)
        if item is not None:
            of_line.append((new, item))
    gone = next((
        new for new in missing if any(line.item_gone for line in new.lines)
    ), None)
    if gone is not None:
        # The page shows an ordinary line: it has no boxes to finish.
        raise CatalogConflictError(
            f'"{gone.name}" was deleted from the price book. Press Remove '
            "on its line and scan it again: it is a new item now."
        )
    if missing:
        raise CatalogConflictError(
            "Finish 1 new item first." if len(missing) == 1
            else f"Finish {len(missing)} new items first."
        )
    for new, item in of_line:
        for line in new.lines:
            line.item, line.item_id = item, item.id
            line.description = line.new_code = ""
            line.new_department_id = line.new_price_cents = None
    return made


# ── The shelf ──────────────────────────────────────────────

# What was said about the count of a day no longer holds: the invoice has
# another date now. Older than every count, so read as an answer it says
# "before".
_ASK_AGAIN = datetime(1970, 1, 1)


def check_cases(invoice: PurchaseInvoice) -> None:
    for line in invoice.lines:
        if line.item is not None and line.buy_unit == "case" and not line.units_per_case:
            raise CatalogConflictError(
                f'Type how many are in a case of "{line.item.name}".'
            )


def put_on_shelves(
    db: Session, invoice: PurchaseInvoice, answer: bool | None, *,
    moved: bool,
) -> None:
    """The goods of a verified invoice go on their shelves. Some of them
    were counted on its own date: did they come after? What was already
    said stays, unless the invoice has another date now (``moved``)."""
    lines = [line for line in invoice.lines if line.item is not None]
    known = {} if moved else {
        line.shelf: line.came_after_count_at
        for line in lines if line.shelf_item_id is not None
        and line.came_after_count_at != _ASK_AGAIN
    }
    fresh: dict[int, list[PurchaseInvoiceLine]] = {}
    for line in lines:
        if line.shelf_item_id is None:
            line.shelf_item_id = line.item.pack_of_item_id or line.item.id
            line.shelf_units = (
                line.item.pack_units if line.item.pack_of_item_id else 1
            )
        line.came_after_count_at = known.get(line.shelf)
        if line.shelf not in known:
            fresh.setdefault(line.shelf, []).append(line)
    counted = counted_on_day(
        db, int(invoice.store_id), set(fresh), invoice.invoice_date,
    ) if fresh else {}
    if not counted:
        return
    if answer is None:
        raise CountQuestion(min(counted.values()), len(counted) - 1)
    now = utc_now()
    for shelf in counted:
        for line in fresh[shelf]:
            line.came_after_count_at = now if answer else None


def ask_again(invoice: PurchaseInvoice) -> None:
    """Its date changed while it is not verified: the count of the new
    one is asked about when it is. The goods stay on the shelf they went
    on, as they do when both are done in one save."""
    for line in invoice.lines:
        if line.shelf_item_id is not None:
            line.came_after_count_at = _ASK_AGAIN


def off_the_shelves(invoice: PurchaseInvoice) -> None:
    """Verifying it is undone: its goods never were on a shelf."""
    for line in invoice.lines:
        line.shelf_item_id = line.shelf_units = line.came_after_count_at = None
    as_new(invoice.lines)


__all__ = [
    "NewItem", "ask_again", "build_lines", "check_cases", "live_departments",
    "make_new_items", "new_items", "off_the_shelves", "put_on_shelves",
    "sold_by_now", "to_finish",
]
