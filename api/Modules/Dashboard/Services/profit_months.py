"""The finished months beside this month's profit on its Dashboard card."""
from calendar import monthrange
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

MONTHS = 5


def _net(db: Session, store_id: int, statement: str, first: date) -> float | None:
    """The month's net as that P&L's own page says it; None when nothing
    was entered for it."""
    if statement == "retail":
        from api.Modules.RetailPL.Services import retail_pl
        pl = retail_pl(db, store_id, first, first.replace(
            day=monthrange(first.year, first.month)[1],
        ))
        if not (pl.days_in_book or pl.gross_profit_cents or pl.expenses_cents):
            return None
        return pl.net_profit_cents / 100.0
    from api.Modules.Monthly.Services import summarize_monthly
    summary = summarize_monthly(db, store_id, first.year, first.month)
    return None if summary is None else float(summary.net_profit)


def profit_months(
    db: Session, store_id: int, statement: str, today: date,
) -> list[dict[str, Any]]:
    """The last finished months, oldest first."""
    first, out = today.replace(day=1), []
    for _ in range(MONTHS):
        first = (first - timedelta(days=1)).replace(day=1)
        out.append({
            "year": first.year, "month": first.month,
            "net_profit": _net(db, store_id, statement, first),
        })
    return out[::-1]
