"""The lines of a purchase invoice, from the scan to the shelf.

* A line was bought by the case or by the piece (``buy_unit``); its
  quantity, unit cost and the vendor's discount count that,
  ``units_per_case`` how many a case holds. Goods sent back
  (``is_return``) keep plus figures.
* A line without an item is a charge of the vendor's (delivery, a
  deposit), or a thing for the store's own use when a person said so
  (``store_use``): neither is in the price book or the stock.
* A scanned code the store has no item for waits on its line
  (``new_code``, with the name, department and price typed so far). The
  item is made when the invoice is verified, once per code however many
  lines have it. Made somewhere else meanwhile: the line is that item's.
* The line of an item the store has may carry a new retail price
  (``new_price_cents``): typed by somebody who may change prices, the
  item's when the line is verified for the first time (``put_prices``),
  and never said again.
* An item deleted while its goods wait on an unverified invoice is such
  a code again (``waiting_lines.py``).
* The goods go in the stock once, when their line is verified for the
  first time (``put_in_stock``; ``shelf_item_id``: whose stock, the
  item's own or its single's for a carton). Empty = not yet. Nothing done
  to the invoice after that moves it.
* An item counted on the invoice's own date: were these goods on the
  shelf by then, or did they come (or go back) after it? The person says
  it (``CountQuestion``, ``came_after_count``), so stock never counts
  them twice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy.orm import Session

from api.Core.Money import to_cents
from api.Modules.Catalog.Models import (
    PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services.barcodes import clean_code, keys_of
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, CountQuestion,
)
from api.Modules.Catalog.Services.item_costs import (
    costs_said, family_root, pack_size,
)
from api.Modules.Catalog.Services.items import create_item
from api.Modules.Catalog.Services.price_checks import decide_price
from api.Modules.Catalog.Services.prices import By, cost_today
from api.Modules.Catalog.Services.products import lookup_scan_codes
from api.Modules.Catalog.Services.register_items import sold_as_they_are
from api.Modules.Catalog.Services.stock import last_counts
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
    before: Iterable[PurchaseInvoiceLine] = (), *, may_price: bool = True,
) -> list[PurchaseInvoiceLine]:
    """``before``: the lines these replace. What is in the stock already
    does not go in again. ``may_price=False``: this person changes no
    item's price; one typed before by who may stays on its line."""
    in_stock: dict[int, int | None] = {}
    priced: dict[int, int] = {}
    for old in before:
        if old.item_id is None:
            continue
        in_stock[int(old.item_id)] = old.shelf_item_id
        if old.new_price_cents:
            priced[int(old.item_id)] = int(old.new_price_cents)
    out: list[PurchaseInvoiceLine] = []
    for line, item in zip(lines, _items_of(db, store_id, lines)):
        by_case = line.get("buy_unit") == "case"
        quantity = float(line.get("quantity") or 1.0)
        unit_cost_cents = to_cents(line.get("unit_cost") or 0)
        discount_cents = to_cents(line.get("discount") or 0)
        line_total = line.get("line_total")
        code = "" if item is not None else clean_code(line.get("new_code"))
        price: int | None = None
        if code:
            if line.get("new_price") is not None:
                price = to_cents(line["new_price"])
        elif (
            item is not None and not item.price_required
            and not line.get("is_return") and not in_stock.get(int(item.id))
        ):
            if not may_price:
                price = priced.get(int(item.id))
            elif line.get("item_id"):
                # Not of a new code that became an item meanwhile: that
                # one has the price somebody gave it.
                price = to_cents(line.get("new_price") or 0) or None
        out.append(PurchaseInvoiceLine(
            store_id=store_id,
            item_id=item.id if item is not None else None,
            item=item,
            shelf_item_id=(
                in_stock.get(int(item.id)) if item is not None else None
            ),
            description=str(line.get("description") or "").strip(),
            new_code=code,
            new_department_id=line.get("new_department_id") if code else None,
            new_price_cents=price,
            quantity=quantity,
            buy_unit="case" if by_case else "each",
            units_per_case=line.get("units_per_case") if by_case else None,
            is_return=bool(line.get("is_return")),
            store_use=bool(line.get("store_use")) and item is None and not code,
            unit_cost_cents=unit_cost_cents,
            discount_cents=discount_cents,
            # The printed extended amount wins when keyed; otherwise
            # quantity × what is left of the cost.
            line_total_cents=(
                to_cents(line_total) if line_total is not None
                else round(quantity * (unit_cost_cents - discount_cents))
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


# ── The stock ──────────────────────────────────────────────


def check_cases(invoice: PurchaseInvoice) -> None:
    for line in invoice.lines:
        if line.item is not None and line.buy_unit == "case" and not line.units_per_case:
            raise CatalogConflictError(
                f'Type how many are in a case of "{line.item.name}".'
            )


def going_in(invoice: PurchaseInvoice) -> list[PurchaseInvoiceLine]:
    """The lines no Verify has heard yet: their goods go in the stock now
    and say what their items cost. The others did both before."""
    return [
        line for line in invoice.lines
        if line.item is not None and line.shelf_item_id is None
    ]


def put_in_stock(
    db: Session, invoice: PurchaseInvoice, fresh: list[PurchaseInvoiceLine],
    answer: bool | None,
) -> None:
    """The goods go on top of the last count. Not those of before it:
    they were counted. Of the very day of the count: ``answer`` = did
    they come after it? One dated ahead is of today: they are here."""
    day = min(invoice.invoice_date, cost_today(db, int(invoice.store_id)))
    for line in fresh:
        line.shelf_item_id = family_root(line.item)
    counts = last_counts(
        db, int(invoice.store_id), {int(line.shelf_item_id) for line in fresh},
    ) if fresh else {}
    same_day = [
        shelf for shelf, count in counts.items()
        if count.counted_on == day
    ]
    if same_day and answer is None:
        names = db.query(PriceBookItem.name).filter(PriceBookItem.id.in_(same_day))
        raise CountQuestion(
            min(str(name) for (name,) in names), len(same_day) - 1, day)
    for line in fresh:
        count = counts.get(int(line.shelf_item_id))
        if count is not None and (
            answer if count.counted_on == day else count.counted_on < day
        ):
            units = line.units * pack_size(line.item)
            count.received = float(count.received or 0) + (
                -units if line.is_return else units
            )


# ── The retail price ───────────────────────────────────────


def put_prices(
    db: Session, fresh: list[PurchaseInvoiceLine], by_name: str,
) -> list[int]:
    """The retail prices typed on these lines are their items' now, and
    their price groups', decided beside what they cost here. The items
    that changed. Said once: a price on a line is one that still waits."""
    changed: list[int] = []
    costs = costs_said(fresh)
    # Two lines of one item or of one price group: the last one says it.
    said: dict[tuple[bool, int], PurchaseInvoiceLine] = {}
    for line in fresh:
        item = line.item
        if line.new_price_cents and not item.price_required and not line.is_return:
            group = item.price_group_id
            said[(group is None, int(group or item.id))] = line
    for line in said.values():
        changed += decide_price(
            db, line.item, int(line.new_price_cents), By("invoice", by_name),
            costs)
    for line in fresh:
        line.new_price_cents = None
    return changed


__all__ = [
    "NewItem", "build_lines", "check_cases", "going_in", "live_departments",
    "make_new_items", "new_items", "put_in_stock", "put_prices",
    "sold_by_now", "to_finish",
]
