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
    # (or will, once it is counted), and what they add to its own: one
    # reading, or two when a day nobody filled in is among them.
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
        self.first: Any = None
        self.last: Any = None
        self.total = 0

    def closed_by(self, r: Any) -> int:
        """One over / short for the run with ``r`` as its last day."""
        own = _c(r.over_short_cents)
        if self.last is None:
            return own
        return self.total + own + _c(r.forward_balance_cents) - _handed_on(self.last)

    def opening(self, r: Any) -> int:
        """The cash the run started with, ``r`` being its last day."""
        return _c((self.first or r).forward_balance_cents)

    def add(self, r: Any) -> None:
        self.total = self.closed_by(r)
        self.first, self.last = self.first or r, r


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
    was made: a day already past never changes.
    """
    out = CashCounts()
    # The days waiting for a count, and those of them since cash last
    # went to the bank or a drop.
    waiting, since = _Run(), _Run()
    # Of the waiting days: those with money moved, those a person filled
    # in, and what the others moved.
    moved: list[date] = []
    filled: list[date] = []
    unwritten = 0
    # Whether anything says what was in the drawer before the waiting
    # days: a count, or the opening cash typed on the store's first day.
    known = False
    for n, r in enumerate(days):
        own, day = _c(r.over_short_cents), r.report_date
        if n == 0:
            known = _c(r.forward_balance_cents) != 0
        if own:
            out.entered.add(day)
        spans = [waiting.closed_by(r)]
        if len(filled) != len(moved):
            spans.insert(0, spans[0] + unwritten)
        safe = _c(r.safe_balance_cents)
        in_hand = safe + _put_away(r)
        figure = nearest(spans, in_hand)
        # Too little to go by: believed only while small, else a start.
        unsure = bool(moved and not known) or len(moved) > MAX_WAITING
        # The days the figure took in: on 0 between two readings, those
        # a person entered.
        covered = moved if figure == spans[-1] else filled
        opening = waiting.opening(r)
        counted = safe != 0 or _all_put_away(r, figure, opening)
        if not counted and opening <= 0:
            # Everything goes to the bank: once the days since the last
            # time it did come out, so do the ones before them.
            counted = _all_put_away(r, since.closed_by(r), since.opening(r))
        new_start = unsure and (not counted or abs(figure) > SMALL * in_hand)
        if not new_start:
            if covered:
                out.together[day] = list(covered)
            if spans != [own]:
                out.brought[day] = [c - own for c in spans]
        if not counted:
            cash_in, cash_out = _moves(r)
            idle = (cash_in, cash_out) == (0, 0)
            # A closed day says nothing about the cash, and neither may
            # its row; only the store's first one can hold an opening
            # cash no other day has.
            if not idle or (n == 0 and known):
                waiting.add(r)
                since.add(r)
            if _put_away(r):
                since = _Run()
            if not idle:
                moved.append(day)
                if _filled_in(r):
                    filled.append(day)
                else:
                    unwritten += cash_in - cash_out
            if own:
                out.uncounted.append(day)
                if idle:
                    out.idle.add(day)
            else:
                out.figures[day] = 0
            continue
        if new_start:
            # Measured only against the opening cash a person typed for
            # this very day.
            typed = r.forward_balance_override_cents is not None
            figure = own if typed else 0
        out.figures[day] = figure
        waiting, since = _Run(), _Run()
        moved, filled, unwritten = [], [], 0
        known = True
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
