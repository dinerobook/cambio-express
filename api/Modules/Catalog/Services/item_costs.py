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
  not.
* A carton and its single share one cost: whichever was bought sets the
  cost of all of them, each by how many singles it holds.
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


def _newer_invoice(
    db: Session, invoice: PurchaseInvoice, item_ids: list[int],
) -> set[int]:
    """The items another invoice of a later date (or the same day,
    typed later) sets the cost of."""
    return {
        int(item_id) for (item_id,) in
        db.query(ItemCost.item_id)
          .join(PurchaseInvoice, PurchaseInvoice.id == ItemCost.invoice_id)
          .filter(
              ItemCost.item_id.in_(item_ids),
              PurchaseInvoice.id != invoice.id,
              or_(
                  PurchaseInvoice.invoice_date > invoice.invoice_date,
                  and_(
                      PurchaseInvoice.invoice_date == invoice.invoice_date,
                      PurchaseInvoice.id > invoice.id,
                  ),
              ),
          )
          .distinct()
    }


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


def apply_invoice_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> list[int]:
    """Bring the costs of an invoice's items in line with its lines.
    Which items cost something else now. An invoice saved again with
    nothing changed about an item leaves that item alone."""
    store_id = int(invoice.store_id)
    today = store_local_today(db, store_id)
    starts = min(invoice.invoice_date, today)
    bought = bought_on(invoice)
    before: dict[int, list[ItemCost]] = {}
    for row in db.query(ItemCost).filter_by(invoice_id=invoice.id):
        before.setdefault(int(row.item_id), []).append(row)

    wanted: dict[int, int] = {}
    items: dict[int, PriceBookItem] = {}
    for root, members in _families(db, store_id, bought).items():
        for item in members:
            wanted[int(item.id)] = bought[root].cost_of(pack_size(item))
            items[int(item.id)] = item
    for item in db.query(PriceBookItem).filter(
        PriceBookItem.id.in_(set(before) - set(items)),
    ):
        items[int(item.id)] = item

    touched: dict[int, bool] = {}
    for item_id in items:
        rows = before.get(item_id, [])
        cost = wanted.get(item_id)
        if rows and cost is not None and all(
            int(row.cost_cents) == cost for row in rows
        ) and min(row.from_date for row in rows) == starts:
            continue
        now = cost_in_force(db, item_id, today)
        # Its cost was changed by hand since: that stays.
        touched[item_id] = not rows or (
            now is not None and now.invoice_id == invoice.id
        )
        for row in rows:
            db.delete(row)
    db.flush()

    newer = _newer_invoice(db, invoice, list(touched)) if touched else set()
    changed: list[int] = []
    by = By("invoice", by_name)
    for item_id, may_lead in touched.items():
        item = items[item_id]
        cost = wanted.get(item_id)
        if cost is not None:
            note_cost(db, item, cost, from_date=starts, invoice_id=int(invoice.id))
            db.flush()
            now = cost_in_force(db, item_id, today)
            if (
                may_lead and item_id not in newer
                and now is not None and now.invoice_id != invoice.id
            ):
                note_cost(db, item, cost, from_date=today, invoice_id=int(invoice.id))
                db.flush()
        now = cost_in_force(db, item_id, today)
        cents = int(now.cost_cents) if now is not None else 0
        if set_price_and_cost(
            db, item, price_cents=int(item.price_cents or 0),
            cost_cents=cents, by=by,
        ):
            changed.append(item_id)
        if now is not None and now.invoice_id == invoice.id:
            _case_from(invoice, item, bought[family_root(item)])
            if item.vendor_id is None and invoice.vendor.is_active:
                item.vendor_id = invoice.vendor_id
    db.flush()
    return changed


def drop_invoice_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> None:
    """A deleted invoice's costs go; each item costs what it did without
    it."""
    rows = db.query(ItemCost).filter_by(invoice_id=invoice.id).all()
    item_ids = {int(row.item_id) for row in rows}
    for row in rows:
        db.delete(row)
    db.flush()
    today = store_local_today(db, int(invoice.store_id))
    for item in db.query(PriceBookItem).filter(PriceBookItem.id.in_(item_ids)).all():
        now = cost_in_force(db, int(item.id), today)
        set_price_and_cost(
            db, item, price_cents=int(item.price_cents or 0),
            cost_cents=int(now.cost_cents) if now is not None else 0,
            by=By("invoice", by_name),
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
    "pack_size", "purchases_query",
]
