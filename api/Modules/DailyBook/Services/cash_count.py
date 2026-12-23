"""Was the cash counted that day, and what is its over / short worth?

A day nobody counted has no over / short: "Safe balance" is still 0,
so the formula calls every dollar in the drawer missing. Those figures
used to reach the Monthly P&L, the dashboard and the emails as a loss
(owner, 2026-12-22). INVARIANTS.md "A day nobody counted".

Pure reads. ``settle`` is the one rule; everything that shows or sums
an over / short asks it, never the stored column alone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

# After more days than this with no count, or with nothing that says what
# was in the drawer before them, a figure is believed only while small.
MAX_WAITING = 31
# "Small": this part of the cash put away (or counted), and of the
# drawer's opening cash.
SMALL = 0.10
# Up to this part of the cash counted, a difference is the day's own slip
# and no sign of the bank's cash being used for something not written.
SLIP = 0.01


@dataclass
class CashCounts:
    """What a store's days say once the counts are read in order."""
    # A day the cash was counted → the over / short it adds to the
    # P&L, in cents.
    figures: dict[date, int] = field(default_factory=dict)
    # Days with no count: no figure, nothing added.
    uncounted: list[date] = field(default_factory=list)
    # Those of them with no money moved (a closed day).
    idle: set[date] = field(default_factory=set)
    # A day → the uncounted days before it that its figure also covers
    # (or will, once it is counted), and its over / short with them in
    # it: one reading, or two when a day nobody filled in is among them;
    # pairs when the days can be read from more than one opening cash.
    together: dict[date, list[date]] = field(default_factory=dict)
    brought: dict[date, list[int]] = field(default_factory=dict)
    # Days whose stored over / short is not 0, counted or not.
    entered: set[date] = field(default_factory=set)

    def between(self, start: date, end: date) -> "CashCounts":
        return CashCounts(
            figures={d: c for d, c in self.figures.items() if start <= d <= end},
            uncounted=[d for d in self.uncounted if start <= d <= end],
            idle={d for d in self.idle if start <= d <= end},
            together={d: w for d, w in self.together.items() if start <= d <= end},
            brought={d: c for d, c in self.brought.items() if start <= d <= end},
            entered={d for d in self.entered if start <= d <= end},
        )

    def dollars(self, day: date) -> float | None:
        """The day's over / short; None while nobody counted it."""
        cents = self.figures.get(day)
        return None if cents is None else cents / 100.0


def _c(v: Any) -> int:
    return int(v or 0)


def _put_away(r: Any) -> int:
    """Cash that left the drawer for the bank or a drop."""
    return _c(r.cash_deposit_cents) + _c(r.outside_cash_drops_cents)


def _handed_on(r: Any) -> int:
    """The opening cash the next day takes from this one (the carry,
    Services/reports.py): nothing from a day nobody closed."""
    if not (_c(r.safe_balance_cents) or _put_away(r)):
        return 0
    return _c(r.safe_balance_cents) + _c(r.outside_cash_drops_cents)


def _all_put_away(r: Any, figure: int, opening: int) -> bool:
    """Is this day's empty safe a count: did the cash go to the bank or
    a drop? ``figure`` and ``opening`` are the day's own, or those of it
    and the days waiting before it."""
    away, off = _put_away(r), abs(figure)
    if away <= 0:
        return False
    if opening > 0 and off > SMALL * opening:
        return False            # the drawer's own cash is still in it
    return off <= SMALL * away or (r.locked_at is not None and off < away)


def _moves(r: Any) -> tuple[int, int]:
    """(cash in, cash out) of the day, its opening cash left out."""
    return (
        r.total_receipts_cents - _c(r.forward_balance_cents),
        r.total_disbursements_cents
        - _c(r.check_purchases_cents) - _c(r.check_expense_cents),
    )


def _filled_in(r: Any) -> bool:
    """A person entered the day. False when all it holds is cash taken
    from the bank and checks deposited, which the bank feed books: what
    that cash was used for may never have been written down."""
    cash_in, cash_out = _moves(r)
    return bool(
        cash_in - _c(r.from_bank_cents) or cash_out - _c(r.checks_deposit_cents)
    )


class _Run:
    """Days in a row read as one: the cash at the last close, less the
    first day's opening cash and everything that came in and went out
    between. Kept as a running total, one step per day."""

    def __init__(self) -> None:
        self.start = 0
        self.last: Any = None
        self.total = 0

    def closed_by(self, own: int, flow: int) -> int:
        """One over / short for the run with this day as its last.
        ``flow`` is the day's own without its opening cash."""
        if self.last is None:
            return own
        return self.total + flow - _handed_on(self.last)

    def add(self, r: Any, flow: int, opening: int) -> None:
        if self.last is None:
            self.start = opening
        self.total = self.closed_by(flow - opening, flow)
        self.last = r


@dataclass
class _Answer:
    """What one reading makes of a day."""
    # The day's over / short with the waiting days in it (`nearest`).
    spans: list[int]
    figure: int
    covered: list[date]
    counted: bool
    believed: bool
    # Days wait in this reading; else it is the day's own figure.
    waited: bool

    @property
    def off(self) -> int:
        """How far from zero. A 0 between two readings is as far as the
        nearer of them."""
        if self.figure in self.spans:
            return abs(self.figure)
        return min(abs(c) for c in self.spans)


class _Reading:
    """The days waiting for a count, read from one starting point."""

    def __init__(self, known: bool) -> None:
        # Whether anything says what was in the drawer before them: a
        # count, or an opening cash a person typed.
        self.known = known
        # All of them, and those since cash last went to the bank or a
        # drop.
        self.waiting, self.since = _Run(), _Run()
        # Those with money moved, those a person filled in, and what the
        # others moved.
        self.moved: list[date] = []
        self.filled: list[date] = []
        self.unwritten = 0

    def read(self, r: Any, own: int, flow: int, opening: int) -> _Answer:
        spans = [self.waiting.closed_by(own, flow)]
        if len(self.filled) != len(self.moved):
            spans.insert(0, spans[0] + self.unwritten)
        safe = _c(r.safe_balance_cents)
        in_hand = safe + _put_away(r)
        figure = nearest(spans, in_hand)
        start = opening if self.waiting.last is None else self.waiting.start
        counted = safe != 0 or _all_put_away(r, figure, start)
        if not counted and start <= 0:
            # Everything goes to the bank: once the days since the last
            # time it did come out, so do the ones before them.
            counted = _all_put_away(
                r, self.since.closed_by(own, flow),
                opening if self.since.last is None else self.since.start)
        # Too little to go by: believed only while small.
        unsure = bool(self.moved and not self.known) or len(self.moved) > MAX_WAITING
        return _Answer(
            spans=spans, figure=figure,
            # On 0 between two readings, the days a person entered.
            covered=self.moved if figure == spans[-1] else self.filled,
            counted=counted,
            believed=not unsure or (counted and abs(figure) <= SMALL * in_hand),
            waited=self.waiting.last is not None,
        )

    def wait(self, r: Any, flow: int, opening: int, holds: bool) -> None:
        """One more day nobody counted. A closed day says nothing about
        the cash, and neither may its row, unless it ``holds`` an
        opening cash no other day has."""
        cash_in, cash_out = _moves(r)
        idle = (cash_in, cash_out) == (0, 0)
        if not idle or holds:
            self.waiting.add(r, flow, opening)
            self.since.add(r, flow, opening)
        if _put_away(r):
            self.since = _Run()
        if idle:
            return
        self.moved.append(r.report_date)
        if _filled_in(r):
            self.filled.append(r.report_date)
        else:
            self.unwritten += cash_in - cash_out


def nearest(readings: Sequence[int], in_hand: int) -> int:
    """``readings`` = one figure, or (days nobody filled in left out,
    those days taken as they stand). What the bank's cash was used for
    may be missing from them, so the truth lies between: the one nearer
    zero, and nothing when leaving them out turns a loss into a gain or
    the other way round (beyond a slip, by the cash counted)."""
    left_out, as_is = readings[0], readings[-1]
    if abs(as_is) <= abs(left_out):
        return as_is
    if left_out * as_is < 0 and abs(left_out) > SLIP * in_hand:
        return 0
    return left_out


def settle(days: Iterable[Any]) -> CashCounts:
    """Read one store's ``DailyReport`` rows, oldest first, from a day
    whose safe was typed or from the store's first day.

    The money of an uncounted day is in the next count, so that count
    is read over all of them, and what it finds is dated on the day it
    was made: a day already past never changes. A day whose opening cash
    is not what the days before hand on may start afresh instead: both
    are read, and the one nearer zero is the figure.
    """
    out = CashCounts()
    readings = [_Reading(known=False)]
    # What the last closed day hands on; None before there is one.
    kept: int | None = None
    for n, r in enumerate(days):
        own, day = _c(r.over_short_cents), r.report_date
        opening, carry = _c(r.forward_balance_cents), kept or 0
        flow = own + opening
        pinned = r.forward_balance_override_cents is not None
        if opening == 0 and carry and not pinned:
            # An old row that was never given its opening cash. A locked
            # day keeps the figure it was locked with.
            opening = carry
            if r.locked_at is None:
                own -= carry
        # Its opening cash is on no other day. (A locked day nobody
        # pinned only keeps an older carry.)
        holds = opening != carry and (
            pinned or kept is None or r.locked_at is None)
        if n == 0 or (holds and readings[0].waiting.last is None):
            readings[0].known = readings[0].known or opening != 0 or n > 0
        elif holds:
            readings.append(_Reading(known=True))
            del readings[1:-MAX_WAITING]
        if own:
            out.entered.add(day)
        answers = [x.read(r, own, flow, opening) for x in readings]
        usable = [a for a in answers if a.believed]
        counted = [a for a in usable if a.counted]
        best = min(counted or usable[:1], key=lambda a: a.off, default=None)
        if best is not None and best.covered:
            out.together[day] = list(best.covered)
        brought: list[list[int]] = []
        for a in usable:
            if a.waited and a.spans not in brought:
                brought.append(a.spans)
        if len(brought) > 1:
            brought = [[b[0], b[-1]] for b in brought]
        if brought:
            out.brought[day] = [c for b in brought for c in b]
        if _c(r.safe_balance_cents) or _put_away(r):
            kept = _handed_on(r)
        if any(a.counted for a in usable or answers):
            out.figures[day] = best.figure if best is not None and counted else 0
            readings = [_Reading(known=True)]
            continue
        if own:
            out.uncounted.append(day)
            if _moves(r) == (0, 0):
                out.idle.add(day)
        else:
            out.figures[day] = 0
        for x in readings:
            x.wait(r, flow, opening, holds and x is readings[-1])
    return out


def cash_counts(
    db: Session, store_id: int, d_from: date, d_to: date,
) -> CashCounts:
    """``settle`` for the days ``d_from``..``d_to``: two queries, the
    range and the days since the last safe balance typed before it."""
    from api.Modules.DailyBook.Repositories.reports import (
        list_reports_in_period, reports_since_last_safe,
    )

    return settle([
        *reports_since_last_safe(db, store_id, d_from),
        *list_reports_in_period(db, [store_id], d_from, d_to),
    ]).between(d_from, d_to)


def counts_for_new_day(
    db: Session, store_id: int, day: date, opening_cents: int,
) -> CashCounts:
    """The same for a day not saved yet, which opens with
    ``opening_cents``: what its count will take in."""
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.DailyBook.Repositories.reports import reports_since_last_safe

    # Never added to the session.
    new = DailyReport(
        store_id=store_id, report_date=day,
        forward_balance_cents=opening_cents, over_short_cents=-opening_cents)
    return settle([*reports_since_last_safe(db, store_id, day), new]).between(day, day)


def day_over_short(db: Session, store_id: int, day: date) -> float | None:
    """One day's over / short in dollars; None while nobody counted."""
    return cash_counts(db, store_id, day, day).dollars(day)
