"""Purchases item: vendor invoices to verify, for the first time or again.

They count in the Retail P&L once a person compared them with the paper;
what is new on them goes in the stock then. The item goes with the last
one.
"""
from __future__ import annotations

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)


def collect_to_verify(ctx: BellContext) -> list[BellItem]:
    from api.Modules.Catalog.Services.invoices import count_to_verify

    count = count_to_verify(ctx.db, ctx.store_id)
    if not count:
        return []
    return [BellItem(
        key="purchases.to_verify", kind="purchases.to_verify",
        urgency="due", count=count,
    )]


TO_VERIFY = BellSource(
    kind="purchases.to_verify",
    # Opening an invoice is Edit, verifying it a box of its own.
    permissions=("purchases.update", "purchases_verify.update"),
    module="module_price_book",
    collect=collect_to_verify,
)
