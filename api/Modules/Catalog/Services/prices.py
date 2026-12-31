"""An item's price and cost over time.

Every change of either writes one ``PriceBookItemChange`` row: what
they are from then on, who changed them and where. The item page's
Price history reads them.

``PriceBookItem.price_at`` is when the price was last set. A sale the
register rang before that moment never changes the price
(``register_prices.py``).

``PriceBookItem.price_cost_cents`` is the cost the price was last
decided at. Only a purchase invoice moves the cost without anybody
looking at the price, so ``needs_a_look`` compares the two
(``price_checks.py``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.orm import Query, Session

from api.Core.Address import timezone_for_state
from api.Core.Clock import local_day_of, utc_now
from api.Modules.Catalog.Models import (
    ItemCost, PriceBookItem, PriceBookItemChange,
)
from api.Modules.Tenancy.Models import Store

# The margin a cost may take before the price is worth a look, in points,
# for an item with no goal of its own.
MARGIN_SLIP = 1.0


@dataclass(frozen=True)
class By:
    """Who changes a price, and where (``CHANGE_SOURCES``)."""

    source: str = "item"
    name: str = ""


def margin(price_cents: int, cost_cents: int) -> float:
    """What is kept of the price, in percent."""
    return (price_cents - cost_cents) / price_cents * 100


def needs_a_look(
    price_cents: int, cost_cents: int, decided_cents: int, goal: float | None,
) -> bool:
    """The cost went up since the price was decided, and the price no
    longer does its job: it is under the cost or the goal, or (with no
    goal) the margin slipped."""
    if price_cents <= 0 or cost_cents <= decided_cents:
        return False
    if cost_cents >= price_cents:
        return True
    now = margin(price_cents, cost_cents)
    if goal:
        return now < goal
    return (
        decided_cents > 0
        and margin(price_cents, decided_cents) - now >= MARGIN_SLIP
    )


def decided_at(item: PriceBookItem, cost_cents: int) -> int:
    """The item's price was decided beside this cost. 0 = it is no good
    for it, so nobody did."""
    return 0 if needs_a_look(
        int(item.price_cents or 0), cost_cents, 0, item.margin_goal,
    ) else cost_cents


def cost_zone(db: Session, store_id: int) -> str:
    """The timezone costs are dated in, and the register's prices are
    timed in. A store that has not picked one reads its state's, or US
    Central when it has no state either, never UTC: a cost typed at 8 PM
    would begin tomorrow, and win over tomorrow's invoice."""
    zone, state = db.query(Store.timezone, Store.state).filter_by(
        id=store_id).first() or ("", "")
    return (
        str(zone or "").strip() or timezone_for_state(state)
        or "America/Chicago"
    )


def cost_today(db: Session, store_id: int) -> date:
    return local_day_of(utc_now(), cost_zone(db, store_id))


def note_cost(db: Session, item: PriceBookItem, cost_cents: int) -> None:
    """This is what the item costs from the store's today on."""
    store_id = int(item.store_id)
    db.add(ItemCost(
        store_id=store_id, item_id=int(item.id), cost_cents=cost_cents,
        from_date=cost_today(db, store_id), set_at=utc_now(),
    ))


def set_price_and_cost(
    db: Session, item: PriceBookItem, *,
    price_cents: int, cost_cents: int, by: By, at: datetime | None = None,
    looked: bool = True,
) -> bool:
    """Put a price and a cost on an item and note the change. Nothing
    changed = nothing noted. ``at`` = when it changed (now). A purchase
    invoice writes the cost's own dates itself (``item_costs.py``); a
    deleted item it brings back has no cost from now on.
    ``looked=False``: the cost came from its carton or single, nobody
    looked at this item's price."""
    new = item.id is None
    when = at or utc_now()
    price_was = int(item.price_cents or 0)
    price_changed = new or price_was != price_cents
    cost_changed = int(item.cost_cents or 0) != cost_cents
    if not price_changed and not cost_changed:
        return False
    item.price_cents = price_cents
    item.cost_cents = cost_cents
    if price_changed:
        item.price_at = when
        if (
            price_was > 0 and by.source != "register"
            and item.register_price_cents is None
        ):
            # No sale has said what the register asks: until one does,
            # it is what ours was.
            item.register_price_cents = price_was
    decided = int(item.price_cost_cents or 0)
    if (looked and by.source != "invoice") or (
        # The first cost an item ever gets.
        decided == 0 and not needs_a_look(
            price_cents, cost_cents, 0, item.margin_goal,
        )
    ):
        item.price_cost_cents = cost_cents
    if new:
        db.flush()
    if cost_changed and (by.source != "invoice" or not cost_cents):
        note_cost(db, item, cost_cents)
    db.add(PriceBookItemChange(
        store_id=item.store_id, item_id=item.id, changed_at=when,
        price_cents=price_cents, cost_cents=cost_cents,
        source=by.source, user_name=by.name[:120],
    ))
    return True


def changes_query(db: Session, store_id: int, item_id: int) -> Query:
    """An item's price history, newest first."""
    return (
        db.query(PriceBookItemChange)
          .filter_by(store_id=store_id, item_id=item_id)
          .order_by(
              PriceBookItemChange.changed_at.desc(),
              PriceBookItemChange.id.desc(),
          )
    )


__all__ = [
    "By", "changes_query", "cost_today", "cost_zone", "decided_at", "margin",
    "needs_a_look", "note_cost", "set_price_and_cost",
]
