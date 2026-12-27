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
  singles it holds.
* Parted again (``part_ways``) each goes by its own lines from then on,
  and what it cost until then stays (``ItemCost.kept``): an invoice of
  the other one goes on saying it, one of its own until that is
  corrected or taken back.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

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


def _worked_out(row: ItemCost) -> bool:
    """What the invoices say, as against typed by hand or kept."""
    return row.invoice_id is not None and not row.kept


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


@dataclass(frozen=True)
class _Bill:
    """An invoice that says what a family cost."""

    invoice: PurchaseInvoice
    lines: list[PurchaseInvoiceLine]
    bought: Bought

    @property
    def counted_at(self) -> datetime:
        """When it was verified for the first time."""
        return self.invoice.first_verified_at or datetime.combine(
            self.invoice.invoice_date, time(),
        )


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
    """As their goods came, oldest first: on its own date, or on the day
    it was verified for one dated ahead. (the day, the day it was first
    verified, the invoice)"""
    return sorted((
        (min(bill.invoice.invoice_date, day), day, bill)
        for bill in bills for day in (local_day_of(bill.counted_at, zone),)
    ), key=lambda row: row[0])                  # of one day: as they came


def _begins(
    bills: list[_Bill], zone: str, kept: Iterable[tuple[date, int]] = (),
) -> list[_Begins]:
    """The days on which these invoices' costs begin: each on its own
    date (one dated ahead: when it was verified), and once more on the
    day it was verified unless a newer one had begun by then. The newest
    is the one whose cost began last. ``kept``: the day and the invoice of
    those they shared once. The same whenever it is asked: nothing here
    looks at today."""
    days_of = _in_order(bills, zone)
    first = [row[0] for row in days_of]
    out: list[_Begins] = []
    # Of two that begin on one day the newer one wins, whichever was
    # verified first: the older one steps behind it, so a cost typed since
    # the newer one still wins over both.
    set_at: dict[date, datetime] = {}
    for i, (began, counted, bill) in reversed(list(enumerate(days_of))):
        days = [began]
        newer = [*first[i + 1:], *(
            day for day, other in kept if (day, other) > (began, int(bill.invoice.id))
        )]
        if counted > began and all(day > counted for day in newer):
            days.append(counted)
        for day in days:
            at = bill.counted_at
            if day in set_at:
                at = min(at, set_at[day] - timedelta(microseconds=1))
            set_at[day] = at
            out.append((day, at, bill))
    return out


def _goes_on(
    rows: Iterable[ItemCost], bills: list[_Bill], zone: str,
) -> list[_Begins]:
    """Somebody took a typed cost away (the box emptied, or a deleted
    item added again without one). No cost typed is no cost of 0: from
    there on the item costs what the newest invoice of a day until then
    says, one verified later too: its cost is the item's from its date."""
    out: list[_Begins] = []
    for row in rows:
        if row.invoice_id is None and not row.cost_cents:
            by_then = [
                bill for began, _, bill in _in_order(bills, zone)
                if began <= row.from_date
            ]
            if by_then:
                out.append((
                    row.from_date, row.set_at + timedelta(microseconds=1), by_then[-1],
                ))
    return out


def _place(row: ItemCost) -> tuple[date, datetime, int]:
    return (row.from_date, row.set_at, int(row.id or 0))


def _in_force(rows: list[ItemCost], today: date) -> ItemCost | None:
    return max((r for r in rows if r.from_date <= today), key=_place, default=None)


def _undecide(
    item: PriceBookItem, gone: list[ItemCost], rows: list[ItemCost],
) -> None:
    """The price was decided at a cost no invoice says any more (it was
    typed wrong, or the invoice was deleted): it counts as decided at
    the cost before that one. None before, or one the price is no good
    for either = never decided."""
    decided = int(item.price_cost_cents or 0)
    if decided == 0 or decided in {int(row.cost_cents) for row in rows}:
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
    db: Session, store_id: int, families: set[int], *, by_name: str = "",
    bill_id: int | None = None, without: int | None = None,
    today_stays: bool = False,
) -> list[int]:
    """Work out what these families cost, and since when, from all their
    invoices and what was typed by hand. ``bill_id``: the invoice whose
    lines changed or that is verified; ``without``: the one being deleted.
    ``today_stays``: no invoice changed, so what they cost today does not
    either. Which items cost something else now."""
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
    anew = bill_id if without is None else without
    for root, items in members.items():
        own = {int(bill.invoice.id) for bill in bills.get(root, [])}
        shared: dict[int, date] = {}
        for row in (row for item in items for row in of_item[int(item.id)]):
            if row.kept and row.invoice_id is not None and row.invoice_id not in own:
                bill = int(row.invoice_id)
                shared[bill] = min(row.from_date, shared.get(bill, row.from_date))
        shared.pop(anew or 0, None)
        begins = _begins(
            bills.get(root, []), zone, [(day, bill) for bill, day in shared.items()],
        )
        for item in items:
            rows = of_item[int(item.id)]
            gone = [
                row for row in rows
                if row.kept and row.invoice_id is not None and row.invoice_id == anew
            ]
            have = [row for row in rows if _worked_out(row)]
            want = {
                (day, at, int(bill.invoice.id), bill.bought.cost_of(pack_size(item)))
                for day, at, bill in (*begins, *_goes_on(rows, bills.get(root, []), zone))
            }
            same = [row for row in have if (
                row.from_date, row.set_at, int(row.invoice_id), int(row.cost_cents),
            ) in want]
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
                (pair for pair in places.get(item_id, []) if pair[1][0] <= today),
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
                    rows,
                )
                if set_price_and_cost(
                    db, item, price_cents=int(item.price_cents or 0),
                    cost_cents=int(now.cost_cents) if now is not None else 0,
                    by=By("invoice", by_name),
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


def shared_on(db: Session, invoice_id: int, families: set[int]) -> set[int]:
    """Where a line of one of these families changed on an invoice: every
    family that once shared one cost on it with them, and keeps it."""
    kept = {
        family_root(item) for item in db.query(PriceBookItem)
        .join(ItemCost, ItemCost.item_id == PriceBookItem.id)
        .filter(ItemCost.invoice_id == invoice_id, ItemCost.kept.is_(True))
    }
    return kept if families & kept else set()


def drop_invoice_costs(
    db: Session, invoice: PurchaseInvoice, by_name: str = "",
) -> None:
    """A deleted invoice's costs go; each item costs what it would
    without it."""
    store_id, bill = int(invoice.store_id), int(invoice.id)
    settle_costs(
        db, store_id, set(lines_by_family(invoice)), by_name=by_name,
        without=bill,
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


def _keep_costs(
    db: Session, items: list[PriceBookItem],
    was: dict[int, list[tuple[tuple[date, datetime, int], int, int | None]]],
) -> None:
    """What these cost until now, today included, is what it ``was``."""
    if not items:
        return
    store_id = int(items[0].store_id)
    today = cost_today(db, store_id)
    for item in items:
        item_id = int(item.id)
        rows = _cost_rows(db, [item])[item_id]
        for day in sorted({place[0] for place, _, _ in was[item_id]} | {
            row.from_date for row in rows
        }):
            before = max((one for one in was[item_id] if one[0][0] <= day), default=None)
            now = _in_force(rows, day)
            if (
                day > today or before is None or not before[1]
                or (now is not None and int(now.cost_cents) == before[1])
            ):
                continue
            (_, set_at, _), cents, invoice_id = before
            if now is not None and now.from_date == day:
                set_at = max(set_at, now.set_at + timedelta(microseconds=1))
            row = ItemCost(
                store_id=store_id, item_id=item_id, from_date=day, set_at=set_at,
                cost_cents=cents, invoice_id=invoice_id, kept=invoice_id is not None,
            )
            db.add(row)
            db.flush()
            rows.append(row)
        # One saved without its first dated cost has the one it has.
        now, costs = _in_force(rows, today), int(item.cost_cents or 0)
        if costs > 0 and (now is None or int(now.cost_cents) != costs):
            note_cost(db, item, costs)


def part_ways(db: Session, items: list[PriceBookItem]) -> None:
    """Items that shared one cost and no longer do: from here on each
    goes by its own lines, and what it cost until now stays. Where an
    invoice the item is not on itself said so, for good: that invoice
    corrected later is the other one's."""
    db.flush()
    if not items:
        return
    roots = {family_root(item) for item in items}
    root = func.coalesce(PriceBookItem.pack_of_item_id, PriceBookItem.id)
    on = {
        (int(family), int(invoice_id)) for family, invoice_id in
        db.query(root, PurchaseInvoiceLine.invoice_id)
          .select_from(PurchaseInvoiceLine)
          .join(PriceBookItem, PriceBookItem.id == PurchaseInvoiceLine.item_id)
          .filter(
              PriceBookItem.store_id == items[0].store_id, root.in_(roots),
          )
          .distinct()
    }
    family = {int(item.id): family_root(item) for item in items}
    was = {}
    for item_id, rows in _cost_rows(db, items).items():
        was[item_id] = [
            (_place(row), int(row.cost_cents), row.invoice_id) for row in rows
        ]
        for row in rows:
            if _worked_out(row) and (
                family[item_id], int(row.invoice_id)
            ) not in on:
                row.kept = True
    db.flush()
    # One that joined another single follows that one (``join_cost``).
    store_id = int(items[0].store_id)
    apart = {
        root for root, members in _families(db, store_id, roots).items()
        if all(int(member.id) in family for member in members)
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
    """What was typed on a carton or on its single, on the others too
    (``but`` these)."""
    cents = int(item.cost_cents or 0)
    db.flush()
    holds = pack_size(item)
    for other in family_of(db, item):
        if other.id != item.id and int(other.id) not in but:
            set_price_and_cost(
                db, other, price_cents=int(other.price_cents or 0),
                cost_cents=int(cents * pack_size(other) / holds + 0.5),
                by=by, looked=False,
            )
    db.flush()


def forget_cost(db: Session, item: PriceBookItem) -> None:
    """A deleted item that is brought back with no cost: what was typed
    before is no cost of it from today on (``_goes_on``)."""
    was = cost_in_force(db, int(item.id), cost_today(db, int(item.store_id)))
    if was is not None and was.cost_cents:
        note_cost(db, item, 0)
        db.flush()


def join_cost(db: Session, item: PriceBookItem, by: By) -> None:
    """An item that just became the carton of another, or holds another
    number of it now. That says what it always was: where an invoice says
    what they cost, both follow it, from its date. Else the carton costs
    what the singles in it do; one whose single has no cost yet brings
    it."""
    db.flush()
    root, store_id = family_root(item), int(item.store_id)
    # What it kept from another single is nothing to this one, and what
    # an invoice of theirs says is worked out again for both.
    theirs = [int(bill.invoice.id) for bill in _bills(
        db, store_id, {root}, None,
    ).get(root, [])]
    for row in db.query(ItemCost).filter(
        ItemCost.kept.is_(True),
        ItemCost.item_id.in_([int(one.id) for one in family_of(db, item)]),
        or_(ItemCost.item_id == item.id, ItemCost.invoice_id.in_(theirs)),
    ):
        db.delete(row)
    settle_costs(db, store_id, {root}, by_name=by.name)
    today = cost_today(db, store_id)
    now = [cost_in_force(db, one, today) for one in (root, int(item.id))]
    if all(row is not None and _worked_out(row) for row in now):
        return
    single = db.get(PriceBookItem, root)
    cents = int(single.cost_cents or 0) if single is not None else 0
    if cents <= 0:
        if item.cost_cents:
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
    "Bought", "case_now", "cost_in_force", "costs_by_day", "drop_invoice_costs",
    "family_of", "family_root", "forget_cost", "held_on", "join_cost",
    "lines_by_family", "pack_size", "part_ways", "purchases_query",
    "settle_costs", "share_cost", "shared_on", "type_case",
]
