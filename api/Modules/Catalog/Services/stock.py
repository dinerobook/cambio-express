"""How many are left on the shelf.

An item is followed from the day a person counts it, never before:
nobody is made to count a whole store to use the page.

    on hand = last count + received since − sold since

* **Received** is the verified purchase invoices dated after the count.
  One of the same date adds only when its goods came after the count
  (``came_after_count_at``, asked once when the invoice is verified).
  Goods sent back to a vendor count minus. One dated ahead adds on its
  own day.
* **Sold** is the register's own lines: by the minute around the day of
  the count, by whole days after (``PosItemDaySale``). A return comes
  back on the shelf. The register's days are read when they are booked,
  so the figure is as of ``sales_through``.
* **A carton shares the stock of its single**, in singles: one carton of
  10 sold is 10 fewer, one bought is 10 more.
* The register may spell a barcode another way than the price book
  (``barcodes.spellings``).

Nothing is stored but the counts: a day booked again, or an invoice
corrected, is right by itself. Setting an item up another way (a new scan
code, a carton linked or taken off) never changes how many are left
(``keep_shelves``): what sold under the old way stays on the
count (``sold_then``), and what came in stays on the shelf it was put
on (``PurchaseInvoiceLine.shelf_item_id``). How many a carton holds is a
fact about it: corrected, it is right for what came and what sold on this
shelf, and for nothing it sold while it stood alone (``holds_now``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from api.Core.Clock import (
    local_day_of, store_local_today, utc_now, utc_to_local,
)
from api.Core.Database.lock_store import lock_store
from api.Modules.Catalog.Models import (
    ItemCount, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Services.barcodes import near_codes, whose_sales
from api.Modules.Catalog.Services.errors import CatalogConflictError
from api.Modules.Catalog.Services.item_costs import family_root, pack_size
from api.Modules.Catalog.Services.search import item_says
from api.Modules.Tenancy.Models import Store

# A register day shows on the date most of it fell on, and may be left
# open: its sales are read line by line this many days around a count.
_AROUND = timedelta(days=3)
# How many keys one IN (...) carries; more read the whole store.
_CHUNK = 5000


@dataclass
class Stock:
    """One item's shelf, in single items."""

    item: PriceBookItem
    count: ItemCount
    received: float = 0.0
    # (Item, singles in one of it) → how many of it were sold.
    sales: dict[tuple[int, int], float] = field(default_factory=dict)
    # The cartons (and other packs) that hold it.
    packs: list[PriceBookItem] = field(default_factory=list)

    @property
    def sold(self) -> float:
        return float(self.count.sold_before or 0) + sum(
            quantity * units for (_, units), quantity in self.sales.items()
        )

    def add_sale(self, item_id: int, units: int, quantity: float) -> None:
        key = (item_id, units)
        self.sales[key] = self.sales.get(key, 0.0) + quantity

    @property
    def on_hand(self) -> float:
        return round(float(self.count.quantity) + self.received - self.sold, 3)

    @property
    def is_low(self) -> bool:
        least = self.item.stock_min
        return least is not None and self.on_hand <= int(least)

    @property
    def value_cents(self) -> int:
        return int(max(self.on_hand, 0.0) * int(self.item.cost_cents or 0) + 0.5)


def last_counts(
    db: Session, store_id: int, item_ids: Iterable[int] | None = None,
) -> dict[int, ItemCount]:
    """Item → its newest count. Without ``item_ids``: every one."""
    newest = db.query(func.max(ItemCount.id)).filter(ItemCount.store_id == store_id)
    if item_ids is not None:
        newest = newest.filter(ItemCount.item_id.in_(list(item_ids)))
    ids = newest.group_by(ItemCount.item_id)
    return {
        int(row.item_id): row
        for row in db.query(ItemCount).filter(ItemCount.id.in_(ids))
    }


def counted_on_day(
    db: Session, store_id: int, item_ids: set[int], day: date,
) -> dict[int, str]:
    """These items whose last count was that day → their names."""
    found = [
        item_id for item_id, count in last_counts(db, store_id, item_ids).items()
        if count.counted_on == day
    ]
    return {
        int(item_id): str(name) for item_id, name in
        db.query(PriceBookItem.id, PriceBookItem.name)
          .filter(PriceBookItem.id.in_(found))
    } if found else {}


def _zone_of(db: Session, store_id: int) -> str:
    zone = db.query(Store.timezone).filter_by(id=store_id).scalar()
    return str(zone or "").strip()


def needs_timezone(db: Session, store_id: int) -> bool:
    """No count yet: the store never said which timezone it is in."""
    return not _zone_of(db, store_id)


def sales_through(db: Session, store_id: int) -> date | None:
    """The last day whose item sales the register sent."""
    from api.Modules.PosImport.Models import PosItemDaySale

    return (
        db.query(func.max(PosItemDaySale.business_date))
          .filter(PosItemDaySale.store_id == store_id)
          .scalar()
    )


def _add_received(db: Session, store_id: int, stocks: dict[int, Stock]) -> None:
    first = min(stock.count.counted_on for stock in stocks.values())
    shelf = func.coalesce(
        PurchaseInvoiceLine.shelf_item_id, PurchaseInvoiceLine.item_id,
    )
    units = (
        PurchaseInvoiceLine.quantity
        * case(
            (
                PurchaseInvoiceLine.buy_unit == "case",
                func.coalesce(PurchaseInvoiceLine.units_per_case, 1),
            ),
            else_=1,
        )
        * func.coalesce(PurchaseInvoiceLine.shelf_units, 1)
        * case((PurchaseInvoiceLine.is_return.is_(True), -1), else_=1)
    )
    came_after = PurchaseInvoiceLine.came_after_count_at
    rows = (
        db.query(shelf, PurchaseInvoice.invoice_date, came_after, func.sum(units))
          .select_from(PurchaseInvoiceLine)
          .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id)
          .filter(
              PurchaseInvoice.store_id == store_id,
              PurchaseInvoice.verified_at.isnot(None),
              PurchaseInvoice.invoice_date >= first,
              PurchaseInvoice.invoice_date <= store_local_today(db, store_id),
          )
          .group_by(shelf, PurchaseInvoice.invoice_date, came_after)
    )
    if len(stocks) <= _CHUNK:
        rows = rows.filter(shelf.in_(list(stocks)))
    for item_id, day, after, quantity in rows:
        # A line for something that is no item is on no shelf.
        stock = stocks.get(int(item_id)) if item_id is not None else None
        if stock is None:
            continue
        count = stock.count
        if day > count.counted_on or (
            day == count.counted_on
            and after is not None and after >= count.counted_at
        ):
            stock.received += float(quantity or 0)


def _add_sold(db: Session, store_id: int, stocks: dict[int, Stock]) -> None:
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosTransaction, PosTransactionLine,
    )
    from api.Modules.PosImport.Services.ingest import signed_quantity
    from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL
    from api.Modules.PosImport.Services.transactions import counts_toward_sales

    # Register code → the shelf, the item and how many singles. Asked
    # of every live item, so a shelf is the same whichever are asked for
    # and an item nobody counted keeps its sales too.
    mine = {
        str(member.pos_code): (stock, int(member.id), pack_size(member))
        for stock in stocks.values() for member in (*stock.packs, stock.item)
    }
    near = near_codes(mine)
    items = db.query(PriceBookItem.pos_code, PriceBookItem.is_active).filter(
        PriceBookItem.store_id == store_id,
    ).order_by(PriceBookItem.id)
    if len(near) <= _CHUNK:
        items = items.filter(PriceBookItem.pos_code.in_(list(near)))
    codes = [(str(code), live) for code, live in items if code in near]
    whose = whose_sales(
        [code for code, live in codes if live],
        [code for code, live in codes if not live],
    )
    by_code = {way: mine[code] for way, code in whose.items() if code in mine}

    zone = _zone_of(db, store_id)
    until: date | None = None
    for day in sorted({s.count.counted_on for s in stocks.values()}, reverse=True):
        # Every line around the day, by the minute.
        of_day = [c for c, (s, *_) in by_code.items() if s.count.counted_on == day]
        lines = (
            db.query(
                PosTransactionLine.pos_code, PosTransactionLine.quantity,
                PosTransactionLine.amount_cents,
                func.coalesce(PosTransaction.ended_at, PosTransaction.started_at),
            )
            .join(PosTransaction, PosTransaction.id == PosTransactionLine.transaction_id)
            .filter(
                PosTransactionLine.store_id == store_id,
                PosTransactionLine.reporting_date >= day - _AROUND,
                PosTransactionLine.reporting_date < day + _AROUND,
                PosTransactionLine.status == LINE_STATUS_NORMAL,
                PosTransactionLine.is_fuel.is_(False),
                PosTransactionLine.pos_code != "",
                counts_toward_sales(),
            )
        )
        if len(of_day) <= _CHUNK:
            lines = lines.filter(PosTransactionLine.pos_code.in_(of_day))
        for code, quantity, amount, at in lines:
            found = by_code.get(code)
            if found is None or found[0].count.counted_on != day or at is None:
                continue
            stock, item_id, units = found
            if at > utc_to_local(stock.count.counted_at, zone):
                stock.add_sale(item_id, units, signed_quantity(quantity, amount))
        # Whole days after that, each read once: they count for every
        # item counted on this day or before.
        days = db.query(
            PosItemDaySale.pos_code, func.sum(PosItemDaySale.quantity),
        ).filter(
            PosItemDaySale.store_id == store_id,
            PosItemDaySale.business_date >= day + _AROUND,
        )
        if until is not None:
            days = days.filter(PosItemDaySale.business_date < until)
        if len(by_code) <= _CHUNK:
            days = days.filter(PosItemDaySale.pos_code.in_(list(by_code)))
        for code, quantity in days.group_by(PosItemDaySale.pos_code):
            found = by_code.get(code)
            if found is not None and found[0].count.counted_on <= day:
                found[0].add_sale(found[1], found[2], float(quantity or 0))
        until = day + _AROUND


def _sold_then(count: ItemCount) -> dict[tuple[int, int], float]:
    out: dict[tuple[int, int], float] = {}
    for item_id, units, quantity in count.sold_then or ():
        key = (int(item_id), int(units))
        out[key] = out.get(key, 0.0) + float(quantity)
    return out


def _stocks(
    db: Session, store_id: int, items: list[PriceBookItem],
) -> list[Stock]:
    counts = last_counts(
        db, store_id,
        [int(item.id) for item in items] if len(items) <= _CHUNK else None,
    )
    stocks = {
        int(item.id): Stock(
            item, counts[int(item.id)], sales=_sold_then(counts[int(item.id)]),
        )
        for item in items if int(item.id) in counts
    }
    if not stocks:
        return []
    # A deleted carton too: what it sold is gone from the shelf.
    for pack in db.query(PriceBookItem).filter(
        PriceBookItem.store_id == store_id,
        PriceBookItem.pack_of_item_id.isnot(None),
    ):
        stock = stocks.get(int(pack.pack_of_item_id))
        if stock is not None:
            stock.packs.append(pack)
    _add_received(db, store_id, stocks)
    _add_sold(db, store_id, stocks)
    return list(stocks.values())


def packs_of(db: Session, single: PriceBookItem) -> list[PriceBookItem]:
    """The cartons (and other packs) that hold it, smallest first."""
    return (
        db.query(PriceBookItem)
          .filter_by(
              store_id=single.store_id, pack_of_item_id=single.id,
              is_active=True,
          )
          .order_by(PriceBookItem.pack_units, PriceBookItem.id)
          .all()
    )


def stock_of(db: Session, store_id: int, item: PriceBookItem) -> Stock | None:
    """The shelf of an item, or of the single a carton holds. None while
    nobody counted it."""
    single = item if item.pack_of_item_id is None else item.pack_of
    found = _stocks(db, store_id, [single])
    return found[0] if found else None


def list_stock(
    db: Session, store_id: int, *,
    q: str = "", department_id: int | None = None, low: bool = False,
) -> tuple[list[Stock], int]:
    """Every counted item by name, and how many of them are low.
    ``low`` leaves only those."""
    query = db.query(PriceBookItem).filter(
        PriceBookItem.store_id == store_id,
        PriceBookItem.is_active.is_(True),
        PriceBookItem.pack_of_item_id.is_(None),
        PriceBookItem.id.in_(
            db.query(ItemCount.item_id).filter(ItemCount.store_id == store_id)
        ),
    )
    words = item_says(q)
    if words is not None:
        query = query.filter(words)
    if department_id is not None:
        query = query.filter(PriceBookItem.department_id == department_id)
    found = _stocks(
        db, store_id, query.order_by(PriceBookItem.name, PriceBookItem.id).all(),
    )
    low_ones = [stock for stock in found if stock.is_low]
    return (low_ones if low else found), len(low_ones)


def count_item(
    db: Session, item: PriceBookItem, quantity: float, *,
    by_name: str, at: datetime | None = None,
) -> Stock:
    """What a person counted, in single items. The stock starts from it.

    The store's timezone comes first: a count made at 9 PM in Texas is
    that day's, and the register's sales are matched to it by the
    minute. Without one both would be hours off."""
    store_id = int(item.store_id)
    lock_store(db, store_id)
    single = item if item.pack_of_item_id is None else item.pack_of
    when = at or utc_now()
    zone = _zone_of(db, store_id)
    if not zone:
        raise CatalogConflictError(
            "Set your store's timezone first (Setup, Store settings)."
        )
    db.add(ItemCount(
        store_id=store_id, item_id=family_root(item), quantity=quantity,
        counted_at=when, counted_on=local_day_of(when, zone),
        user_name=by_name[:120],
    ))
    db.flush()
    return _stocks(db, store_id, [single])[0]


def shelves(
    db: Session, store_id: int, single_ids: set[int],
) -> dict[int, Stock]:
    """The shelves of these single items, the counted ones."""
    db.flush()
    singles = db.query(PriceBookItem).filter(
        PriceBookItem.store_id == store_id, PriceBookItem.id.in_(single_ids),
    ).all()
    return {int(s.item.id): s for s in _stocks(db, store_id, singles)}


def keep_shelves(db: Session, store_id: int, was: dict[int, Stock]) -> None:
    """After an item was set up another way: ``was`` is what the shelves
    were before, and they still are, item by item."""
    for item_id, now in shelves(db, store_id, set(was)).items():
        then, sold = _sold_then(now.count), was[item_id].sales
        kept = {
            key: then.get(key, 0.0) + sold.get(key, 0.0) - now.sales.get(key, 0.0)
            for key in {**then, **sold, **now.sales}
        }
        now.count.sold_then = [
            [*key, quantity] for key, quantity in sorted(kept.items()) if quantity
        ] or None
    db.flush()


def holds_now(db: Session, carton: PriceBookItem) -> None:
    """How many it holds was typed wrong: it always held as many as it
    says now, for what came and what sold on its single's shelf."""
    store_id, single, units = (
        int(carton.store_id), int(carton.pack_of_item_id), pack_size(carton),
    )
    db.query(PurchaseInvoiceLine).filter_by(
        item_id=carton.id, shelf_item_id=single,
    ).update({PurchaseInvoiceLine.shelf_units: units}, synchronize_session="fetch")
    count = last_counts(db, store_id, [single]).get(single)
    if count is not None and count.sold_then:
        count.sold_then = [
            [item_id, units if item_id == carton.id else held, quantity]
            for item_id, held, quantity in count.sold_then
        ]
    db.flush()


def forget_counts(db: Session, item: PriceBookItem) -> int:
    """Stop following an item: its counts go."""
    gone = db.query(ItemCount).filter_by(
        store_id=item.store_id, item_id=family_root(item),
    ).delete(synchronize_session=False)
    db.flush()
    return int(gone)


__all__ = [
    "Stock", "count_item", "counted_on_day", "forget_counts",
    "holds_now", "keep_shelves", "last_counts", "list_stock", "needs_timezone",
    "packs_of", "sales_through", "shelves", "stock_of",
]
