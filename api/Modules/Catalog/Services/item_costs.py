"""What an item cost, by date.

``ItemCost`` holds every cost an item had with the day it began. The one
in force on a day is the last by (from_date, set_at, id) that began by
then, so a sale of March is costed at March's cost
(``PosImport/Services/transaction_lines.py``) and an old invoice typed
late never changes what an item costs today.

* A cost typed on the item page or read from an import begins on the
  store's today (``prices.set_price_and_cost``).
* A purchase invoice's cost begins on the invoice's date
  (``settle_costs``): what its lines of the item came to, free
  goods included, over how many single items that was. Goods sent back
  never change a cost, and neither does an invoice where the item was
  all free. Only a verified invoice says what anything cost.
* The newest invoice of an item beats a cost typed by hand before it was
  verified: its cost begins again on the day it was. An older invoice
  does not: today's cost stays.
* The invoice rows are worked out from ALL the invoices of the item each
  time one of them is verified, corrected or deleted (``settle_costs``),
  so the order they were typed in, or a correction, never matters. Each
  counts as set when it was first verified: it beats neither a later
  invoice nor a cost typed since.
* A carton and its single share one cost: whichever was bought or typed
  (``share_cost``) sets the cost of all of them, each by how many
  singles it holds. One typed on a carton is written down on its single,
  as so much for so many (``typed_item``), and the carton goes by that:
  36.00 for a carton of 10 stays 36.00 when it turns out to hold 12.
* From the day a carton is linked it costs what the single does
  (``join_cost``: a row that ``follows`` it, worked out again whenever
  the single's costs are). Before that day their invoices say what both
  cost, and what it cost itself where there is none. Taken off, that row
  stays as it stands; put back, it follows again.
* Parted again (``part_ways``) each goes by its own lines from then on,
  and what it cost until then stays. A row kept that way remembers the
  day its invoice's cost began (``kept_from``) and whose lines said it
  (``kept_items``). It goes when one of those lines is corrected
  (``settle_invoice``) and that invoice says a cost of its item itself;
  one it does not (not on it, all free, sent back) has nothing else to
  go by.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Container, Iterable, NamedTuple

from sqlalchemy import ColumnElement, Subquery, and_, func, or_
from sqlalchemy.orm import Session, selectinload

from api.Core.Clock import local_day_of, utc_now
from api.Modules.Catalog.Models import (
    ItemCost, PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Services.prices import (
    By, cost_today, cost_zone, decided_at, note_cost, set_price_and_cost,
)

_ORDER = (ItemCost.from_date, ItemCost.set_at, ItemCost.id)
# A carton whose single costs nothing now, or that holds another one now,
# has nothing to follow: that row says nothing until it has again.
_SAYS = or_(ItemCost.follows.is_(None), ItemCost.cost_cents > 0)


def _worked_out(row: ItemCost) -> bool:
    """What the invoices say, as against typed by hand, kept or
    following the single."""
    return (
        row.invoice_id is not None and row.kept_from is None
        and row.follows is None
    )


def cost_in_force(db: Session, item_id: int, day: date) -> ItemCost | None:
    return (
        db.query(ItemCost)
          .filter(ItemCost.item_id == item_id, ItemCost.from_date <= day, _SAYS)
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
        .filter(ItemCost.store_id == store_id, _SAYS)
        .subquery()
    )


def held_on(costs: Subquery, item_id: Any, day: Any) -> ColumnElement[bool]:
    """The join condition of ``costs_by_day`` on an item and a day."""
    return and_(
        costs.c.item_id == item_id,
        or_(costs.c.is_first.is_(True), costs.c.from_date <= day),
        or_(costs.c.until_date.is_(None), costs.c.until_date > day),
    )


# ── The case ───────────────────────────────────────────────

# How many it holds, its price, the discount on it.
Case = tuple[int | None, int | None, int | None]


def case_now(item: PriceBookItem) -> Case:
    return item.case_size, item.case_cost_cents, item.case_discount_cents


def typed_case(item: PriceBookItem) -> Case:
    return (
        item.typed_case_size, item.typed_case_cost_cents,
        item.typed_case_discount_cents,
    )


def type_case(item: PriceBookItem) -> None:
    """The case as it stands is what a person says it is, from now on."""
    (
        item.typed_case_size, item.typed_case_cost_cents,
        item.typed_case_discount_cents,
    ) = case_now(item)
    item.typed_case_at = utc_now()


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
            if family_root(item) in out:
                out[family_root(item)].append(item)
    return out


def family_of(db: Session, item: PriceBookItem) -> list[PriceBookItem]:
    """The single and everything that holds it, deleted ones too."""
    root = family_root(item)
    return _families(db, int(item.store_id), [root])[root]


class _Line(NamedTuple):
    quantity: float
    buy_unit: Any
    units_per_case: Any
    is_return: bool
    unit_cents: int
    cents: int


# Item → what the lines of one invoice say about it.
Said = dict[int, list[_Line]]


def said_by(invoice: PurchaseInvoice) -> Said:
    """What the invoice says about each item, to tell which of them a
    save changed."""
    out: Said = {}
    for line in invoice.lines:
        if line.item is not None:
            out.setdefault(int(line.item.id), []).append(_Line(
                float(line.quantity or 0), line.buy_unit,
                line.units_per_case, bool(line.is_return),
                int(line.unit_cost_cents or 0), int(line.line_total_cents or 0),
            ))
    return out


def _counted_at(invoice: PurchaseInvoice) -> datetime:
    """When it was verified for the first time."""
    return invoice.first_verified_at or datetime.combine(
        invoice.invoice_date, time(),
    )


def _came_on(invoice: PurchaseInvoice, zone: str) -> date:
    """The day its goods came: its own date, or the day it was verified
    for one dated ahead."""
    return min(invoice.invoice_date, local_day_of(_counted_at(invoice), zone))


@dataclass(frozen=True)
class _Bill:
    """An invoice that says what a family cost."""

    invoice: PurchaseInvoice
    lines: list[PurchaseInvoiceLine]
    bought: Bought

    @property
    def counted_at(self) -> datetime:
        return _counted_at(self.invoice)


def _bills(
    db: Session, store_id: int, roots: set[int], without: int | None,
) -> dict[int, list[_Bill]]:
    """Family → the verified invoices it was bought on, oldest first.
    Not one where it was all free, nor goods sent back."""
    root = func.coalesce(PriceBookItem.pack_of_item_id, PriceBookItem.id)
    query = (
        db.query(PurchaseInvoiceLine, PurchaseInvoice, PriceBookItem)
          .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id)
          .join(PriceBookItem, PriceBookItem.id == PurchaseInvoiceLine.item_id)
          .filter(
              PurchaseInvoice.store_id == store_id, root.in_(roots),
              PurchaseInvoice.verified_at.isnot(None),
              PurchaseInvoiceLine.is_return.is_(False),
          )
          .order_by(
              PurchaseInvoice.invoice_date, PurchaseInvoice.id,
              PurchaseInvoiceLine.id,
          )
    )
    if without is not None:
        query = query.filter(PurchaseInvoice.id != without)
    found: dict[tuple[int, int], tuple[PurchaseInvoice, list[Any]]] = {}
    for line, invoice, item in query:
        key = (family_root(item), int(invoice.id))
        found.setdefault(key, (invoice, []))[1].append((line, item))
    out: dict[int, list[_Bill]] = {}
    for (family, _), (invoice, rows) in found.items():
        cents = sum(int(line.line_total_cents or 0) for line, _ in rows)
        units = sum(line.units * pack_size(item) for line, item in rows)
        if cents > 0 and units > 0:
            out.setdefault(family, []).append(
                _Bill(invoice, [line for line, _ in rows], Bought(cents, units))
            )
    return out


# (from_date, set_at, the invoice)
_Begins = tuple[date, datetime, _Bill]


def _in_order(bills: list[_Bill], zone: str) -> list[tuple[date, date, _Bill]]:
    """As their goods came, oldest first. (the day, the day it was first
    verified, the invoice)"""
    return sorted((
        (_came_on(bill.invoice, zone), local_day_of(bill.counted_at, zone), bill)
        for bill in bills
    ), key=lambda row: row[0])                  # of one day: as they came


def _begins(
    bills: list[_Bill], zone: str, kept: list[ItemCost],
) -> list[_Begins]:
    """The days on which these invoices' costs begin: each on its own
    date (one dated ahead: when it was verified), and once more on the
    day it was verified unless a newer one had begun by then. The newest
    is the one whose cost began last. ``kept``: what the single kept from
    invoices it shared once; those came on their days too, also one that
    was deleted since. The same whenever it is asked: nothing here looks
    at today."""
    days_of = _in_order(bills, zone)
    first = [row[0] for row in days_of]
    out: list[_Begins] = []
    # Of two that begin on one day the newer one wins, whichever was
    # verified first: the older one steps behind it, so a cost typed since
    # the newer one still wins over both.
    set_at: dict[date, datetime] = {}
    for i, (began, counted, bill) in reversed(list(enumerate(days_of))):
        days = [began]
        later = [
            row for row in kept
            if (row.kept_from, row.kept_bill or 0) > (began, int(bill.invoice.id))
        ]
        newer = [*first[i + 1:], *(row.kept_from for row in later)]
        if counted > began and all(day > counted for day in newer):
            days.append(counted)
        for day in days:
            at = min((bill.counted_at, *(
                one - timedelta(microseconds=1) for one in (
                    *([set_at[day]] if day in set_at else []),
                    *(row.set_at for row in later if row.from_date == day),
                )
            )))
            set_at[day] = at
            out.append((day, at, bill))
    return out


def _goes_on(
    rows: Iterable[ItemCost], bills: list[_Bill], zone: str,
) -> list[_Begins]:
    """Somebody took a typed cost away (the box emptied, or a deleted
    item added again without one). No cost typed is no cost of 0: from
    there on the item costs what the newest invoice of a day until then
    says, one verified later too: its cost is the item's from its date.
    Where what it cost from that moment on was kept, an older one says
    nothing, and a newer one comes after it."""
    tick, rows = timedelta(microseconds=1), list(rows)
    kept = {
        (row.from_date, row.set_at): (row.kept_from, row.kept_bill or 0)
        for row in rows if row.kept_from is not None
    }
    out: list[_Begins] = []
    for row in rows:
        if row.invoice_id is None and not row.cost_cents and row.follows is None:
            by_then = [
                (began, int(bill.invoice.id), bill)
                for began, _, bill in _in_order(bills, zone) if began <= row.from_date
            ]
            if not by_then:
                continue
            began, bill_id, bill = by_then[-1]
            at, newer = row.set_at + tick, False
            while (there := kept.get((row.from_date, at))) is not None:
                newer = newer or there > (began, bill_id)
                at += tick
            if not newer:
                out.append((row.from_date, at, bill))
    return out


def _follow(db: Session, item: PriceBookItem, cents: int, says: int | None) -> None:
    """From the store's today on this carton costs what its single does."""
    store_id = int(item.store_id)
    db.add(ItemCost(
        store_id=store_id, item_id=int(item.id), follows=family_root(item),
        from_date=cost_today(db, store_id), set_at=utc_now(),
        cost_cents=cents, invoice_id=says,
    ))


def _place(row: ItemCost) -> tuple[date, datetime, float]:
    """The last one counts; one just made is the newest there is."""
    return (row.from_date, row.set_at, row.id or float("inf"))


def _in_force(rows: list[ItemCost], today: date) -> ItemCost | None:
    return max((
        r for r in rows
        if r.from_date <= today and (r.cost_cents or r.follows is None)
    ), key=_place, default=None)


def _typed_on_a_carton(row: ItemCost) -> Bought | None:
    return Bought(
        int(row.typed_cents or 0), int(row.typed_units or 1),
    ) if row.typed_item is not None else None


def _followed(
    single: list[ItemCost], day: date, item: PriceBookItem,
    bills: Iterable[_Bill],
) -> tuple[int, int | None]:
    """What a carton costs when its single has these costs, and the
    invoice that says so."""
    there = _in_force(single, day)
    if there is None:
        return 0, None
    if _worked_out(there):
        for bill in bills:
            if bill.invoice.id == there.invoice_id:
                return bill.bought.cost_of(pack_size(item)), int(bill.invoice.id)
    typed = _typed_on_a_carton(there)
    if typed is not None:
        return typed.cost_of(pack_size(item)), None
    return int(there.cost_cents) * pack_size(item), there.invoice_id


def _undecide(
    item: PriceBookItem, gone: list[ItemCost], rows: list[ItemCost],
    right: dict[int, int], says: Container[int],
) -> None:
    """The price was decided at a cost no invoice ``says`` any more (it was
    typed wrong, or the invoice was deleted): it counts as decided at
    the cost before that one. None before, or one the price is no good
    for either = never decided. A cost typed on a carton with the wrong
    number in it was the ``right`` one all along."""
    decided = int(item.price_cost_cents or 0)
    if (
        decided == 0 or decided in says
        or decided in {int(row.cost_cents) for row in rows}
    ):
        return
    if right.get(decided):
        item.price_cost_cents = decided_at(item, right[decided])
        return
    wrong = [row for row in gone if int(row.cost_cents) == decided]
    if not wrong:
        return
    at = max(wrong, key=_place)
    before = max((
        row for row in rows
        if row.invoice_id != at.invoice_id and _place(row) < _place(at)
    ), key=_place, default=None)
    item.price_cost_cents = decided_at(
        item, int(before.cost_cents) if before is not None else 0,
    )


def _case_of(item: PriceBookItem, bill: _Bill) -> Case | None:
    """The case as the invoice bought it: how many it holds, its price,
    and the discount when it came to less. Bought by the piece says
    nothing about the case."""
    line = next((
        row for row in reversed(bill.lines)
        if row.item_id == item.id and row.buy_unit == "case"
        and row.units_per_case and row.unit_cost_cents
    ), None)
    if line is None:
        return None
    size, asked = int(line.units_per_case), int(line.unit_cost_cents)
    paid = bill.bought.cost_of(size * pack_size(item))
    return size, max(asked, paid), asked - paid if paid < asked else None


def _settle_case(item: PriceBookItem, bills: Iterable[_Bill]) -> None:
    """The case is as the newest invoice says that bought one, unless a
    person typed it since that one was first verified: the rule of the
    cost. Asked anew at every change, so an invoice taken back or
    corrected leaves nothing of itself behind. ``bills``: newest first."""
    case = typed_case(item)
    for bill in bills:
        said = _case_of(item, bill)
        if said is not None:
            if item.typed_case_at is None or item.typed_case_at <= bill.counted_at:
                case = said
            break
    item.case_size, item.case_cost_cents, item.case_discount_cents = case


def settle_costs(
    db: Session, store_id: int, families: set[int], *, by: By = By(),
    bill_id: int | None = None, without: int | None = None,
    goes: Container[int] = (), today_stays: bool = False,
) -> list[int]:
    """Work out what these families cost, and since when, from all their
    invoices and what was typed by hand. ``bill_id``: the invoice whose
    lines changed or that is verified; ``without``: the one being deleted;
    ``goes``: the kept rows it no longer says; one that followed another
    single says nothing until the item is back there, but stays.
    ``today_stays``: no invoice
    changed, so what they cost today does not either. Which items cost
    something else now."""
    if not families:
        return []
    db.flush()
    zone = cost_zone(db, store_id)
    today = local_day_of(utc_now(), zone)
    members = _families(db, store_id, families)
    bills = _bills(db, store_id, families, without)
    of_item: dict[int, list[ItemCost]] = {
        int(item.id): [] for items in members.values() for item in items
    }
    for row in db.query(ItemCost).filter(ItemCost.item_id.in_(list(of_item))):
        of_item[int(row.item_id)].append(row)

    # First every row, then one flush, then what each item costs now.
    after: dict[int, list[ItemCost]] = {}
    # Item → what was typed on a carton, or came of it: as it was → with
    # the right number in the carton.
    right: dict[int, dict[int, int]] = {}
    for root, items in members.items():
        own = bills.get(root, [])
        begins = _begins(own, zone, [
            row for row in of_item.get(root, [])
            if row.kept_from is not None and row.id not in goes
        ])
        cartons = {
            int(item.id): pack_size(item) for item in items if item.id != root
        }
        # The single first: a carton that follows it reads its costs.
        for item in sorted(items, key=lambda one: int(one.id) != root):
            rows = of_item[int(item.id)]
            holds = cartons if item.id == root else {}
            gone = [row for row in rows if row.id in goes and row.follows is None]
            have = [row for row in rows if _worked_out(row)]
            want = {
                (day, at, int(bill.invoice.id), bill.bought.cost_of(pack_size(item)))
                for day, at, bill in (*begins, *_goes_on(
                    (row for row in rows if row.id not in goes), own, zone,
                ))
            }
            same = [row for row in have if (
                row.from_date, row.set_at, int(row.invoice_id), int(row.cost_cents),
            ) in want]
            follow: list[ItemCost] = []
            for row in rows:
                carton = holds.get(int(row.typed_item or 0))
                if carton not in (None, row.typed_units):
                    # Typed on a carton that holds another number now.
                    gone.append(row)
                    follow.append(ItemCost(
                        store_id=store_id, item_id=int(item.id),
                        from_date=row.from_date, set_at=row.set_at,
                        cost_cents=Bought(int(row.typed_cents), carton).cost_of(1),
                        typed_item=row.typed_item, typed_cents=row.typed_cents,
                        typed_units=carton,
                    ))
                if row.follows is None:
                    continue
                if row.follows == item.pack_of_item_id:
                    cents, says = _followed(
                        after.get(root, of_item[root]), row.from_date, item, own,
                    )
                    if (cents, says) == (int(row.cost_cents), row.invoice_id):
                        continue
                elif row.id in goes:
                    cents, says = 0, None
                else:
                    continue
                gone.append(row)
                follow.append(ItemCost(
                    store_id=store_id, item_id=int(item.id), follows=row.follows,
                    from_date=row.from_date, set_at=row.set_at,
                    invoice_id=says, cost_cents=cents,
                ))
            if len(same) == len(have) == len(want) and not gone:
                continue
            made = [
                ItemCost(
                    store_id=store_id, item_id=int(item.id), from_date=day,
                    set_at=at, invoice_id=bill, cost_cents=cents,
                ) for day, at, bill, cents in sorted(want - {
                    (row.from_date, row.set_at, int(row.invoice_id), int(row.cost_cents))
                    for row in same
                })
            ]
            for row in (*have, *gone):
                if row not in same:
                    db.delete(row)
            if item.id == root or right.get(root):
                right[int(item.id)] = {
                    int(old.cost_cents): int(new.cost_cents)
                    for old in gone for new in follow
                    if (old.from_date, old.set_at) == (new.from_date, new.set_at)
                    and old.invoice_id is None and new.invoice_id is None
                }
            made += follow
            db.add_all(made)
            after[int(item.id)] = [
                row for row in rows if not _worked_out(row) and row not in gone
            ] + same + made
    places = {
        item_id: [(row, _place(row)) for row in of_item[item_id]]
        for item_id in after
    }
    db.flush()

    changed: list[int] = []
    for root, items in members.items():
        by_id = {int(bill.invoice.id): bill for bill in bills.get(root, [])}
        newest_first = [
            bill for _, _, bill in reversed(_in_order(bills.get(root, []), zone))
        ]
        for item in items:
            item_id = int(item.id)
            was = max(
                (
                    pair for pair in places.get(item_id, [])
                    if pair[1][0] <= today
                    and (pair[0].cost_cents or pair[0].follows is None)
                ),
                key=lambda pair: pair[1], default=(None, None),
            )[0]
            rows = after.get(item_id, of_item[item_id])
            now = _in_force(rows, today)
            _settle_case(item, newest_first)
            costs = int(item.cost_cents or 0)
            if today_stays and costs > 0:
                continue
            if item_id in after:
                _undecide(
                    item, [r for r in of_item[item_id] if r.invoice_id is not None],
                    rows, right.get(item_id, {}),
                    {
                        *(bill.bought.cost_of(pack_size(item)) for bill in newest_first),
                        # Those only the single keeps, of what left it.
                        *(int(row.cost_cents) * pack_size(item)
                          for row in after.get(root, of_item[root])
                          if row.invoice_id is not None),
                    },
                )
                bought = now is not None and now.invoice_id is not None
                if set_price_and_cost(
                    db, item, price_cents=int(item.price_cents or 0),
                    cost_cents=int(now.cost_cents) if now is not None else 0,
                    by=By("invoice", by.name) if bought else by,
                    looked=False, dated=False,
                ):
                    changed.append(item_id)
            led = was.invoice_id if was is not None else None
            leads = now.invoice_id if now is not None and _worked_out(now) else None
            if leads is not None and item.vendor_id is None and (
                leads == bill_id or (item_id in after and leads != led)
            ):
                vendor = by_id[int(leads)].invoice.vendor
                item.vendor_id = vendor.id if vendor.is_active else None
    db.flush()
    return changed


def settle_invoice(
    db: Session, invoice: PurchaseInvoice, was: Said, now: Said, *,
    moved: bool = False, deleted: bool = False, by_name: str = "",
) -> list[int]:
    """An invoice says something else than it did (``said_by``; nothing
    while it is not verified): what its items cost is worked out again,
    and what an item on it kept goes where a line that said so changed.
    What this changed nothing about is left alone. ``moved``: its date
    changed too. Which items cost something else now."""
    db.flush()
    bill = int(invoice.id)
    root = {
        int(item.id): family_root(item) for item in db.query(PriceBookItem)
        .filter(PriceBookItem.id.in_({*was, *now}))
    }
    changed = {item for item in root if moved or was.get(item) != now.get(item)}
    families = {root[item] for item in changed}
    # Those it says a cost of: not one that was all free or sent back.
    on = {
        root[item] for said in (was, now) for item, lines in said.items()
        if item in root and any(line.cents and not line.is_return for line in lines)
    }
    again, goes = set(families), set()
    for row, item in (
        db.query(ItemCost, PriceBookItem)
          .join(PriceBookItem, PriceBookItem.id == ItemCost.item_id)
          .filter(ItemCost.invoice_id == bill, ItemCost.kept_from.isnot(None))
    ):
        its = family_root(item)
        if its in on and (its in families or changed & set(row.kept_items or ())):
            goes.add(int(row.id))
            again.add(its)
    return settle_costs(
        db, int(invoice.store_id), again, by=By("invoice", by_name), goes=goes,
        bill_id=None if deleted else bill, without=bill if deleted else None,
    )


def drop_invoice_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> None:
    """A deleted invoice's costs go; each item costs what it would
    without it."""
    bill = int(invoice.id)
    settle_invoice(
        db, invoice, said_by(invoice), {}, deleted=True, by_name=by_name,
    )
    db.query(ItemCost).filter_by(invoice_id=bill).update(
        {ItemCost.invoice_id: None}, synchronize_session=False,
    )


def _cost_rows(
    db: Session, items: list[PriceBookItem],
) -> dict[int, list[ItemCost]]:
    out: dict[int, list[ItemCost]] = {int(item.id): [] for item in items}
    for row in db.query(ItemCost).filter(ItemCost.item_id.in_(list(out))):
        out[int(row.item_id)].append(row)
    return out


@dataclass(frozen=True)
class _Was:
    """A cost an item had, and what said so."""

    place: tuple[date, datetime, float]
    cents: int
    invoice_id: int | None
    kept_from: date | None
    kept_bill: int | None
    kept_items: list[int] | None


def _date_it(db: Session, item: PriceBookItem, rows: list[ItemCost], today: date) -> None:
    """One saved without its first dated cost has the one it has."""
    now, costs = _in_force(rows, today), int(item.cost_cents or 0)
    if costs > 0 and (now is None or int(now.cost_cents) != costs):
        note_cost(db, item, costs)
        db.flush()


def _keep_costs(
    db: Session, items: list[PriceBookItem], was: dict[int, list[_Was]],
) -> None:
    """What these cost until now, today included, is what it ``was``."""
    if not items:
        return
    store_id = int(items[0].store_id)
    today = cost_today(db, store_id)
    for item in items:
        item_id = int(item.id)
        rows = _cost_rows(db, [item])[item_id]
        for day in sorted(
            {one.place[0] for one in was[item_id]} | {row.from_date for row in rows}
        ):
            before = max(
                (one for one in was[item_id] if one.place[0] <= day),
                key=lambda one: one.place, default=None,
            )
            now = _in_force(rows, day)
            if (
                day > today or before is None or not before.cents
                or (now is not None and int(now.cost_cents) == before.cents)
            ):
                continue
            set_at = before.place[1]
            if now is not None and now.from_date == day:
                set_at = max(set_at, now.set_at + timedelta(microseconds=1))
            row = ItemCost(
                store_id=store_id, item_id=item_id, from_date=day, set_at=set_at,
                cost_cents=before.cents, invoice_id=before.invoice_id,
                kept_from=before.kept_from, kept_bill=before.kept_bill,
                kept_items=before.kept_items,
            )
            db.add(row)
            db.flush()
            rows.append(row)
        _date_it(db, item, rows, today)


def part_ways(db: Session, items: list[PriceBookItem]) -> None:
    """``items``: everything that shared one cost, some of which no longer
    do. From here on each goes by its own lines, and what it cost until
    now stays, with what said so."""
    db.flush()
    if not items:
        return
    store_id, zone = int(items[0].store_id), cost_zone(db, int(items[0].store_id))
    family = {int(item.id): family_root(item) for item in items}
    root = func.coalesce(PriceBookItem.pack_of_item_id, PriceBookItem.id)
    # The invoices that say a cost of a family (as ``_bills`` reads them:
    # not all free, not only sent back), and the items on each.
    on: set[tuple[int, int]] = set()
    said: dict[int, list[int]] = {}
    for its, item_id, invoice_id, costs_it in (
        db.query(
            root, PriceBookItem.id, PurchaseInvoiceLine.invoice_id,
            and_(PurchaseInvoiceLine.is_return.is_(False),
                 PurchaseInvoiceLine.line_total_cents > 0),
        )
          .select_from(PurchaseInvoiceLine)
          .join(PriceBookItem, PriceBookItem.id == PurchaseInvoiceLine.item_id)
          .filter(
              PriceBookItem.store_id == store_id, root.in_(set(family.values())),
          )
          .distinct()
          .order_by(PriceBookItem.id)
    ):
        if costs_it:
            on.add((int(its), int(invoice_id)))
        its_items = said.setdefault(int(invoice_id), [])
        if int(item_id) in family and int(item_id) not in its_items:
            its_items.append(int(item_id))
    costs = _cost_rows(db, items)
    came = {
        int(invoice.id): _came_on(invoice, zone)
        for invoice in db.query(PurchaseInvoice).filter(PurchaseInvoice.id.in_({
            int(row.invoice_id) for rows in costs.values() for row in rows
            if row.invoice_id is not None
        }))
    }

    was: dict[int, list[_Was]] = {}
    for item_id, rows in costs.items():
        # One that joined another single, or none, follows nobody here.
        left = family[item_id] == item_id or family[item_id] not in family
        was[item_id] = []
        for row in rows:
            if row.follows is not None and not row.cost_cents:
                continue                        # it says nothing
            kept = row.kept_from, row.kept_bill, row.kept_items
            if row.kept_from is None and row.invoice_id is not None:
                bill = int(row.invoice_id)
                kept = came[bill], bill, said.get(bill, [])
            was[item_id].append(_Was(
                _place(row), int(row.cost_cents), row.invoice_id, *kept,
            ))
            if (row.follows is not None and left) or (
                _worked_out(row) and (family[item_id], int(row.invoice_id)) not in on
            ):
                row.kept_from, row.kept_bill, row.kept_items = kept
    db.flush()
    # One that joined another single goes by that one (``join_cost``).
    apart = {
        root for root, members in _families(
            db, store_id, set(family.values()),
        ).items() if all(int(member.id) in family for member in members)
    }
    settle_costs(db, store_id, apart, today_stays=True)
    _keep_costs(
        db, [item for item in items if family[int(item.id)] in apart], was,
    )


# ── Typed by hand ──────────────────────────────────────────


def share_cost(
    db: Session, item: PriceBookItem, by: By,
    but: set[int] | frozenset[int] = frozenset(),
) -> None:
    """What was typed on a carton or on its single, on the others too:
    the single costs it, be it what it did before, and every carton goes
    by the single. ``but`` these: a file gave each its own cost."""
    db.flush()
    root = family_root(item)
    if item.id != root and root in but:
        return
    typed = Bought(int(item.cost_cents or 0), pack_size(item))
    for other in family_of(db, item):
        if other.id != item.id and int(other.id) in but:
            note_cost(db, other, int(other.cost_cents or 0))
            continue
        costs = typed.cost_of(pack_size(other))
        if other.id != item.id:
            set_price_and_cost(
                db, other, price_cents=int(other.price_cents or 0),
                cost_cents=costs, by=by, looked=False, dated=False,
            )
            if not costs:
                note_cost(db, other, 0)
        if costs and other.id != root:
            _follow(db, other, costs, None)
        elif costs and item.id != root:
            db.add(ItemCost(
                store_id=int(other.store_id), item_id=root, cost_cents=costs,
                from_date=cost_today(db, int(other.store_id)), set_at=utc_now(),
                typed_item=int(item.id), typed_cents=typed.total_cents,
                typed_units=int(typed.units),
            ))
    db.flush()


def forget_cost(db: Session, item: PriceBookItem) -> None:
    """A deleted item that is brought back with no cost: what was typed
    before is no cost of it from today on (``_goes_on``)."""
    was = cost_in_force(db, int(item.id), cost_today(db, int(item.store_id)))
    if was is not None and was.cost_cents:
        note_cost(db, item, 0)
        db.flush()


def _made_one(db: Session, item: PriceBookItem, by: By) -> list[_Bill]:
    """An item just became the carton of another: where an invoice says
    what they cost, both go by it, from its date. What one of them kept
    from a time apart is worked out again: where the lines that said it
    are all of this family, or their invoice says something about it.
    And what the carton has from another single gives way from the day
    this one's own invoices begin. The invoices."""
    root, store_id = family_root(item), int(item.store_id)
    zone = cost_zone(db, store_id)
    bills = _bills(db, store_id, {root}, None).get(root, [])
    theirs = {int(bill.invoice.id) for bill in bills}
    first = min((_came_on(bill.invoice, zone) for bill in bills), default=None)
    rows = _cost_rows(db, family_of(db, item))
    goes: set[int] = set()
    for row in (row for of in rows.values() for row in of):
        if row.follows == root and row.item_id == item.id:      # it is back
            row.kept_from = row.kept_bill = row.kept_items = None
        elif row.kept_from is not None and (
            row.invoice_id in theirs
            or (row.kept_items and set(row.kept_items) <= set(rows))
        ):
            goes.add(int(row.id))
    too = {
        (row.from_date, row.invoice_id) for row in rows[root]
        if row.kept_from is not None and row.id not in goes
    }
    if first is not None:
        goes |= {
            int(row.id) for row in rows[int(item.id)]
            if row.from_date >= first and (row.from_date, row.invoice_id) not in too
            and (row.kept_from is not None or row.follows not in (None, root))
        }
    settle_costs(db, store_id, {root}, by=by, goes=goes)
    return bills


def join_cost(db: Session, item: PriceBookItem, by: By) -> None:
    """An item that just became the carton of another, or holds another
    number of it now, costs what the singles in it do from today on,
    whatever those cost. One whose single has no cost yet brings it."""
    db.flush()
    bills = _made_one(db, item, by)
    today = cost_today(db, int(item.store_id))
    single = db.query(PriceBookItem).filter_by(id=family_root(item)).one()
    costs = int(single.cost_cents or 0)
    if not costs:
        if item.cost_cents:
            share_cost(db, item, by)
        return
    _date_it(db, single, _cost_rows(db, [single])[int(single.id)], today)
    cents, says = _followed(
        _cost_rows(db, [single])[int(single.id)], today, item, bills,
    )
    _follow(db, item, cents, says)
    set_price_and_cost(
        db, item, price_cents=int(item.price_cents or 0), cost_cents=cents,
        by=by, dated=False,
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
    "Bought", "case_now", "cost_in_force", "costs_by_day", "drop_invoice_costs",
    "family_of", "family_root", "forget_cost", "held_on", "join_cost",
    "pack_size", "part_ways", "purchases_query", "said_by", "settle_costs",
    "settle_invoice", "share_cost", "type_case",
]
