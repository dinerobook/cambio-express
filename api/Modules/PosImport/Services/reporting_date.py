"""One date for a register day (owner, 2026-12-16: "ek din ki ek date").

The books show a register day on its majority date: the calendar day
that holds most of the period between the day close's begin and end
(``book_date_for``). The Daily book and the Fuel book read the day
close reports by that date already. Every transaction of the same
period takes the same date, its **reporting date**, so the Dashboard
cards and Store reports → Item movement show the period on the day the
Daily book does. Retail → Transactions lists each one under its own date
and time instead (``transactions.own_time``, owner 2026-12-28).

Passport's ``BusinessDate`` (the day the register day began) stays on
every transaction as the link to its booking; it is never the date a
page files the transaction under.

Which period an event belongs to comes from the day close reports
(FGM / ISM / MCM / MSM / TLM ``MovementHeader``, business-day reports
only) — never from the PJR ``JournalHeader`` (owner, 2026-11-18). An
event of BusinessDate D:

1. D has one closed period → that period's date.
2. D has several (a skipped close: two periods under one BusinessDate)
   → the period whose begin..end holds the event's time, else the
   nearest one.
3. D has none yet (the day is still open, or the store sends no day
   close reports) → a provisional date: begin = the previous period's
   end, length = the previous period's length; with no previous
   period, the span from D's first to its last event; with no times
   at all, D itself. The booking is redone when D's report arrives.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from sqlalchemy.orm import Session

from api.Modules.PosImport.Models import (
    PosFuelGradeMovement,
    PosItemSalesMovement,
    PosMerchandiseCodeMovement,
    PosMiscSummaryMovement,
    PosTaxLevelMovement,
    book_date_for,
)
from api.Modules.PosImport.Services.movement_ingest import is_day_report

# Passport writes an open period's end in this year.
_OPEN_END_YEAR = 2100
# How far either side of the booked days to look for periods: a
# provisional date needs the previous period, and a long period can
# begin days before its majority date.
_PERIOD_LOOKBACK_DAYS = 7

_REPORT_MODELS: tuple[Any, ...] = (
    PosMiscSummaryMovement,
    PosMerchandiseCodeMovement,
    PosTaxLevelMovement,
    PosFuelGradeMovement,
    PosItemSalesMovement,
)


@dataclass(frozen=True)
class Period:
    """One closed register day, as its day close report states it."""

    business_date: date
    begin: datetime
    end: datetime
    book_date: date

    def holds(self, at: datetime) -> bool:
        return self.begin <= at <= self.end

    def distance(self, at: datetime) -> timedelta:
        if at < self.begin:
            return self.begin - at
        if at > self.end:
            return at - self.end
        return timedelta(0)


def majority_date(
    business_date: date, begin: datetime, end: datetime,
) -> date:
    """``book_date_for`` on two timestamps: the date holding most of
    begin..end (50/50 goes to the later day), else ``business_date``."""
    return book_date_for(
        business_date, begin.date(), begin.time(), end.date(), end.time(),
    )


def load_periods(
    db: Session, store_id: int, first: date, last: date,
) -> list[Period]:
    """Every closed business-day period whose BusinessDate falls in
    ``first - lookback .. last``, oldest first. A store may send only
    some report families, so all five are read and their headers
    merged (each family repeats the same header on every row)."""
    start = first - timedelta(days=_PERIOD_LOOKBACK_DAYS)
    seen: dict[tuple[date, datetime, datetime], Period] = {}
    for model in _REPORT_MODELS:
        rows = (
            db.query(
                model.business_date, model.begin_date, model.begin_time,
                model.end_date, model.end_time,
            )
            .filter(
                model.store_id == store_id,
                is_day_report(model),
                model.business_date >= start,
                model.business_date <= last,
                model.end_date.isnot(None),
                model.end_time.isnot(None),
            )
            .distinct()
            .all()
        )
        for bd, b_date, b_time, e_date, e_time in rows:
            if e_date.year >= _OPEN_END_YEAR:
                continue
            begin = datetime.combine(b_date, b_time)
            end = datetime.combine(e_date, e_time)
            if end <= begin:
                continue
            key = (bd, begin, end)
            if key not in seen:
                seen[key] = Period(
                    business_date=bd, begin=begin, end=end,
                    book_date=majority_date(bd, begin, end),
                )
    return sorted(seen.values(), key=lambda p: (p.begin, p.end))


def _previous_period(periods: list[Period], day: date) -> Period | None:
    earlier = [p for p in periods if p.business_date < day]
    return earlier[-1] if earlier else None


def provisional_date(
    day: date, periods: list[Period], times: Iterable[datetime],
) -> date:
    """The date an open (or report-less) BusinessDate ``day`` is
    expected to get: rule 3 of the module docstring."""
    prev = _previous_period(periods, day)
    if prev is not None:
        length = prev.end - prev.begin
        guess = majority_date(day, prev.end, prev.end + length)
    else:
        stamps = sorted(times)
        if stamps and stamps[0] == stamps[-1]:
            # One moment (a single sale, or the live preview): its date.
            guess = stamps[0].date()
        elif stamps:
            guess = majority_date(day, stamps[0], stamps[-1])
        else:
            guess = day
    # A register day begins on its BusinessDate, so it can never be
    # shown before it (a sale rung just before a close that Passport
    # already files under the next day stays on that next day).
    return max(guess, day)


def date_for(
    day: date, at: datetime | None, periods: list[Period],
    provisional: date,
) -> date:
    """The reporting date of one event of BusinessDate ``day`` at
    ``at`` (rules 1–3)."""
    own = [p for p in periods if p.business_date == day]
    if len(own) == 1:
        return own[0].book_date
    if own:
        if at is None:
            return own[-1].book_date
        holding = [p for p in own if p.holds(at)]
        if holding:
            return holding[0].book_date
        return min(own, key=lambda p: p.distance(at)).book_date
    return provisional


def date_events(
    db: Session, store_id: int, day: date, events: list[Any],
) -> set[date]:
    """Set ``reporting_date`` on every event of BusinessDate ``day``;
    returns the dates used. Events of other days are left alone."""
    own = [e for e in events if e.business_date == day]
    if not own:
        return set()
    periods = load_periods(db, store_id, day, day)
    provisional = provisional_date(
        day, periods, (t for t in (e.event_time for e in own) if t),
    )
    used: set[date] = set()
    for e in own:
        e.reporting_date = date_for(day, e.event_time, periods, provisional)
        used.add(e.reporting_date)
    return used


def hour_slot(event: Any, shown: date) -> int | None:
    """Where an event goes on the hourly chart of the date it is shown
    on: hours counted from that date's midnight, so a register day that
    runs 5 Dec 23:50 → 6 Dec 23:50 (shown on 6 Dec) has its first sale
    in slot -1 (11 PM on 5 Dec) and its last in slot 23 (11 PM on
    6 Dec), never added together (owner, 2026-12-16). A 6 AM store's
    after-midnight sales go to slots 24-29. The hour is the event's
    own ``event_hour``; its date is the date of the stamp that hour
    came from. None when the event has no clock hour."""
    hour = event.event_hour
    if hour is None:
        return None
    for stamp in (event.started_at, event.ended_at):
        if stamp is not None and stamp.hour == hour:
            return int((stamp.date() - shown).days) * 24 + int(hour)
    return int(hour)


def live_date(
    db: Session, store_id: int, day: date, at: datetime | None,
) -> date:
    """The date the live hourly preview files a just-arrived event
    under, before its day is booked: rules 1–3 with the event's own
    time standing in for the day's first and last event. Booking
    rebuilds the preview, so a guess here never lasts."""
    periods = load_periods(db, store_id, day, day)
    provisional = provisional_date(day, periods, [at] if at else [])
    return date_for(day, at, periods, provisional)


__all__ = [
    "Period", "date_events", "date_for", "hour_slot",
    "live_date", "load_periods", "majority_date", "provisional_date",
]
