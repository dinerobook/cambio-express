"""Prices to check: what a person should look at, never changed by itself.

Two lists:

* **The cost went up** (``costs_up``). A purchase invoice raised what an
  item costs, and its price no longer reaches the goal, or its margin
  slipped (``prices.needs_a_look``). The person takes a new price or
  keeps the one there; either way the price is decided at today's cost
  and the row goes. The items of a price group are one row: they share
  the price.
* **The register asks another price** (``at_the_register``). A price was
  changed here and the register still sells at its own. It goes by
  itself with the first sale at the new price.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from api.Modules.Catalog.Models import PriceBookItem, PriceBookItemChange
from api.Modules.Catalog.Services.prices import By, needs_a_look, set_price_and_cost


@dataclass(frozen=True)
class CostUp:
    # The item whose price does worst; it speaks for its price group.
    item: PriceBookItem
    # How many items take the price.
    items: int
    # What it cost before, a cost it really had. 0 = it had none.
    cost_was: int


def _checked(db: Session, store_id: int) -> list[PriceBookItem]:
    return (
        db.query(PriceBookItem)
          .options(selectinload(PriceBookItem.price_group))
          .filter(
              PriceBookItem.store_id == store_id,
              PriceBookItem.is_active.is_(True),
              PriceBookItem.price_required.is_(False),
              PriceBookItem.price_cents > 0,
              PriceBookItem.cost_cents > PriceBookItem.price_cost_cents,
          )
          .order_by(PriceBookItem.name, PriceBookItem.id)
          .all()
    )


def look_at(item: PriceBookItem) -> bool:
    return not item.price_required and needs_a_look(
        int(item.price_cents or 0), int(item.cost_cents or 0),
        int(item.price_cost_cents or 0), item.margin_goal,
    )


def _group(db: Session, item: PriceBookItem) -> list[PriceBookItem]:
    """The items whose price is this one's."""
    if item.price_group_id is None:
        return [item]
    return (
        db.query(PriceBookItem)
          .filter_by(
              store_id=item.store_id, price_group_id=item.price_group_id,
              is_active=True,
          )
          .all()
    )


def cost_before(db: Session, items: list[PriceBookItem]) -> dict[int, int]:
    """What each cost when its price was decided, or, where the price
    moved since, the last other cost in its history that was lower."""
    past: dict[int, list[int]] = {int(item.id): [] for item in items}
    for item_id, cost in (
        db.query(PriceBookItemChange.item_id, PriceBookItemChange.cost_cents)
          .filter(PriceBookItemChange.item_id.in_(past))
          .order_by(PriceBookItemChange.changed_at, PriceBookItemChange.id)
    ):
        past[int(item_id)].append(int(cost))
    out: dict[int, int] = {}
    for item in items:
        costs, decided = past[int(item.id)], int(item.price_cost_cents or 0)
        lower = [c for c in costs if c < int(item.cost_cents or 0)]
        out[int(item.id)] = (
            decided if not decided or decided in costs or not lower else lower[-1]
        )
    return out


def costs_up(db: Session, store_id: int) -> list[CostUp]:
    alone: list[PriceBookItem] = []
    of_group: dict[int, PriceBookItem] = {}
    for item in _checked(db, store_id):
        if not look_at(item):
            continue
        if item.price_group_id is None:
            alone.append(item)
            continue
        worst = of_group.get(int(item.price_group_id))
        if worst is None or int(item.cost_cents) > int(worst.cost_cents):
            of_group[int(item.price_group_id)] = item
    was = cost_before(db, [*alone, *of_group.values()])
    out = [CostUp(item, 1, was[int(item.id)]) for item in alone]
    out += [
        CostUp(item, len(_group(db, item)), was[int(item.id)])
        for item in of_group.values()
    ]
    return sorted(out, key=lambda row: (str(row.item.name).lower(), row.item.id))


def count_costs_up(db: Session, store_id: int) -> int:
    """How many rows the list has: a price group is one."""
    singles, groups = 0, set()
    for item in _checked(db, store_id):
        if not look_at(item):
            continue
        if item.price_group_id is None:
            singles += 1
        else:
            groups.add(int(item.price_group_id))
    return singles + len(groups)


def asks_another(item: PriceBookItem) -> bool:
    """The register has sold it, last at another price."""
    return (
        not item.price_required and item.register_price_at is not None
        and item.register_price_cents != item.price_cents
    )


def at_the_register(
    db: Session, store_id: int,
) -> list[tuple[PriceBookItem, int]]:
    """Items the register sells at another price, each with how many
    items share its price here."""
    rows = (
        db.query(PriceBookItem)
          .filter(
              PriceBookItem.store_id == store_id,
              PriceBookItem.is_active.is_(True),
              PriceBookItem.price_required.is_(False),
              PriceBookItem.register_price_at.isnot(None),
              PriceBookItem.register_price_cents != PriceBookItem.price_cents,
          )
          .order_by(PriceBookItem.name, PriceBookItem.id)
          .all()
    )
    groups = {row.price_group_id for row in rows} - {None}
    sizes: dict[int, int] = {
        int(group): int(size) for group, size in
        db.query(PriceBookItem.price_group_id, func.count(PriceBookItem.id))
          .filter(
              PriceBookItem.store_id == store_id,
              PriceBookItem.is_active.is_(True),
              PriceBookItem.price_group_id.in_(groups),
          )
          .group_by(PriceBookItem.price_group_id)
    } if groups else {}
    return [(row, sizes.get(row.price_group_id, 1)) for row in rows]


def decide_price(
    db: Session, item: PriceBookItem, price_cents: int | None, by: By,
    said: dict[int, int] | None = None,
) -> list[int]:
    """A new price for the item and its price group, or (None) the one
    it has. The items whose price changed.

    ``said``: it was typed on an invoice, beside what the invoice says
    these items cost, and not beside the cost of any other item of the
    group. Who looks at the list sees the highest cost of them all.

    One nobody saw that waited for a look goes on waiting, until the
    price makes as much of it again as when it was decided."""
    changed: list[int] = []
    price = int(item.price_cents) if price_cents is None else price_cents
    for one in _group(db, item):
        was, cost = int(one.price_cents or 0), int(one.cost_cents or 0)
        beside = int(one.price_cost_cents or 0) if look_at(one) else 0
        if price_cents is not None and set_price_and_cost(
            db, one, price_cents=price, cost_cents=cost, by=by,
        ):
            changed.append(int(one.id))
        if said is None:
            one.price_cost_cents = cost
        elif one.id in said:
            # An older paper, typed late, says less than it costs today.
            one.price_cost_cents = min(cost, said[int(one.id)])
        elif beside:
            # What it may cost at this price for the margin it had. (So it
            # follows the price: ``cost_before`` says what it did cost.)
            one.price_cost_cents = min(cost, int(beside * price / was + 0.5))
        elif price < was or not was:
            # Nobody saw its cost: at a loss, or under its goal, it asks.
            asks = needs_a_look(price, cost, 0, one.margin_goal)
            one.price_cost_cents = 0 if asks else cost
    db.flush()
    return changed


__all__ = [
    "CostUp", "asks_another", "at_the_register", "costs_up", "count_costs_up",
    "decide_price", "look_at",
]
