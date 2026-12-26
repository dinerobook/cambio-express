"""What an item cost, by date.

``ItemCost`` holds every cost an item had with the day it began. The one
in force on a day is the last by (from_date, set_at, id) that began by
then, so a sale of March is costed at March's cost
(``PosImport/Services/transaction_lines.py``) and an old invoice typed
late never changes what an item costs today.

* A cost typed on the item page or read from an import begins on the
  store's today (``prices.set_price_and_cost``).
* A purchase invoice's cost begins on the invoice's date
  (``apply_invoice_costs``): what its lines of the item came to, free
  goods included, over how many single items that was. Goods sent back
  never change a cost, and neither does an invoice where the item was
  all free.
* The newest invoice of an item beats a cost typed by hand before it:
  its cost begins again on the day it is saved. An older invoice does
  not: today's cost stays.
* An invoice corrected later keeps its place: its cost counts as set
  when the invoice was first saved, so it beats neither a later invoice
  of the same date nor a cost typed since.
* A carton and its single share one cost: whichever was bought or typed
  (``share_cost``) sets the cost of all of them, each by how many
  singles it holds.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from sqlalchemy import ColumnElement, Subquery, and_, func, or_
from sqlalchemy.orm import Session, selectinload

from api.Core.Clock import store_local_today
from api.Modules.Catalog.Models import (
    ItemCost, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Services.prices import By, note_cost, set_price_and_cost

_ORDER = (ItemCost.from_date, ItemCost.set_at, ItemCost.id)


def cost_in_force(db: Session, item_id: int, day: date) -> ItemCost | None:
    return (
        db.query(ItemCost)
          .filter(ItemCost.item_id == item_id, ItemCost.from_date <= day)
          .order_by(*(column.desc() for column in _ORDER))
          .first()
    )


def costs_by_day(db: Session, store_id: int) -> Subquery:
    """Every cost of the store with the days it held: from ``from_date``
    to before ``until_date`` (NULL = still). A sale before the first
    cost takes the first. One row at most per item and day, so a join
    (``held_on``) never doubles a sale."""
    window: dict[str, Any] = {
        "partition_by": ItemCost.item_id, "order_by": _ORDER,
    }
    first = func.row_number().over(**window) == 1
    return (
        db.query(
            ItemCost.item_id.label("item_id"),
            ItemCost.cost_cents.label("cost_cents"),
            first.label("is_first"),
            ItemCost.from_date.label("from_date"),
            func.lead(ItemCost.from_date).over(**window).label("until_date"),
        )
        .filter(ItemCost.store_id == store_id)
        .subquery()
    )


def held_on(costs: Subquery, item_id: Any, day: Any) -> ColumnElement[bool]:
    """The join condition of ``costs_by_day`` on an item and a day."""
    return and_(
        costs.c.item_id == item_id,
        or_(costs.c.is_first.is_(True), costs.c.from_date <= day),
        or_(costs.c.until_date.is_(None), costs.c.until_date > day),
    )


# ── From a purchase invoice ────────────────────────────────


@dataclass(frozen=True)
class Bought:
    """What one item came to on an invoice, counted in the single item
    of its family."""

    total_cents: int
    units: float

    def cost_of(self, units: int) -> int:
        """The cost of something that holds this many singles."""
        return int(self.total_cents * units / self.units + 0.5)


def family_root(item: PriceBookItem) -> int:
    """The single item whose stock and cost a carton shares."""
    return int(item.pack_of_item_id or item.id)


def pack_size(item: PriceBookItem) -> int:
    return int(item.pack_units or 1) if item.pack_of_item_id else 1


def _families(
    db: Session, store_id: int, roots: Iterable[int],
) -> dict[int, list[PriceBookItem]]:
    wanted = set(roots)
    out: dict[int, list[PriceBookItem]] = {root: [] for root in wanted}
    if wanted:
        for item in db.query(PriceBookItem).filter(
            PriceBookItem.store_id == store_id,
            or_(
                PriceBookItem.id.in_(wanted),
                PriceBookItem.pack_of_item_id.in_(wanted),
            ),
        ):
            out[family_root(item)].append(item)
    return out


def bought_on(invoice: PurchaseInvoice) -> dict[int, Bought]:
    """Family → what it came to. Nothing for goods sent back, for an
    item that was all free, or for a line without an item."""
    totals: dict[int, list[float]] = {}
    for line in invoice.lines:
        if line.item is None or line.is_return:
            continue
        sums = totals.setdefault(family_root(line.item), [0, 0.0])
        sums[0] += int(line.line_total_cents or 0)
        sums[1] += line.units * pack_size(line.item)
    return {
        root: Bought(int(cents), units)
        for root, (cents, units) in totals.items() if cents > 0 and units > 0
    }


def lines_by_family(invoice: PurchaseInvoice) -> dict[int, list[tuple[Any, ...]]]:
    """What the invoice says about each family, to tell which of them a
    save changed."""
    out: dict[int, list[tuple[Any, ...]]] = {}
    for line in invoice.lines:
        if line.item is not None:
            out.setdefault(family_root(line.item), []).append((
                int(line.item.id), float(line.quantity or 0), line.buy_unit,
                line.units_per_case, bool(line.is_return),
                int(line.unit_cost_cents or 0), int(line.line_total_cents or 0),
            ))
    return out


def _newer_invoices(
    db: Session, invoice: PurchaseInvoice, roots: set[int],
) -> dict[int, date]:
    """The families bought on a later invoice (a later date, or the same
    one typed later) → the date of the first of those."""
    root = func.coalesce(PriceBookItem.pack_of_item_id, PriceBookItem.id)
    rows = (
        db.query(root, func.min(PurchaseInvoice.invoice_date))
          .select_from(PurchaseInvoiceLine)
          .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id)
          .join(PriceBookItem, PriceBookItem.id == PurchaseInvoiceLine.item_id)
          .filter(
              PurchaseInvoice.store_id == invoice.store_id,
              root.in_(roots),
              PurchaseInvoiceLine.is_return.is_(False),
              PurchaseInvoiceLine.line_total_cents > 0,
              or_(
                  PurchaseInvoice.invoice_date > invoice.invoice_date,
                  and_(
                      PurchaseInvoice.invoice_date == invoice.invoice_date,
                      PurchaseInvoice.id > invoice.id,
                  ),
              ),
          )
          .group_by(root)
    )
    return {int(item_id): day for item_id, day in rows}


def _case_from(
    invoice: PurchaseInvoice, item: PriceBookItem, bought: Bought,
) -> None:
    """The case as the invoice bought it, on the item: how many it
    holds, its price, and the discount when it came to less. Bought by
    the piece says nothing about the case."""
    line = next((
        row for row in reversed(invoice.lines)
        if row.item_id == item.id and row.buy_unit == "case"
        and not row.is_return and row.units_per_case and row.unit_cost_cents
    ), None)
    if line is None:
        return
    size = int(line.units_per_case)
    paid = bought.cost_of(size * pack_size(item))
    asked = int(line.unit_cost_cents)
    item.case_size = size
    item.case_cost_cents = max(asked, paid)
    item.case_discount_cents = asked - paid if paid < asked else None


def _forget_first_cost(
    db: Session, item: PriceBookItem, rows: list[ItemCost],
) -> None:
    """The first cost an item ever got was wrong: its price was never
    decided at it, so the right one is no rise."""
    if int(item.price_cost_cents or 0) not in {int(row.cost_cents) for row in rows}:
        return
    if db.query(ItemCost.id).filter(
        ItemCost.item_id == item.id, ItemCost.id.notin_([row.id for row in rows]),
    ).first() is None:
        item.price_cost_cents = 0


def apply_invoice_costs(
    db: Session, invoice: PurchaseInvoice, families: set[int],
    by_name: str = "",
) -> list[int]:
    """Bring the costs of these families in line with an invoice's
    lines: the ones a save changed. Which items cost something else
    now."""
    if not families:
        return []
    store_id, bill = int(invoice.store_id), int(invoice.id)
    today = store_local_today(db, store_id)
    starts = min(invoice.invoice_date, today)
    bought = bought_on(invoice)
    before: dict[int, list[ItemCost]] = {}
    for row in db.query(ItemCost).filter_by(invoice_id=bill):
        before.setdefault(int(row.item_id), []).append(row)
    newer = _newer_invoices(db, invoice, families)
    by = By("invoice", by_name)
    changed: list[int] = []

    def sets_today(item_id: int) -> bool:
        now = cost_in_force(db, item_id, today)
        return now is not None and now.invoice_id == bill

    for root, members in _families(db, store_id, families).items():
        led = any(sets_today(int(item.id)) for item in members)
        # Its cost was changed by hand since: that stays.
        may_lead = led or not any(int(item.id) in before for item in members)
        for item in members:
            item_id, cost_was = int(item.id), int(item.cost_cents or 0)
            rows = before.get(item_id, [])
            cost = (
                bought[root].cost_of(pack_size(item)) if root in bought else None
            )
            if not rows and cost is None:
                continue
            same = bool(rows) and min(row.from_date for row in rows) == starts and all(
                int(row.cost_cents) == cost for row in rows
            )
            if not same:
                if rows and cost != cost_was:
                    _forget_first_cost(db, item, rows)
                since = max((row.from_date for row in rows), default=today)
                for row in rows:
                    db.delete(row)
                db.flush()
                if cost is not None:
                    note_cost(
                        db, item, cost, from_date=starts, invoice_id=bill,
                        set_at=invoice.created_at,
                    )
                    db.flush()
                    if root in newer:
                        if sets_today(item_id) and not led and cost_was > 0:
                            # The later invoice is from before costs had
                            # dates: what the item costs now is its.
                            note_cost(
                                db, item, cost_was,
                                from_date=min(newer[root], today),
                            )
                    elif may_lead and not sets_today(item_id):
                        note_cost(
                            db, item, cost, from_date=since, invoice_id=bill,
                        )
                    db.flush()
                now = cost_in_force(db, item_id, today)
                if set_price_and_cost(
                    db, item, price_cents=int(item.price_cents or 0),
                    cost_cents=int(now.cost_cents) if now is not None else 0,
                    by=by,
                ):
                    changed.append(item_id)
            if root in bought and sets_today(item_id):
                _case_from(invoice, item, bought[root])
                if item.vendor_id is None and invoice.vendor.is_active:
                    item.vendor_id = invoice.vendor_id
    db.flush()
    return changed


def drop_invoice_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> None:
    """A deleted invoice's costs go; each item costs what it did without
    it."""
    before: dict[int, list[ItemCost]] = {}
    for row in db.query(ItemCost).filter_by(invoice_id=invoice.id):
        before.setdefault(int(row.item_id), []).append(row)
    items = db.query(PriceBookItem).filter(PriceBookItem.id.in_(set(before))).all()
    for item in items:
        _forget_first_cost(db, item, before[int(item.id)])
    for rows in before.values():
        for row in rows:
            db.delete(row)
    db.flush()
    today = store_local_today(db, int(invoice.store_id))
    for item in items:
        now = cost_in_force(db, int(item.id), today)
        set_price_and_cost(
            db, item, price_cents=int(item.price_cents or 0),
            cost_cents=int(now.cost_cents) if now is not None else 0,
            by=By("invoice", by_name),
        )
    db.flush()


# ── Typed by hand ──────────────────────────────────────────


def share_cost(db: Session, item: PriceBookItem, by: By) -> None:
    """What was typed on a carton or on its single, on the others too."""
    cents = int(item.cost_cents or 0)
    if cents <= 0:
        return
    db.flush()
    root, holds = family_root(item), pack_size(item)
    for other in _families(db, int(item.store_id), [root])[root]:
        if other.id != item.id:
            set_price_and_cost(
                db, other, price_cents=int(other.price_cents or 0),
                cost_cents=int(cents * pack_size(other) / holds + 0.5),
                by=by, looked=False,
            )
    db.flush()


def take_cost(db: Session, item: PriceBookItem, by: By) -> None:
    """An item that just became the carton of another costs what the
    singles in it do; one whose single has no cost yet brings it."""
    db.flush()
    single = db.get(PriceBookItem, family_root(item))
    cents = int(single.cost_cents or 0) if single is not None else 0
    if cents <= 0:
        share_cost(db, item, by)
        return
    set_price_and_cost(
        db, item, price_cents=int(item.price_cents or 0),
        cost_cents=cents * pack_size(item), by=by,
    )
    db.flush()


def purchases_query(db: Session, store_id: int, item_id: int) -> Any:
    """Every line an item was bought on, newest first."""
    return (
        db.query(PurchaseInvoiceLine)
          .options(
              selectinload(PurchaseInvoiceLine.invoice)
              .selectinload(PurchaseInvoice.vendor),
          )
          .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id)
          .filter(
              PurchaseInvoiceLine.store_id == store_id,
              PurchaseInvoiceLine.item_id == item_id,
          )
          .order_by(
              PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc(),
              PurchaseInvoiceLine.id.desc(),
          )
    )


__all__ = [
    "Bought", "apply_invoice_costs", "bought_on", "cost_in_force",
    "costs_by_day", "drop_invoice_costs", "family_root", "held_on",
    "lines_by_family", "pack_size", "purchases_query", "share_cost",
    "take_cost",
]
