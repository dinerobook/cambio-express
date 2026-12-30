"""ACH item: money transfer pulls that need a person.

With the store's ``ach_auto_reconcile`` on: pulls whose bank amount
differs from the daily book (or several bank rows fit), pulls not seen
in the bank by a day after they were due, and reconciled pulls whose
covered days were edited since. The same rule as the ACH batches
page's Expected pulls (``ach_auto.needs_person``). Read-only.
"""
from __future__ import annotations

from api.Modules.Batches.Services import ach_auto
from api.Modules.Notifications.Services.bell.types import (
    BellContext, BellItem, BellSource,
)


def collect_ach_review(ctx: BellContext) -> list[BellItem]:
    if not ach_auto.enabled(ctx.db, ctx.store_id):
        return []
    todo = ach_auto.needs_person(ach_auto.list_pulls(ctx.db, ctx.store_id, ctx.today))
    from api.Modules.BankSync.Services import engine
    if engine.enabled(ctx.db, ctx.store_id):
        # One count (BankSync INVARIANTS "One engine"): a pull whose
        # bank row is already on the bank item is not counted twice.
        on_bank = engine.ach_rows_to_review(ctx.db, ctx.store_id)
        todo = [v for v in todo
                if ((v.company or "").lower(), v.stream, v.scheduled_on) not in on_bank]
    if not todo:
        return []
    oldest = min(v.scheduled_on for v in todo)
    return [BellItem(
        key="batches.ach_review", kind="batches.ach_review",
        urgency="overdue" if any(v.status == ach_auto.NOT_SEEN for v in todo) else "due",
        count=len(todo), day=oldest,
    )]


ACH_REVIEW = BellSource(
    kind="batches.ach_review",
    # Accepting or unmatching a pull is an edit on the batch.
    permissions=("batches.update",),
    module="module_money_services",
    collect=collect_ach_review,
)
