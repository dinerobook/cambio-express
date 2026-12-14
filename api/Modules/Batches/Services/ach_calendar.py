"""Bank days and a company's ACH calendar.

Pure date arithmetic, no database. A company's calendar
(``ACHSchedule.pull_days``) says which weekday's bank run takes each
sales weekday; a bank holiday or a weekend moves the run to the next
bank day. See api/Modules/Batches/CLAUDE.md "ACH auto-reconcile".
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

NOT_PULLED = "-"


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


@lru_cache(maxsize=64)
def bank_holidays(year: int) -> frozenset[date]:
    """The Federal Reserve's holidays for ``year``: the days no ACH
    settles. A holiday on a Sunday is kept the Monday after; one on a
    Saturday is not moved (the Fed opens the Friday before)."""
    fixed = [date(year, 1, 1), date(year, 6, 19), date(year, 7, 4),
             date(year, 11, 11), date(year, 12, 25)]
    days = {d + timedelta(days=1) if d.weekday() == 6 else d for d in fixed}
    days |= {
        _nth_weekday(year, 1, 0, 3),    # Martin Luther King Jr. Day
        _nth_weekday(year, 2, 0, 3),    # Presidents' Day
        _last_weekday(year, 5, 0),      # Memorial Day
        _nth_weekday(year, 9, 0, 1),    # Labor Day
        _nth_weekday(year, 10, 0, 2),   # Columbus Day
        _nth_weekday(year, 11, 3, 4),   # Thanksgiving
    }
    return frozenset(days)


def is_bank_day(d: date) -> bool:
    return d.weekday() < 5 and d not in bank_holidays(d.year)


def bank_day_on_or_after(d: date) -> date:
    while not is_bank_day(d):
        d += timedelta(days=1)
    return d


def next_bank_day(d: date) -> date:
    return bank_day_on_or_after(d + timedelta(days=1))


def previous_bank_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_bank_day(d):
        d -= timedelta(days=1)
    return d


def valid_pull_days(value: str) -> bool:
    """Seven characters, Monday first, each a weekday digit (0 Monday
    … 6 Sunday) or ``-``; at least one day is pulled."""
    return (
        len(value) == 7
        and all(c == NOT_PULLED or c in "0123456" for c in value)
        and any(c != NOT_PULLED for c in value)
    )


def scheduled_pull(pull_days: str, sales_day: date) -> date | None:
    """The bank run (before any holiday shift) that takes
    ``sales_day``: the next date, after the sales day, falling on the
    weekday the calendar names. None when that weekday is never
    pulled."""
    c = pull_days[sales_day.weekday()] if len(pull_days) == 7 else NOT_PULLED
    if c == NOT_PULLED:
        return None
    ahead = (int(c) - sales_day.weekday()) % 7 or 7
    return sales_day + timedelta(days=ahead)


def covered_days(pull_days: str, scheduled_on: date, starts_on: date) -> list[date]:
    """The sales days the run scheduled on ``scheduled_on`` takes,
    oldest first, never before ``starts_on``."""
    out = []
    for back in range(7, 0, -1):
        d = scheduled_on - timedelta(days=back)
        if d >= starts_on and scheduled_pull(pull_days, d) == scheduled_on:
            out.append(d)
    return out


def scheduled_pulls(
    pull_days: str, starts_on: date, lo: date, hi: date,
) -> list[date]:
    """Every scheduled run from ``lo`` to ``hi`` (inclusive) that
    takes at least one sales day on or after ``starts_on``, oldest
    first."""
    seen: set[date] = set()
    d = max(starts_on, lo - timedelta(days=7))
    while d <= hi:
        p = scheduled_pull(pull_days, d)
        if p is not None and lo <= p <= hi:
            seen.add(p)
        d += timedelta(days=1)
    return sorted(seen)


def bank_window(scheduled_on: date) -> tuple[date, date, date]:
    """``(bank_day, first, last)``: the bank day the run lands on (a
    weekend or holiday moves it to the next bank day) and the days a
    bank row may carry and still be this run: one bank day either
    side."""
    bank_day = bank_day_on_or_after(scheduled_on)
    return bank_day, previous_bank_day(bank_day), next_bank_day(bank_day)
