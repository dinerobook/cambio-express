"""The money transfers of the last 30 days, for the Dashboard's
Transfers and By company cards."""
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session


def transfer_days(db: Session, store_id: int, today: date) -> list[dict[str, Any]]:
    """What was sent each day with each company, the last 30 days,
    oldest first. A day or a company with nothing has no row.

    Cancelled and rejected transfers are left out through the shared
    ``EXCLUDED_TRANSFER_STATUSES``: money that never moved is no volume.
    So is a payout, which is cash out."""
    from api.Modules.Transfers.Models import EXCLUDED_TRANSFER_STATUSES, Transfer

    rows = (
        db.query(
            Transfer.send_date, Transfer.company,
            func.count(Transfer.id),
            # send_amount is a DollarView property, not a column.
            func.coalesce(func.sum(Transfer.send_amount_cents), 0),
        )
        .filter(
            Transfer.store_id == store_id,
            Transfer.send_date >= today - timedelta(days=29),
            Transfer.send_date <= today,
            Transfer.status.notin_(EXCLUDED_TRANSFER_STATUSES),
            Transfer.is_send,
        )
        .group_by(Transfer.send_date, Transfer.company)
        .order_by(Transfer.send_date, Transfer.company)
        .all()
    )
    return [
        {
            "date": day.isoformat(), "company": company or "",
            "count": int(count), "total": int(cents) / 100.0,
        }
        for day, company, count, cents in rows
    ]


def rollup(days: list[dict[str, Any]], today: date) -> dict[str, float]:
    """The same money over 1, 7, 15 and 30 days."""
    def since(back: int) -> float:
        first = (today - timedelta(days=back)).isoformat()
        return round(sum(d["total"] for d in days if d["date"] >= first), 2)

    return {"today": since(0), "d7": since(6), "d15": since(14), "d30": since(29)}
