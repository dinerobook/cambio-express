"""What an item cost, by date.

``ItemCost`` holds every cost an item had with the day it began. The one
in force on a day is the last by (from_date, set_at, id) that began by
then, so a sale of March is costed at March's cost
(``PosImport/Services/transaction_lines.py``) and an old invoice typed
late never changes what an item costs today.

* A cost typed on the item page or read from an import begins on the
  store's today (``prices.set_price_and_cost``).
* **Verify writes the cost** (``put_costs``): what the invoice's lines of
  the item came to, free goods included, over how many single items that
  was, from the invoice's date on. Goods sent back never change a cost,
  and neither does an invoice where the item was all free.
* **One rule for every day** (``_right``): the newest verified invoice,
  by its own date, says what an item cost, unless the store said its own
  cost since that one was first verified: a person typed it, or an invoice
  left it that is gone. It is worked out from what was said, never from
  how it stood: a corrected invoice is as if it had been right at once.
* **Nothing takes a cost back** (owner, 2026-12-27: "human mistake ko
  human mistake hi rehne do woo theek karega"). An invoice undone or
  deleted, or an item taken off it, leaves the price book as it is, a cost
  of the store's own from then on (``leave_costs``); who finds it wrong
  types the right one.
* A carton a person linked to its single shares one cost with it:
  whichever is bought or typed (``share_cost``) sets the cost of both,
  each by how many singles it holds. The rule is asked of the single,
  once for all of them (``_put_family``). Taken off, each keeps what it
  has.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from sqlalchemy import ColumnElement, Subquery, and_, func, or_
from sqlalchemy.orm import Session, selectinload

from api.Core.Clock import local_day_of, utc_now
from api.Modules.Catalog.Models import (
    ItemCost, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Services.prices import (
    By, cost_zone, note_cost, set_price_and_cost,
)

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


def _bought(
    invoice: PurchaseInvoice, only: int | None = None,
) -> dict[int, Bought]:
    """Family → what it came to on the invoice (``only`` this item's own
    lines). Not one that was all free, nor goods sent back."""
    out: dict[int, Bought] = {}
    for line in invoice.lines:
        if line.item is not None and not line.is_return and only in (None, line.item_id):
            it = out.setdefault(family_root(line.item), Bought())
            it.total_cents += int(line.line_total_cents or 0)
            it.units += line.units * pack_size(line.item)
            it.lines.append(line)
    return {
        root: it for root, it in out.items() if it.total_cents > 0 and it.units > 0
    }


Age = tuple[date, datetime, int]


def _age(invoice: Any, zone: str) -> Age:
    """From which day on a verified invoice says what its items cost: its
    own date, or the day it was first verified where that was sooner. The
    newest is the last of them; of one day, the one first verified last."""
    first = invoice.first_verified_at
    return min(invoice.invoice_date, local_day_of(first, zone)), first, int(invoice.id)


def _place(row: ItemCost) -> tuple[date, datetime, float]:
    """The last one counts; one just made is the newest there is."""
    return (row.from_date, row.set_at, row.id or float("inf"))


def _in_force(rows: list[ItemCost], day: date) -> ItemCost:
    """Before the first one: the first."""
    return max(
        (row for row in rows if row.from_date <= day), key=_place,
        default=min(rows, key=_place),
    )


def _right(rows: list[ItemCost], day: date, live: dict[int, Age], zone: str) -> ItemCost:
    """Who says what an item cost on a day, of all that was said of it
    till then: the newest verified invoice (``live``), or the store's own
    word (typed, or left by an invoice that is gone) when that came after
    it. An invoice is compared some days after its date: what was typed
    in between held until then. An emptied cost says nothing."""
    till = sorted((row for row in rows if row.from_date <= day), key=_place)
    newest = next((row for row in reversed(till) if row.invoice_id in live), None)
    own = next((row for row in reversed(till) if row.invoice_id not in live), None)
    if newest is None or own is None:
        return newest or own or min(rows, key=_place)
    if own.cost_cents and _place(own) > _place(newest) and (
        own.set_at > newest.set_at or day < local_day_of(newest.set_at, zone)
    ):
        return own
    return newest


def _from(
    db: Session, item: PriceBookItem, rows: list[ItemCost], day: date,
    right: ItemCost, cents: int,
) -> None:
    """From this day on the item costs what ``right`` says, unless it does."""
    there = _in_force(rows, day) if rows else None
    if there is None or (there.invoice_id, there.cost_cents) != (right.invoice_id, cents):
        after = there.set_at + timedelta(microseconds=1) if there else right.set_at
        rows.append(ItemCost(
            store_id=item.store_id, item_id=item.id, from_date=day,
            set_at=max(right.set_at, after), invoice_id=right.invoice_id,
            cost_cents=cents,
        ))
        db.add(rows[-1])


def _settle(
    db: Session, item: PriceBookItem, rows: list[ItemCost],
    live: dict[int, Age], zone: str, today: date,
) -> ItemCost:
    """Every day of an item right again, worked out from what was said and
    not from how it stood: each verified invoice says it once, from its
    own date on. Where the order of the rows alone would give a day to
    another one, it is said again on that day. → who says today's cost"""
    once: set[int] = set()
    for row in sorted(rows, key=_place):
        if row.invoice_id in live:
            if row.invoice_id in once:
                rows.remove(row)
                db.delete(row)
            once.add(int(row.invoice_id))
    said = list(rows)
    days = {today, *(row.from_date for row in said), *(
        local_day_of(row.set_at, zone) for row in said if row.invoice_id in live)}
    for day in sorted(days):
        right = _right(said, day, live, zone)
        _from(db, item, rows, day, right, int(right.cost_cents))
    return _right(said, today, live, zone)


def _put_family(
    db: Session, invoice: PurchaseInvoice, items: list[PriceBookItem],
    rows: dict[int, list[ItemCost]], bought: Bought,
    live: dict[int, Age], zone: str,
) -> dict[int, int]:
    """What a single and its cartons cost today, now that this invoice is
    verified. **The single is asked, once for all of them**: whatever is
    bought or typed on one of them is said of the single too, and what a
    carton cost before it was linked is not."""
    today = local_day_of(utc_now(), zone)
    since, first, bill = live[int(invoice.id)]
    before = {one: _in_force(its, today) for one, its in rows.items() if its}
    for item in items:
        its = rows[int(item.id)]
        for row in [row for row in its if row.invoice_id == bill]:
            its.remove(row)
            db.delete(row)
        its.append(ItemCost(
            store_id=item.store_id, item_id=item.id, from_date=since,
            set_at=first, invoice_id=bill, cost_cents=bought.cost_of(pack_size(item)),
        ))
        db.add(its[-1])
    db.flush()
    single, *cartons = sorted(items, key=lambda one: (pack_size(one), one.id))
    right = _settle(db, single, rows[int(single.id)], live, zone, today)
    said, one = int(right.cost_cents), pack_size(single)
    out, was = {int(single.id): said}, before.get(int(single.id))
    as_it_was = right.invoice_id != bill and was is not None and (
        was.invoice_id, was.cost_cents) == (right.invoice_id, said)
    for item in cartons:
        its, size, had = rows[int(item.id)], pack_size(item), before.get(int(item.id))
        _settle(db, item, its, live, zone, today)
        cents = Bought(said, one).cost_of(size)
        if as_it_was and had is not None and had.cost_cents:
            cents = int(had.cost_cents)
        elif same := [
            row for row in its if row.from_date <= today
            and (row.invoice_id if row.invoice_id in live else None)
            == (right.invoice_id if right.invoice_id in live else None)
            and abs(row.cost_cents * one - said * size) * 2 <= size + one
        ]:
            cents = int(max(same, key=_place).cost_cents)   # to the cent
        _from(db, item, its, today, right, cents)
        out[int(item.id)] = cents
    return out


def _cased(db: Session, invoice: PurchaseInvoice, items: Iterable[int]) -> set[int]:
    """The items that a newer verified invoice bought by the case."""
    zone = cost_zone(db, int(invoice.store_id))
    age = _age(invoice, zone)
    return {int(row.item_id) for row in db.query(
        PurchaseInvoiceLine.item_id, PurchaseInvoice.invoice_date,
        PurchaseInvoice.first_verified_at, PurchaseInvoice.id,
    ).join(
        PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id,
    ).filter(
        PurchaseInvoice.store_id == invoice.store_id,
        PurchaseInvoice.verified_at.isnot(None),
        PurchaseInvoice.invoice_date >= age[0],
        PurchaseInvoiceLine.item_id.in_(list(items)),
        PurchaseInvoiceLine.buy_unit == "case",
        PurchaseInvoiceLine.unit_cost_cents > 0,
        PurchaseInvoiceLine.is_return.is_(False),
    ).distinct() if _age(row, zone) > age}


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


Families = dict[int, list[PriceBookItem]]


def _put(
    db: Session, invoice: PurchaseInvoice, bought: dict[int, Bought], by_name: str,
) -> tuple[list[int], Families]:
    """What a verified invoice says of what was ``bought`` on it, in the
    price book. → (which items cost something else now, single → its
    family)"""
    db.flush()
    store_id, bill = int(invoice.store_id), int(invoice.id)
    zone = cost_zone(db, store_id)
    families = {
        root: them for root, members in _families(db, store_id, bought).items()
        if (them := [
            one for one in members if bought[root].cost_of(pack_size(one))])
    }
    rows: dict[int, list[ItemCost]] = {
        int(one.id): [] for them in families.values() for one in them}
    for row in db.query(ItemCost).filter(ItemCost.item_id.in_(list(rows))):
        rows[int(row.item_id)].append(row)
    live = {int(one.id): _age(one, zone) for one in db.query(
        PurchaseInvoice.id, PurchaseInvoice.invoice_date,
        PurchaseInvoice.first_verified_at,
    ).filter(
        PurchaseInvoice.store_id == store_id,
        PurchaseInvoice.verified_at.isnot(None),
        PurchaseInvoice.id.in_({bill, *(
            row.invoice_id for its in rows.values() for row in its
            if row.invoice_id is not None
        )}),
    )}
    changed: list[int] = []
    for root, items in families.items():
        costs = _put_family(
            db, invoice, items, {int(one.id): rows[int(one.id)] for one in items},
            bought[root], live, zone,
        )
        changed += [int(item.id) for item in items if set_price_and_cost(
            db, item, price_cents=int(item.price_cents or 0),
            cost_cents=costs[int(item.id)], by=By("invoice", by_name),
        )]
    db.flush()
    return changed, families


def put_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> list[int]:
    """The invoice is verified: from its date on its items cost what it
    says, and today too when it is the newest. Which of them cost
    something else now. No price changes: what is worth a look is under
    Prices to check."""
    bought = _bought(invoice)
    changed, families = _put(db, invoice, bought, by_name)
    leave_costs(db, invoice, for_good=True, still_on=[
        int(one.id) for them in families.values() for one in them])
    cased = _cased(db, invoice, [
        int(one.id) for them in families.values() for one in them])
    for root, items in families.items():
        for item in items:
            if int(item.id) not in cased:
                _put_case(item, bought[root])
            if item.vendor_id is None and invoice.vendor.is_active:
                item.vendor_id = invoice.vendor_id
    db.flush()
    return changed


def put_again(
    db: Session, carton: PriceBookItem, by: By, *, linked: bool,
) -> bool:
    """The carton holds another number than was typed, or it was
    ``linked`` to a single that has no cost yet: what was paid is what the
    invoices say, so each says anew what one costs. Is today's cost an
    invoice's? One typed since is for the person to judge."""
    db.flush()
    zone = cost_zone(db, int(carton.store_id))
    single, today = family_root(carton), local_day_of(utc_now(), zone)
    asked = int(carton.id) if linked else single
    bills = {int(bill.id): bill for bill in db.query(PurchaseInvoice).filter(
        PurchaseInvoice.verified_at.isnot(None), PurchaseInvoice.id.in_(
            db.query(ItemCost.invoice_id).filter(ItemCost.item_id == asked)),
    )}

    def an_invoice_says(item_id: int) -> bool:
        now = cost_in_force(db, item_id, today)
        return now is not None and now.invoice_id in bills

    if linked and not an_invoice_says(asked):
        return False
    for bill in sorted(bills.values(), key=lambda bill: _age(bill, zone)):
        said = _bought(bill, only=int(carton.id) if linked else None)
        _put(db, bill, {root: it for root, it in said.items() if root == single}, by.name)
    return an_invoice_says(single)


def leave_costs(
    db: Session, invoice: PurchaseInvoice, *, still_on: Iterable[int] = (),
    for_good: bool = False,
) -> None:
    """An invoice stops counting, or says nothing any more of an item (all
    but those ``still_on`` it): what that one costs today stays, the
    store's own cost from now on. Unless that is ``for_good``, the rows
    keep its number: verified again, it writes them anew."""
    db.flush()
    bill, zone = int(invoice.id), cost_zone(db, int(invoice.store_id))
    now = utc_now()
    said = [now]
    if invoice.first_verified_at is not None:   # and the day it was compared
        said.insert(0, invoice.first_verified_at)
    rows: dict[int, list[ItemCost]] = {}
    for row in db.query(ItemCost).filter(ItemCost.item_id.in_(
        db.query(ItemCost.item_id).filter(ItemCost.invoice_id == bill)
    ), ItemCost.item_id.notin_(list(still_on))):
        rows.setdefault(int(row.item_id), []).append(row)
    for its in rows.values():
        for at in said if invoice.verified_at is not None else ():
            day = local_day_of(at, zone)
            there = _in_force(its, day)
            if there.invoice_id == bill and (there.from_date, there.set_at) < (day, at):
                its.append(ItemCost(
                    store_id=there.store_id, item_id=there.item_id, from_date=day,
                    set_at=at, invoice_id=bill, cost_cents=there.cost_cents,
                ))
                db.add(its[-1])
        for row in its:
            if for_good and row.invoice_id == bill:
                row.invoice_id = None
    db.flush()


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
            cents = typed.cost_of(pack_size(other))
            if not set_price_and_cost(
                db, other, price_cents=int(other.price_cents or 0),
                cost_cents=cents, by=by, looked=False,
            ):
                note_cost(db, other, cents)     # said, be it the same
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
    "cost_in_force", "costs_by_day", "family_root", "held_on", "leave_costs",
    "pack_size", "purchases_query", "put_again", "put_costs", "share_cost",
]
