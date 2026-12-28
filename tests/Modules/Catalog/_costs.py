"""Test helper: what an item cost on a day, asked the way Transactions
asks it (``item_costs.costs_by_day`` / ``held_on``)."""
from datetime import date

from tests._app import db


def cost_on(store_id: int, item_id: int, day: date) -> int:
    """In cents. Before its first cost it is the first; none = 0."""
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.item_costs import costs_by_day, held_on
    costs = costs_by_day(db.session, store_id)
    held = (
        db.session.query(costs.c.cost_cents)
          .select_from(PriceBookItem)
          .outerjoin(costs, held_on(costs, PriceBookItem.id, day))
          .filter(PriceBookItem.id == item_id)
          .one()      # two costs of one day would count its sales twice
    )
    return int(held.cost_cents or 0)
