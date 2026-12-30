"""Which sales days a pull took, when a person says so.

A company that is late around a holiday takes two pulls' days in one
bank debit (owner, 2026-12-30: the Monday pull after Christmas came out
inside Tuesday's, so Tuesday's was $16,054.95 off and nobody could say
why). The calendar and the automatic matching stay as they are; a person
moves the days. The rules (Batches CLAUDE.md "A person says which days a
pull took"):

* **Every sales day is in exactly one pull.** A day put in this pull
  leaves the one it was in; a day left out goes back to the calendar's
  pull, or to the company's next one. Nothing counts twice or is lost.
* A pull that is done (reconciled, accepted, or a typed batch of its
  amount) keeps its days: unmatch it first.
* **A suggestion is only shown.** When a run of days adds up to what the
  bank took, the screen offers it; nobody's days move by themselves.
* The daily book is only read. Caller commits.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable

from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Modules.Batches.Models import ACHPull, ACHSchedule
from api.Modules.Batches.Services import ach_auto as ach
from api.Modules.Batches.Services import ach_calendar as cal

DONE = (ach.RECONCILED, ach.ACCEPTED)
# How far before a pull's own days a late day is looked for.
BACK_DAYS = 7
# A pull with no bank row looks this far for the one that took its days.
NEAR_DAYS = 10


@dataclass
class DayChoice:
    """A sales day a person may put in the pull."""
    figures: ach.DayFigures
    cents: int
    in_pull: bool
    # The run the day is in now; None = the company never takes it.
    run: date | None
    # That run is done: the day is spoken for.
    taken: bool

    @property
    def day(self) -> date:
        return self.figures.day


@dataclass
class DaySuggestion:
    """The days in a row that add up to what the bank took."""
    scheduled_on: date
    days: list[date]
    expected_cents: int
    bank_cents: int
    bank_date: date


class Days:
    """The store's pulls from ``lo`` to ``hi`` and the days in them."""

    def __init__(self, db: Session, store_id: int, lo: date, hi: date) -> None:
        from api.Modules.Tenancy.Models import Store

        self.db, self.store_id = db, store_id
        self.today = ach.store_local_today(db, store_id)
        self.book = ach.Book(db, store_id)
        far = timedelta(days=30)
        self.book.load(lo - far, hi + far)
        self.pulls = ach._pulls_by_key(db, store_id)
        self.typed = ach.typed_batches(db, store_id, lo - far, hi + far, book=self.book)
        self.small = ach.small_difference_cents(db.get(Store, store_id))
        self._rows: dict[int, Any] = {}

    def key(self, s: ACHSchedule, run: date) -> ach.PullKey:
        return (s.company or "").lower(), str(s.stream), run

    def cents(self, s: ACHSchedule, days: list[date]) -> int:
        return ach.expected_cents(
            self.book.figures(s.company, days), ach.parse_parts(s.parts))

    def bank_row(self, pull: ACHPull) -> Any:
        from api.Modules.BankSync.Models import BankTransaction

        i = int(pull.bank_transaction_id or 0)
        if i and i not in self._rows:
            self._rows[i] = self.db.get(BankTransaction, i)
        return self._rows.get(i)

    def days(self, s: ACHSchedule, run: date) -> list[date]:
        """The days the pull has now."""
        pull = self.pulls.get(self.key(s, run))
        if pull is not None and pull.covered_days:
            return ach.parse_days(pull.covered_days)
        return ach.days_of(s, run)

    def done(self, s: ACHSchedule, run: date) -> bool:
        """The pull is reconciled, accepted, or a batch a person typed
        for it is its money."""
        key = self.key(s, run)
        pull = self.pulls.get(key)
        if pull is not None and pull.state in DONE:
            return True
        typed = self.typed.get(key)
        return typed is not None and ach.fit(
            int(typed.ach_amount_cents or 0), self.cents(s, self.days(s, run)),
            int(s.tolerance_cents or 0)) != ach.OTHER

    def choices(self, s: ACHSchedule, run: date) -> list[DayChoice]:
        """The days a person may put in the pull: its own, a week before
        them, and up to the day before the bank took it. Never before the
        calendar's Start from, nor a day that has not come."""
        from api.Modules.BankSync.Services.categorize import bank_date_for

        mine = self.days(s, run)
        pull = self.pulls.get(self.key(s, run))
        row = self.bank_row(pull) if pull is not None else None
        bank_day = max(cal.bank_window(run)[0], *([bank_date_for(row)] if row else [run]))
        eve = min(bank_day - timedelta(days=1), self.today)
        lo = max(s.starts_on, min([*mine, eve]) - timedelta(days=BACK_DAYS))
        hi = max([eve, *mine])
        parts = ach.parse_parts(s.parts)
        done = {run: False}
        out = []
        for f in self.book.figures(
            s.company, [lo + timedelta(days=n) for n in range((hi - lo).days + 1)],
        ):
            now = run if f.day in mine else ach.run_of(s, f.day)
            if now is not None and now not in done:
                done[now] = self.done(s, now)
            out.append(DayChoice(
                figures=f, cents=f.total(parts), in_pull=f.day in mine, run=now,
                taken=now is not None and done[now]))
        return out

    def suggest(self, s: ACHSchedule, run: date) -> DaySuggestion | None:
        """For a pull off by more than a small difference: the days in a
        row, none of another pull that is done, that add up to its bank
        row. The fewest days with money moved wins."""
        from api.Modules.BankSync.Services.categorize import bank_date_for

        pull = self.pulls.get(self.key(s, run))
        row = self.bank_row(pull) if pull is not None and pull.state == ach.REVIEW else None
        if row is None:
            return None
        bank = abs(int(row.amount_cents or 0))
        near = max(self.small, int(s.tolerance_cents or 0))
        found = self.choices(s, run)
        if abs(sum(c.cents for c in found if c.in_pull) - bank) <= near:
            return None
        best: tuple[tuple[int, int, int], list[DayChoice]] | None = None
        for i in range(len(found)):
            for j in range(i, len(found)):
                if found[j].taken:
                    break
                some = found[i:j + 1]
                off = abs(sum(c.cents for c in some) - bank)
                if off > near or not any(c.in_pull and c.cents for c in some):
                    continue
                moved = [c for n, c in enumerate(found) if c.in_pull != (i <= n <= j)]
                score = (sum(1 for c in moved if c.cents), off, len(moved))
                if best is None or score < best[0]:
                    best = (score, some)
        if best is None:
            return None
        return DaySuggestion(
            scheduled_on=run, days=[c.day for c in best[1]],
            expected_cents=sum(c.cents for c in best[1]),
            bank_cents=bank, bank_date=bank_date_for(row))

    def suggest_for(self, s: ACHSchedule, run: date) -> DaySuggestion | None:
        """The pull's own suggestion; for one the bank does not show, the
        one of a pull near it that took all its days."""
        pull = self.pulls.get(self.key(s, run))
        if pull is not None and (pull.state in DONE or pull.bank_transaction_id):
            return self.suggest(s, run)
        mine = {d for d in self.days(s, run) if self.cents(s, [d])}
        if not mine or self.done(s, run):
            return None
        name, stream, _run = self.key(s, run)
        others = sorted(
            (r for (c, st, r) in self.pulls
             if (c, st) == (name, stream) and r != run and abs((r - run).days) <= NEAR_DAYS),
            key=lambda r: abs((r - run).days))
        for other in others:
            found = self.suggest(s, other)
            if found is not None and mine <= set(found.days):
                return found
        return None


def around(db: Session, store_id: int, runs: Iterable[date]) -> Days:
    runs = list(runs)
    return Days(db, store_id, min(runs), max(runs))


def suggestions_for(
    db: Session, store_id: int, pulls: Iterable[ACHPull],
) -> dict[int, list[date]]:
    """The suggested days of each pull that has some, by pull id: for
    Reconcile's rows, with a fixed number of queries for them all."""
    waiting = [p for p in pulls if p.state == ach.REVIEW and p.bank_transaction_id]
    if not waiting:
        return {}
    scheds = {((s.company or "").lower(), str(s.stream)): s
              for s in ach._schedules(db, store_id, active_only=False)}
    days = around(db, store_id, [p.scheduled_on for p in waiting])
    out: dict[int, list[date]] = {}
    for p in waiting:
        s = scheds.get(((p.company or "").lower(), str(p.stream)))
        found = days.suggest(s, p.scheduled_on) if s is not None else None
        if found is not None:
            out[int(p.id)] = found.days
    return out


def choose_days(
    db: Session, store_id: int, schedule_id: int, scheduled_on: date,
    wanted: Iterable[date],
) -> date:
    """A person says which sales days the pull took. With none left the
    pull did not run: its days go to the company's next one. Pulls the
    change touches keep the bank row they found, and the matcher runs, so
    one that now adds up reconciles by itself. Returns the pull to show:
    this one, or the one that has its days now."""
    sched = ach.find_schedule(db, store_id, schedule_id)
    days = around(db, store_id, [scheduled_on])
    pull = days.pulls.get(days.key(sched, scheduled_on))
    if pull is not None and pull.state in DONE:
        raise ach.AchError("already_reconciled", "This pull is already reconciled.")
    if pull is None:
        ach._check_scheduled(sched, scheduled_on)
    choices = {c.day: c for c in days.choices(sched, scheduled_on)}
    want = set(wanted)
    if want - choices.keys():
        raise ach.AchError("bad_days", "A day is too far from this pull.")
    if any(choices[d].taken and not choices[d].in_pull for d in want):
        raise ach.AchError(
            "day_taken", "A day is already in another pull that is reconciled.")
    if len(ach._iso_days(sorted(want))) > ach.MAX_DAYS_TEXT:
        raise ach.AchError("bad_days", "Too many days for one pull.")

    def left_out(d: date) -> date:
        run = cal.scheduled_pull(sched.pull_days, d)
        if run is None or run == scheduled_on or days.done(sched, run):
            run = cal.next_run(sched.pull_days, scheduled_on)
            while days.done(sched, run):
                run = cal.next_run(sched.pull_days, run)
        return run

    had = {d for d, c in choices.items() if c.in_pull}
    moved = ach.moved_days(sched)
    touched = {scheduled_on} | {r for r in (choices[d].run for d in want) if r is not None}
    for d in want:
        moved[d] = scheduled_on
    for d in sorted(had - want):
        moved[d] = left_out(d)
        touched.add(moved[d])
    ach.set_moved_days(sched, moved)
    sched.updated_at = utc_now()
    for run in sorted(touched):
        _follow(db, sched, days, run)
    db.flush()
    if sched.active:
        ach.run_store(db, store_id)
    return scheduled_on if want else min(
        (moved[d] for d in had), default=scheduled_on)


def _follow(db: Session, sched: ACHSchedule, days: Days, run: date) -> None:
    """A stored pull takes its new days. The bank row it found stays, so
    the person goes on with the row they were looking at; with no row,
    what was said of its old days is forgotten."""
    pull = days.pulls.get(days.key(sched, run))
    now = ach.days_of(sched, run)
    if pull is None or ach.parse_days(pull.covered_days) == now:
        return
    row = days.bank_row(pull)
    if not now or row is None:
        ach._release(db, pull)
        db.delete(pull)
        return
    pull.covered_days = ach._iso_days(now)
    pull.expected_cents = days.cents(sched, now)
    ach._ensure_batch(db, pull, row, cleared=False)
    ach._finish_review(db, sched, pull, now, int(pull.expected_cents))


__all__ = ["DayChoice", "DaySuggestion", "Days", "around", "choose_days", "suggestions_for"]
