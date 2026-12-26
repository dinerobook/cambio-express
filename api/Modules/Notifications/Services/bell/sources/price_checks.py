"""Price book item: a purchase invoice raised what items cost, and
their price is worth a look (the Price book's "Prices to check" tab).

The rule lives once in ``Catalog/Services/price_checks.py``. The item
goes when each price was changed or kept.
"""
from __future__ import annotations

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)


def collect_costs_up(ctx: BellContext) -> list[BellItem]:
    from api.Modules.Catalog.Services.price_checks import count_costs_up

    count = count_costs_up(ctx.db, ctx.store_id)
    if not count:
        return []
    return [BellItem(
        key="price_book.cost_up", kind="price_book.cost_up",
        urgency="due", count=count,
    )]


COST_UP = BellSource(
    kind="price_book.cost_up",
    permissions=("catalog.update",),
    module="module_price_book",
    collect=collect_costs_up,
)
