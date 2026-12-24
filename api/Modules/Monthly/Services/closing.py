"""Closing a month — Monthly INVARIANTS "Closing a month".

Owner, 2026-12-23: a month that tallies is locked, and only an Admin
reopens it. Closing keeps the P&L as it stands: every page, report and
export reads the kept figures (`summarize_monthly`), whatever is typed,
tagged or booked under the month later. Nothing else is locked: the
daily book and the bank go on working, and what a later change would
have done to the P&L is said (`changes`), so somebody can reopen it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Core.Money import to_cents, to_dollars
from api.Modules.Monthly.Models import MonthClose, MonthlyFinancial
from api.Modules.Monthly.Services.custom_categories import CustomLine
from api.Modules.Monthly.Services.daily_feed import month_bounds
from api.Modules.Monthly.Services.profit_split import Share, owners
from api.Modules.Monthly.Services.monthly import (
    BELOW_NET_FIELDS, EXPENSE_FIELDS, INCOME_FIELDS, MonthlySummary, add_up,
)

LINES: tuple[str, ...] = (
    *INCOME_FIELDS, *EXPENSE_FIELDS, *BELOW_NET_FIELDS, "cash_carry_forward",
)


class CannotClose(ValueError):
    """Why the month stays open; ``code`` for the page."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Change:
    """A line that would read differently if the month were open."""
    line: str
    # The category's name; "" for a built-in line, which has a label.
    name: str
    was_cents: int
    now_cents: int
    # What it would do to the money left in the business.
    effect_cents: int


def find_close(db: Session, store_id: int, year: int, month: int) -> MonthClose | None:
    return (
        db.query(MonthClose)
        .filter_by(store_id=store_id, year=year, month=month)
        .first()
    )


def can_close(year: int, month: int, today: date) -> bool:
    """The month is over, and it is not older than the first tally."""
    from api.Modules.Monthly.Services.tally import FIRST_MONTH

    return (year, month) >= FIRST_MONTH and today > month_bounds(year, month)[1]


def close_month(
    db: Session, store_id: int, year: int, month: int, *,
    user_id: int, today: date, without_tally: bool = False,
) -> MonthClose:
    """Keep the month's figures. It must tally to the cent; a month
    that cannot be tallied at all (no bank feed, nobody counted) closes
    only when the person says so (``without_tally``). The caller
    commits."""
    from api.Modules.Monthly.Services.monthly import live_summary
    from api.Modules.Monthly.Services.tally import tally_month

    if find_close(db, store_id, year, month) is not None:
        raise CannotClose("already_closed", "This month is already closed.")
    if not can_close(year, month, today):
        raise CannotClose("not_yet", "This month can't be closed yet.")
    summary = live_summary(db, store_id, year, month)
    if summary is None:
        raise CannotClose("empty", "There is nothing in this month to close.")
    tally = tally_month(db, store_id, year, month, today=today)
    if tally.tallies is False:
        raise CannotClose(
            "does_not_tally", "This month does not tally yet. Open the Tally tab to see why.",
        )
    if tally.tallies is None and not without_tally:
        raise CannotClose("no_tally", "This month can't be tallied.")
    row = MonthClose(
        store_id=store_id, year=year, month=month, figures={
            **_figures(summary), "owners": [[o.name, o.share_bp] for o in owners(db, store_id)],
        },
        tallied=bool(tally.tallies), closed_by=user_id,
    )
    db.add(row)
    db.flush()
    return row


def _figures(s: MonthlySummary) -> dict[str, Any]:
    return {
        "lines": {f: c for f in LINES if (c := to_cents(s.value(f)))},
        "custom": [
            {
                "id": c.id, "slug": c.slug, "name": c.name, "section": c.section,
                "parent": c.parent, "parent_name": c.parent_name,
                "cents": to_cents(c.amount),
            }
            for c in s.custom
        ],
    }


def as_closed(close: MonthClose, live: MonthlySummary | None) -> MonthlySummary:
    """The month with the figures it was closed with. Where a line
    comes from still reads live."""
    kept: dict[str, Any] = close.figures  # type: ignore[assignment]
    s = live or MonthlySummary(
        row=MonthlyFinancial(
            store_id=close.store_id, year=close.year, month=close.month,
        ),
        total_income=0.0, total_expenses=0.0, saved=False,
    )
    there = {c.slug: c for c in s.custom}
    s.frozen = {k: to_dollars(v) for k, v in kept["lines"].items()}
    s.custom = [
        CustomLine(
            id=c["id"], slug=c["slug"], name=c["name"], section=c["section"],
            amount=to_dollars(c["cents"]), parent=c["parent"],
            parent_name=c["parent_name"],
            auto=there[c["slug"]].auto if c["slug"] in there else None,
            own=c["slug"] in there and there[c["slug"]].own,
        )
        for c in kept["custom"]
    ]
    return add_up(s)


def owners_of(db: Session, store_id: int, close: MonthClose | None) -> list[Share]:
    """Who shares the month's profit: a closed month keeps the shares
    it was closed with."""
    if close is None:
        return owners(db, store_id)
    kept: dict[str, Any] = close.figures  # type: ignore[assignment]
    return [Share(name, bp) for name, bp in kept["owners"]]


def changes(close: MonthClose, live: MonthlySummary | None) -> list[Change]:
    """What moved under the month since it was closed, line by line."""
    kept: dict[str, Any] = close.figures  # type: ignore[assignment]
    out: list[Change] = []

    def add(line: str, name: str, was: int, now: int, sign: int) -> None:
        if was != now:
            out.append(Change(line, name, was, now, sign * (now - was)))

    for f in LINES:
        sign = 1 if f in INCOME_FIELDS else 0 if f == "cash_carry_forward" else -1
        add(f, "", int(kept["lines"].get(f, 0)),
            to_cents(live.value(f)) if live is not None else 0, sign)
    was = {c["slug"]: c for c in kept["custom"]}
    now = {c.slug: c for c in (live.custom if live is not None else [])}
    for slug in [*was, *(k for k in now if k not in was)]:
        old, new = was.get(slug), now.get(slug)
        section = old["section"] if old else new.section if new else ""
        add(slug, old["name"] if old else new.name if new else "",
            int(old["cents"]) if old else 0, to_cents(new.amount) if new else 0,
            1 if section == "income" else -1)
    return out


__all__ = [
    "CannotClose", "Change", "as_closed", "can_close", "changes",
    "close_month", "find_close", "owners_of",
]
