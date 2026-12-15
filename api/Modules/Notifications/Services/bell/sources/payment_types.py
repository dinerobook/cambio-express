"""Payment types item: the register took money under a payment number
the store has not said anything about.

The owner (2026-12-15): "har store ka MOP alag hota, map karna parega;
jo missing hoga woh apne ko bata de k bhai yeh set karo". Passport's day
close names a way of paying by a number only, and the number is each
store's own setup, so there is no starting guess: a number the
register used (a non-zero amount) in the last 30 store days that the
store has not placed on the Chart of accounts page counts. One item for
all such numbers; it goes the moment each number is placed.
"""
from __future__ import annotations

from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)


def collect_unplaced(ctx: BellContext) -> list[BellItem]:
    # The one copy of the rule (StoreBook ``payment_types``); the
    # Payment types tab lists the same numbers as "Not placed".
    from api.Modules.StoreBook.Services.payment_types import unplaced_summary

    count, oldest = unplaced_summary(ctx.db, ctx.store_id, ctx.today)
    if not count:
        return []
    return [BellItem(
        key="payment_types.unplaced", kind="payment_types.unplaced",
        urgency="overdue", count=count, day=oldest,
    )]


UNPLACED = BellSource(
    kind="payment_types.unplaced",
    # Fixing it is saving the Chart of accounts page's Payment types tab.
    permissions=("chart_of_accounts.update",),
    module="module_day_close",
    # Only where the Daily book takes the register's day close: nothing
    # else reads the numbers.
    feature="register_day_book",
    collect=collect_unplaced,
)
