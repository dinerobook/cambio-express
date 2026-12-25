"""RetailPL — each day's sales on the Daily book.

The same lines the statement counts as store and fuel sales, a day at a
time, so the Dashboard and the P&L never show two different figures for
one day. What a person changed on the statement is a month's figure and
is not in here.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.book import _entries, _held_by_day, commission_plan


def book_sales_by_day(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """Day → its store and fuel sales in cents, for the days that have
    any on the Daily book, typed or from the register."""
    entries = _entries(db, store_id, start, end)
    if not entries:
        return {}
    from api.Modules.StoreBook.Services.formulas import (
        build_chart, store_accounts,
    )
    chart = build_chart(store_accounts(db, store_id), strict=False)
    plan, _sold, _own = commission_plan(db, store_id, chart)
    signs = {
        key: sign for key, (group, sign) in plan.counted.items()
        if group == "sales" and key not in plan.commission
    }
    out: dict[date, int] = {}
    for entry, _worked, held in _held_by_day(db, store_id, chart, entries):
        if any(held[key] for key in signs):
            out[entry.entry_date] = sum(
                held[key] * sign for key, sign in signs.items()
            )
    return out


__all__ = ["book_sales_by_day"]
