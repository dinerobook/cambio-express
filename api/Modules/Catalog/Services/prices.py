"""An item's price and cost over time.

Every change of either writes one ``PriceBookItemChange`` row: what
they are from then on, who changed them and where. The item page's
Price history reads them.

``PriceBookItem.price_at`` is when the price was last set. A sale the
register rang before that moment never changes the price
(``register_prices.py``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Query, Session

from api.Core.Clock import utc_now
from api.Modules.Catalog.Models import PriceBookItem, PriceBookItemChange


@dataclass(frozen=True)
class By:
    """Who changes a price, and where (``CHANGE_SOURCES``)."""

    source: str = "item"
    name: str = ""


def set_price_and_cost(
    db: Session, item: PriceBookItem, *,
    price_cents: int, cost_cents: int, by: By, at: datetime | None = None,
) -> bool:
    """Put a price and a cost on an item and note the change. Nothing
    changed = nothing noted. ``at`` = when it changed (now)."""
    new = item.id is None
    when = at or utc_now()
    price_changed = new or int(item.price_cents or 0) != price_cents
    if not price_changed and int(item.cost_cents or 0) == cost_cents:
        return False
    item.price_cents = price_cents
    item.cost_cents = cost_cents
    if price_changed:
        item.price_at = when
    if new:
        db.flush()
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


__all__ = ["By", "changes_query", "set_price_and_cost"]
