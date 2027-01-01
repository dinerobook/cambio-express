"""What an item cost, by date.

``ItemCost`` holds every cost an item had with the day it began. The one
in force on a day is the last by (from_date, set_at, id) that began by
then, so a sale of March is costed at March's cost
(``PosImport/Services/transaction_lines.py``).

* A cost typed on the item page or read from an import begins on the
  store's today (``prices.set_price_and_cost``).
* **Verify writes what the paper says, once** (``put_costs``), as the
  goods go in the stock: what the lines of the item that go in now
  (``invoice_lines.going_in``) came to, free goods included, over how many
  single items that was, from the invoice's date on. It is today's cost
  too, unless a newer invoice said one (of the single, for a carton). Goods sent back never change a
  cost, and neither does an invoice where the item was all free.
* **After that the invoice has nothing to do with it** (owner, 2026-12-28:
  "item aur uski cost ka invoice se koi lena dena nahi ha"): another date
  or amount, a second Verify or a delete moves no cost, on no day.
  What is wrong is the person's to put right, on the item's page.
* A carton a person linked to its single shares one cost with it:
  whichever is bought or typed sets the cost of both, each by how many
  singles it holds (``share_cost``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from sqlalchemy import ColumnElement, Subquery, and_, func, or_
from sqlalchemy.orm import Session, selectinload

from api.Core.Clock import utc_now
from api.Modules.Catalog.Models import (
    ItemCost, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services.prices import (
    By, cost_today, note_cost, set_price_and_cost,
)

_ORDER = (ItemCost.from_date, ItemCost.set_at, ItemCost.id)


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


@dataclass
class Bought:
    """What one item came to, counted in the single item of its family."""

    total_cents: int = 0
    units: float = 0.0
    lines: list[PurchaseInvoiceLine] = field(default_factory=list)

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
            if family_root(item) in out:
                out[family_root(item)].append(item)
    return out


def family_of(db: Session, item: PriceBookItem) -> list[PriceBookItem]:
    """The single and everything that holds it, deleted ones too."""
    root = family_root(item)
    return _families(db, int(item.store_id), [root])[root]


def _bought(lines: Iterable[PurchaseInvoiceLine]) -> dict[int, Bought]:
    """Family → what it came to on these lines. Not one that was all
    free, nor goods sent back."""
    out: dict[int, Bought] = {}
    for line in lines:
        if not line.is_return:
            it = out.setdefault(family_root(line.item), Bought())
            it.total_cents += int(line.line_total_cents or 0)
            it.units += line.units * pack_size(line.item)
            it.lines.append(line)
    return {
        root: it for root, it in out.items() if it.total_cents > 0 and it.units > 0
    }


def costs_said(lines: Iterable[PurchaseInvoiceLine]) -> dict[int, int]:
    """Item → what one of it costs by these lines."""
    return {
        int(line.item_id): it.cost_of(pack_size(line.item))
        for it in _bought(lines).values() for line in it.lines
    }


def _put_case(item: PriceBookItem, bought: Bought) -> None:
    """The case as it was bought: how many it holds, its price, and the
    discount when it came to less. Bought by the piece says nothing
    about the case."""
    line = next((
        row for row in reversed(bought.lines)
        if row.item_id == item.id and row.buy_unit == "case"
        and row.units_per_case and row.unit_cost_cents
    ), None)
    if line is None:
        return
    size, asked = int(line.units_per_case), int(line.unit_cost_cents)
    paid = bought.cost_of(size * pack_size(item))
    item.case_size = size
    item.case_cost_cents = max(asked, paid)
    item.case_discount_cents = asked - paid if paid < asked else None


def put_costs(
    db: Session, invoice: PurchaseInvoice,
    lines: Iterable[PurchaseInvoiceLine], by_name: str = "",
) -> list[int]:
    """The invoice is verified: what these lines, whose goods go in the
    stock now, say of their items goes in the price book. Which items
    cost something else now. No price changes: what is worth a look is
    under Prices to check."""
    db.flush()
    store_id, bill, now = int(invoice.store_id), int(invoice.id), utc_now()
    today = cost_today(db, store_id)
    since = min(invoice.invoice_date, today)
    bought = _bought(lines)
    families = _families(db, store_id, bought)
    # What was said of a later day: by an invoice (its id), or typed.
    said: dict[int, list[int | None]] = {}
    for item_id, by_bill in db.query(ItemCost.item_id, ItemCost.invoice_id).filter(
        ItemCost.item_id.in_([one.id for them in families.values() for one in them]),
        ItemCost.from_date > since,
    ):
        said.setdefault(int(item_id), []).append(by_bill)

    changed: list[int] = []
    for root, members in families.items():
        it = bought[root]
        # Newer ones of the single, or of what this one is about: a paper
        # of a carton from before it was one says nothing of the others.
        about = {root, *(int(line.item_id) for line in it.lines)}
        newer = any(by_bill not in (None, bill)
                    for one in about for by_bill in said.get(one, ()))
        for item in members:
            cents = it.cost_of(pack_size(item))
            if item.vendor_id is None and invoice.vendor.is_active:
                item.vendor_id = invoice.vendor_id
            if not cents:
                continue
            older = newer and bool(item.cost_cents)
            db.add(ItemCost(
                store_id=store_id, item_id=item.id, from_date=since,
                cost_cents=cents, set_at=now, invoice_id=bill,
            ))
            if older != (int(item.id) in said):
                # A cost typed after that day is said before this one;
                # and an older paper leaves today as it is.
                note_cost(db, item, int(item.cost_cents) if older else cents)
            if not older or not item.case_size:
                _put_case(item, it)
            if not older and set_price_and_cost(
                db, item, price_cents=int(item.price_cents or 0),
                cost_cents=cents, by=By("invoice", by_name),
            ):
                changed.append(int(item.id))
    db.flush()
    return changed


# ── A carton and its single ────────────────────────────────


def share_cost(
    db: Session, item: PriceBookItem, by: By,
    but: set[int] | frozenset[int] = frozenset(),
) -> None:
    """What was typed on a carton or on its single, on the others too
    (``but`` these: a file gave each its own cost)."""
    db.flush()
    typed = Bought(int(item.cost_cents or 0), pack_size(item))
    for other in family_of(db, item):
        if other.id != item.id and int(other.id) not in but:
            set_price_and_cost(
                db, other, price_cents=int(other.price_cents or 0),
                cost_cents=typed.cost_of(pack_size(other)), by=by, looked=False,
            )
    db.flush()


def purchases_query(
    db: Session, store_id: int, item_id: int, search: str = "",
) -> Any:
    """Every line an item was bought on, newest first. ``search``
    matches the vendor and the invoice number."""
    query = (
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
    )
    needle = search.strip()
    if needle:
        like = f"%{needle}%"
        query = query.outerjoin(
            Vendor, Vendor.id == PurchaseInvoice.vendor_id,
        ).filter(or_(
            Vendor.name.ilike(like), PurchaseInvoice.invoice_number.ilike(like),
        ))
    return query.order_by(
        PurchaseInvoice.invoice_date.desc(), PurchaseInvoice.id.desc(),
        PurchaseInvoiceLine.id.desc(),
    )


__all__ = [
    "costs_by_day", "family_root", "held_on", "pack_size", "purchases_query",
    "put_costs", "share_cost",
]
