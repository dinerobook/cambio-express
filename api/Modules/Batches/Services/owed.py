"""What the store owes each money transfer company on a day.

The month-end tally (owner, 2026-12-23) needs it: a customer's $212 is
in the drawer, but it is the company's until its ACH takes it. The
rules (Batches CLAUDE.md "Owed to each company"):

* Worked out on read from the daily book (``ach_auto.Book``) and the
  pulls, never stored. NOTHING here writes, the daily book least of all.
* Owed = the sales days no pull has taken yet by that day, in the
  figures the company's calendar says its pull is made of.
* A pull took its days on its bank row's day, or on the date of the
  batch a person typed for it. One still in review has not.
* What a pull took more or less than its days say, and nobody put on
  the P&L, is ``difference``: not owed, but shown, so that
  owed + difference = the book - what left the bank - the P&L's part.
* Nothing is guessed: with no calendar, or before the calendar can
  say, the amount is None and never $0.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.Batches.Models import ACHBatch, ACHPull, ACHSchedule
from api.Modules.Batches.Services import ach_auto as ach
from api.Modules.Batches.Services import ach_calendar as cal

NO_CALENDAR = "no_calendar"
BEFORE_CALENDAR = "before_calendar"

# A company with no calendar is listed when the daily book had a figure
# for it in this many days.
SEEN_DAYS = 31
# A tagged bank row and a typed batch this many days apart, for the
# same amount or close, are the same money (the matcher's own reach).
SAME_MONEY_DAYS = 4


@dataclass
class Owed:
    company: str
    stream: str
    # None = not known, ``reason`` says why.
    owed_cents: int | None = None
    # The part of it whose pull should have reached the bank by now.
    late_cents: int = 0
    difference_cents: int | None = None
    oldest_day: date | None = None
    # The first day the amount can be worked out for.
    known_from: date | None = None
    reason: str = ""


def _known_from(s: ACHSchedule) -> date:
    """The calendar starts on ``starts_on``, but the days before it are
    still owed until their pull lands: the amount is whole from then."""
    before = [s.starts_on - timedelta(days=n) for n in range(1, 8)]
    pulls = [cal.scheduled_pull(s.pull_days, d) for d in before]
    return max([s.starts_on, *(cal.bank_window(p)[0] for p in pulls if p)])


def _first_bank_day(s: ACHSchedule) -> date | None:
    """The bank day of the calendar's first pull: money that left
    before it was for days before the calendar."""
    pulls = cal.scheduled_pulls(
        s.pull_days, s.starts_on, s.starts_on, s.starts_on + timedelta(days=14))
    return cal.bank_window(pulls[0])[0] if pulls else None


def _name(company: str | None) -> str:
    return (company or "").strip().lower()


class _Money:
    """Every ACH of the store up to a day: pulls with their bank row,
    typed batches, and bank rows tagged for a company by hand."""

    def __init__(self, db: Session, store_id: int, day: date, book: ach.Book,
                 since: date) -> None:
        from api.Modules.BankSync.Models import BankTransaction
        from api.Modules.BankSync.Services.categorize import bank_date_for

        self.day = day
        pulls = list(db.query(ACHPull).filter(ACHPull.store_id == store_id))
        linked = {int(p.bank_transaction_id) for p in pulls if p.bank_transaction_id}
        rows = [
            t for t in db.query(BankTransaction).filter(
                BankTransaction.store_id == store_id,
                BankTransaction.id.in_(linked)
                | BankTransaction.category_slug.startswith("mt_ach_", autoescape=True))
            if (t.status or "") != "void" and bank_date_for(t) <= day
        ]
        by_id = {int(t.id): t for t in rows}
        self.taken: list[tuple[ACHPull, int]] = [
            (p, abs(int(by_id[int(p.bank_transaction_id)].amount_cents or 0)))
            for p in pulls
            if p.state in (ach.RECONCILED, ach.ACCEPTED)
            and int(p.bank_transaction_id or 0) in by_id
        ]
        # (tag, day, cents out of the bank; a return is negative)
        self.tagged: list[tuple[str, date, int]] = [
            (str(t.category_slug), bank_date_for(t), -int(t.amount_cents or 0))
            for t in rows if int(t.id) not in linked and t.dismissed_at is None
        ]
        held = {int(p.batch_id) for p in pulls if p.batch_id}
        self.typed = [
            b for b in db.query(ACHBatch).filter(
                ACHBatch.store_id == store_id, ACHBatch.ach_date <= day)
              .order_by(ACHBatch.ach_date, ACHBatch.id)
            if int(b.id) not in held
        ]
        self.covers = (
            ach.typed_batches(db, store_id, since, day, book=book) if self.typed else {})

    def tagged_alone(self, company: str, typed: list[ACHBatch]) -> list[tuple[date, int]]:
        """The tagged rows that are no typed batch's money."""
        left, out = list(typed), []
        for tag, on, cents in sorted(self.tagged):
            if tag != ach.ach_tag_for(company):
                continue
            same = [b for b in left
                    if abs((b.ach_date - on).days) <= SAME_MONEY_DAYS
                    and ach.fit(cents, int(b.ach_amount_cents or 0), 0) != ach.OTHER]
            if same:
                left.remove(min(same, key=lambda b: (
                    abs(int(b.ach_amount_cents or 0) - cents), abs((b.ach_date - on).days))))
            else:
                out.append((on, cents))
        return out


def _on_the_pl(pull: ACHPull, bank_cents: int) -> int:
    """The part of a pull's difference a person put on the P&L: + when
    the bank took less than the daily book says, - when more."""
    cents = int(pull.pl_cents or 0) if pull.pl_slug else 0
    return cents if bank_cents < int(pull.expected_cents or 0) else -cents


def _one(s: ACHSchedule, money: _Money, book: ach.Book, *, takes_loose: bool) -> Owed:
    day, name = money.day, _name(s.company)
    row = Owed(s.company, s.stream, known_from=_known_from(s))
    if row.known_from is None or day < row.known_from:
        row.reason = BEFORE_CALENDAR
        return row
    parts = ach.parse_parts(s.parts)

    def booked(days: list[date]) -> int:
        return ach.expected_cents(book.figures(s.company, days), parts)

    pulled: set[date] = set()
    difference = 0

    def take(days: list[date], cents: int) -> None:
        nonlocal difference
        # A day two pulls name (the calendar changed since) counts once.
        difference += booked([d for d in days if d <= day and d not in pulled]) - cents
        pulled.update(days)

    for pull, cents in money.taken:
        days = ach.parse_days(pull.covered_days)
        if (_name(pull.company), pull.stream) != (name, s.stream) or not days:
            continue
        if days[-1] >= s.starts_on:
            take(days, cents + _on_the_pl(pull, cents))

    before_start: set[int] = set()
    settled: set[int] = set()
    for (company, stream, scheduled_on), batch in money.covers.items():
        if (company, stream) != (name, s.stream) or batch.ach_date > day:
            continue
        days = cal.covered_days(s.pull_days, scheduled_on, s.starts_on)
        if not days:
            before_start.add(int(batch.id))
            continue
        cents, expected = int(batch.ach_amount_cents or 0), booked(days)
        if expected <= 0 or ach.fit(cents, expected, int(s.tolerance_cents or 0)) != ach.OTHER:
            settled.add(int(batch.id))
            take(days, cents)

    first = _first_bank_day(s)
    if takes_loose and first is not None:
        # Money that went to the company and is no pull of the calendar:
        # a second debit the same day, a batch far from the book.
        typed = [b for b in money.typed if _name(b.company) == name]
        others = {int(b.id) for (c, stream, _d), b in money.covers.items()
                  if c == name and stream != s.stream}
        loose = [
            int(b.ach_amount_cents or 0) for b in typed
            if int(b.id) not in settled | before_start | others and b.ach_date >= first
        ] + [cents for on, cents in money.tagged_alone(s.company, typed) if on >= first]
        difference -= sum(loose)

    owed = 0
    days = [s.starts_on + timedelta(days=n) for n in range((day - s.starts_on).days + 1)]
    for f in book.figures(s.company, [d for d in days if d not in pulled]):
        cents = f.total(parts)
        if not cents:
            continue
        owed += cents
        row.oldest_day = row.oldest_day or f.day
        run = cal.scheduled_pull(s.pull_days, f.day)
        if run is not None and cal.bank_window(run)[2] < day:
            row.late_cents += cents
    row.owed_cents, row.difference_cents = owed, difference
    return row


def _without_calendar(
    db: Session, store_id: int, day: date, book: ach.Book, have: set[tuple[str, str]],
) -> list[Owed]:
    from api.Modules.DailyBook.Models import MoneyServiceSummary, MoneyTransferSummary

    names: dict[str, str] = {}
    since = day - timedelta(days=SEEN_DAYS - 1)
    for model in (MoneyTransferSummary, MoneyServiceSummary):
        found: Any = db.query(model.company).filter(
            model.store_id == store_id,
            model.report_date >= since, model.report_date <= day).distinct()
        for (company,) in found:
            names.setdefault(_name(company), (company or "").strip())
    days = [since + timedelta(days=n) for n in range(SEEN_DAYS)]
    return [
        Owed(names[name], stream, reason=NO_CALENDAR)
        for name in names for stream in ach.STREAMS
        if (name, stream) not in have
        and any(f.parts.get(p) for f in book.figures(names[name], days)
                for p in ach.DEFAULT_PARTS[stream])
    ]


def owed_on(db: Session, store_id: int, day: date) -> list[Owed]:
    """What the store owes at the end of ``day``, one row per company
    and stream (money orders come out in their own ACH), by company. A
    calendar switched off still counts for the days it had. Reading
    only."""
    schedules = ach._schedules(db, store_id, active_only=False)
    book = ach.Book(db, store_id)
    since = min([day - timedelta(days=SEEN_DAYS), *(s.starts_on for s in schedules)])
    book.load(since, day)
    out: list[Owed] = []
    if schedules:
        money = _Money(db, store_id, day, book, since)
        # A batch or a tag does not say its stream: transfers, when the
        # company has that calendar.
        transfers = {_name(s.company) for s in schedules if s.stream == ach.TRANSFERS}
        out = [_one(s, money, book, takes_loose=(
                   s.stream == ach.TRANSFERS or _name(s.company) not in transfers))
               for s in schedules]
    have = {(_name(s.company), str(s.stream)) for s in schedules}
    out += _without_calendar(db, store_id, day, book, have)
    return sorted(out, key=lambda r: (r.company.lower(), ach.STREAMS.index(r.stream)))


__all__ = ["BEFORE_CALENDAR", "NO_CALENDAR", "Owed", "owed_on"]
