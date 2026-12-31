"""ACH auto-reconcile (owner, 2026-12-14).

Each money transfer company pulls the store's money from the bank by
ACH on its own calendar (Intermex on Monday for Thursday and Friday).
The store sets that calendar up once per company and stream
(``ACHSchedule``); DineroBook then works out each pull from the daily
book, finds it in the bank feed and reconciles it:

* **Read only on the daily book.** The expected pull is the covered
  days' figures from the Services box (``msb_mt_summary`` /
  ``msb_mt_service``). Nothing here writes a daily book row, ever
  (owner: "make sure Dailybook is not touched").
* **Links, never books.** Reconciling links the pull, its ``ACHBatch``
  and the bank row, and tags the bank row "MT ACH: <company>", a tag
  that books nothing. Only an untagged (or already "MT ACH" tagged)
  bank row with no daily book line is ever a candidate, so the bank
  tag can never move a daily book line either.
* **Exact or a person.** A bank row equal to the expected pull (within
  the allowed difference) reconciles by itself; anything else waits
  for a person (``review``), who accepts it with a note or unmatches
  it ("No" is remembered: ``rejected_bank_ids``).
* **Opt-in.** Per-store flag ``ach_auto_reconcile`` (off by default,
  never fails open). Off = every screen and number as before.

See api/Modules/Batches/CLAUDE.md "ACH auto-reconcile". Writes stay
with the caller's transaction (caller commits).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Core.Clock import store_local_today, utc_now
from api.Modules.Batches.Models import ACHBatch, ACHPull, ACHSchedule
from api.Modules.Batches.Services import ach_calendar as cal

FEATURE_FLAG = "ach_auto_reconcile"

TRANSFERS = "transfers"
MONEY_ORDERS = "money_orders"
STREAMS = (TRANSFERS, MONEY_ORDERS)

RECONCILED = "reconciled"
ACCEPTED = "accepted"
REVIEW = "review"
STORED_STATES = (RECONCILED, ACCEPTED, REVIEW)
# Worked out live, never stored.
WAITING = "waiting"
NOT_SEEN = "not_seen"
CHANGED = "changed"
# A batch someone typed on the ACH batches page already covers this
# pull's bank day: it is left alone, never matched a second time.
BY_HAND = "by_hand"

# How far back the matcher looks on each run, and how far the
# Expected pulls list reaches.
LOOKBACK_DAYS = 60
LIST_BACK_DAYS = 35
LIST_AHEAD_DAYS = 7


@dataclass(frozen=True)
class Part:
    stream: str
    sign: int


# The daily book figures a pull can be made of. Sign: +1 the company
# pulls it, -1 it comes off the pull. Order = the order shown.
PARTS: dict[str, Part] = {
    "sends":        Part(TRANSFERS, +1),
    "tax":          Part(TRANSFERS, +1),
    "fees":         Part(TRANSFERS, +1),
    "commission":   Part(TRANSFERS, -1),
    "debit_card":   Part(TRANSFERS, -1),
    "payouts":      Part(TRANSFERS, -1),
    "bill_payment": Part(TRANSFERS, +1),
    "top_up":       Part(TRANSFERS, +1),
    "recharge":     Part(TRANSFERS, +1),
    "mo_amount":    Part(MONEY_ORDERS, +1),
    "mo_fees":      Part(MONEY_ORDERS, +1),
    "mo_charge":    Part(MONEY_ORDERS, +1),
}

# Owner, 2026-12-14: reconcile on the full amount (sends + tax + the
# full fee; the commission comes back at the start of next month);
# debit card and payouts as the company's report shows them, which the
# cashier types on the daily book row; bill payments go with the
# transfers; money orders are their own ACH (face value plus the
# company's charge per order). Every tick can be changed per company.
DEFAULT_PARTS: dict[str, tuple[str, ...]] = {
    TRANSFERS: ("sends", "tax", "fees", "debit_card", "payouts",
                "bill_payment", "top_up", "recharge"),
    MONEY_ORDERS: ("mo_amount", "mo_charge"),
}


class AchError(ValueError):
    """A refused request; ``code`` goes to the client."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


# ── Switch, slugs, parsing ─────────────────────────────────


def enabled(db: Session, store_id: int) -> bool:
    from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled

    return opt_in_flag_enabled(db, store_id, FEATURE_FLAG)


def ach_tag_for(company: str) -> str:
    """The bank tag ("MT ACH: <company>") for a company. The three
    shipped companies keep their historical slugs."""
    import re

    base = re.sub(r"[^a-z0-9]+", "_", (company or "").lower()).strip("_")
    return f"mt_ach_{base or 'company'}"[:60]


def parse_parts(raw: str | None) -> list[str]:
    return [p for p in (raw or "").split(",") if p in PARTS]


def clean_parts(stream: str, parts: Iterable[str]) -> str:
    """A schedule's parts as stored: known, of its stream, no repeats,
    in ``PARTS`` order. An unknown or other-stream part is refused."""
    wanted = list(parts)
    bad = [p for p in wanted if p not in PARTS or PARTS[p].stream != stream]
    if bad:
        raise AchError("bad_parts", f"Unknown parts for {stream}: {', '.join(bad)}")
    if not wanted:
        raise AchError("no_parts", "Pick at least one figure the pull is made of.")
    return ",".join(p for p in PARTS if p in set(wanted))


# What ``ACHPull.covered_days`` holds.
MAX_DAYS_TEXT = 120


def _day_groups(days: Iterable[date]) -> list[tuple[date, date]]:
    """Days in a row, as (first, last)."""
    out: list[tuple[date, date]] = []
    for d in sorted(days):
        if out and out[-1][1] == d - timedelta(days=1):
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def _iso_days(days: Iterable[date]) -> str:
    """The days as stored: one by one, or as ``first..last`` when a
    pull took so many that they do not fit."""
    days = list(days)
    text = ",".join(d.isoformat() for d in days)
    if len(text) <= MAX_DAYS_TEXT:
        return text
    return ",".join(
        a.isoformat() if a == b else f"{a.isoformat()}..{b.isoformat()}"
        for a, b in _day_groups(days))


def parse_days(raw: str | None) -> list[date]:
    out = []
    for s in (raw or "").split(","):
        first, _, last = s.partition("..")
        try:
            a = date.fromisoformat(first)
            b = date.fromisoformat(last or first)
        except ValueError:
            continue
        out += [a + timedelta(days=n) for n in range((b - a).days + 1)]
    return out


def _dates_text(days: list[date]) -> str:
    """A batch's "Transfer dates": every group of days in a row, or
    the first and the last when they do not fit."""
    groups = [f"{a.isoformat()}..{b.isoformat()}" for a, b in _day_groups(days)]
    text = ", ".join(groups)
    return text if len(text) <= 60 else f"{days[0].isoformat()}..{days[-1].isoformat()}"


# ── A schedule's days, with what a person moved ────────────
#
# Every reader asks these, never ``ach_calendar`` with ``pull_days``
# alone: a company that pulled late took other days than its calendar
# says, and the person said which (``ach_days.choose_days``).


def moved_days(sched: ACHSchedule) -> dict[date, date]:
    """Sales day → the run a person says took it."""
    out: dict[date, date] = {}
    for pair in (sched.moved_days or "").split(","):
        day, _, run = pair.partition(":")
        try:
            out[date.fromisoformat(day)] = date.fromisoformat(run)
        except ValueError:
            continue
    return out


def set_moved_days(sched: ACHSchedule, moved: dict[date, date]) -> None:
    """Keep only the days that are not where the calendar puts them."""
    sched.moved_days = ",".join(
        f"{d.isoformat()}:{run.isoformat()}" for d, run in sorted(moved.items())
        if cal.scheduled_pull(sched.pull_days, d) != run) or None


def run_of(sched: ACHSchedule, sales_day: date) -> date | None:
    """The run that takes ``sales_day``."""
    return cal.run_of(sched.pull_days, sales_day, moved_days(sched))


def days_of(sched: ACHSchedule, scheduled_on: date, starts_on: date | None = None) -> list[date]:
    """The sales days a run takes."""
    return cal.covered_days(sched.pull_days, scheduled_on,
                            starts_on or sched.starts_on, moved_days(sched))


def runs_of(sched: ACHSchedule, lo: date, hi: date, starts_on: date | None = None) -> list[date]:
    """The runs from ``lo`` to ``hi`` that take a sales day."""
    return cal.scheduled_pulls(sched.pull_days, starts_on or sched.starts_on, lo, hi,
                               moved_days(sched))


def _rejected(pull: ACHPull | None) -> set[int]:
    if pull is None:
        return set()
    return {int(x) for x in (pull.rejected_bank_ids or "").split(",") if x.isdigit()}


# ── Daily book (read only) ─────────────────────────────────


@dataclass
class DayFigures:
    day: date
    has_book: bool
    parts: dict[str, int] = field(default_factory=dict)

    def total(self, parts: Iterable[str]) -> int:
        return sum(PARTS[p].sign * self.parts.get(p, 0) for p in parts)


class Book:
    """The daily book's Services box, read a range of days at a time:
    every company's figures of those days in three queries, however
    many pulls ask. READ ONLY."""

    def __init__(self, db: Session, store_id: int) -> None:
        self.db, self.store_id = db, store_id
        self._read: set[date] = set()
        self._booked: set[date] = set()
        self._parts: dict[tuple[str, date], dict[str, int]] = {}
        self._charges: dict[str, float] | None = None

    def load(self, lo: date, hi: date) -> None:
        from api.Modules.DailyBook.Models import (
            DailyReport, MoneyServiceSummary, MoneyTransferSummary,
        )
        from api.Modules.Tenancy.Models import Store
        from api.Modules.Transfers.Services.companies import (
            store_money_order_charges,
        )

        days = [lo + timedelta(days=n) for n in range((hi - lo).days + 1)]
        new = {d for d in days if d not in self._read}
        if not new:
            return
        lo, hi = min(new), max(new)
        if self._charges is None:
            self._charges = store_money_order_charges(self.db.get(Store, self.store_id))

        def rows(model: Any) -> list[Any]:
            return [r for r in self.db.query(model).filter(
                model.store_id == self.store_id,
                model.report_date >= lo, model.report_date <= hi,
            ) if r.report_date in new]

        def add(r: Any, key: str, cents: Any) -> None:
            parts = self._parts.setdefault(
                ((r.company or "").strip().lower(), r.report_date), {})
            parts[key] = parts.get(key, 0) + int(cents or 0)

        for (d,) in self.db.query(DailyReport.report_date).filter(
            DailyReport.store_id == self.store_id,
            DailyReport.report_date >= lo, DailyReport.report_date <= hi,
        ):
            self._booked.add(d)
        for r in rows(MoneyTransferSummary):
            add(r, "sends", r.amount_cents)
            add(r, "tax", r.federal_tax_cents)
            add(r, "fees", r.fees_cents)
            add(r, "commission", r.commission_cents)
            add(r, "debit_card", r.debit_card_cents)
            add(r, "payouts", r.payouts_cents)
        for r in rows(MoneyServiceSummary):
            if r.service == "money_order":
                charge = self._charges.get((r.company or "").strip().lower(), 0.0)
                add(r, "mo_amount", r.amount_cents)
                add(r, "mo_fees", r.fees_cents)
                add(r, "mo_charge", round(int(r.item_count or 0) * charge * 100))
            elif r.service in ("bill_payment", "top_up", "recharge"):
                add(r, str(r.service), int(r.amount_cents or 0) + int(r.fees_cents or 0))
        self._read |= new

    def figures(self, company: str, days: list[date]) -> list[DayFigures]:
        """Each of the days' figures for one company."""
        if not days:
            return []
        self.load(min(days), max(days))
        name = (company or "").strip().lower()
        return [DayFigures(day=d, has_book=d in self._booked,
                           parts=dict(self._parts.get((name, d), {}))) for d in days]


def day_figures(
    db: Session, store_id: int, company: str, days: list[date],
) -> list[DayFigures]:
    """Each covered day's figures for one company, straight from the
    daily book's Services box. READ ONLY."""
    return Book(db, store_id).figures(company, days)


def expected_cents(figs: list[DayFigures], parts: list[str]) -> int:
    return sum(f.total(parts) for f in figs)


# ── Bank rows ──────────────────────────────────────────────


PullKey = tuple[str, str, date]          # (company lower, stream, scheduled_on)

# ``ACHPull.batch_origin``: a batch that is a person's.
TYPED = "typed"
TYPED_CLEARED = "typed_cleared"
EDITED = "edited"
TYPED_ORIGINS = (TYPED, TYPED_CLEARED)


# How well a batch's amount says which pull it is.
EXACT, CLOSE, OTHER = 0, 1, 2


def fit(cents: int, expected: int, tolerance: int) -> int:
    """EXACT: within the allowed difference. CLOSE: within a tenth, the
    same money with something missing from the book or the batch. OTHER:
    the amount says nothing (no daily book), or that it is another
    pull."""
    off = abs(cents - expected)
    if expected <= 0:
        return OTHER
    return EXACT if off <= tolerance else CLOSE if off * 10 <= expected else OTHER


# (fit, days off, no book to say, cents off, stream), lowest first.
Score = tuple[int, int, int, int, int]


def says_so(score: Score) -> bool:
    """The amount itself says the batch is that pull."""
    return score[0] != OTHER and not score[2]


class _Fits:
    """Which pull a batch of a company belongs to: the pulls whose bank
    window holds its date, best first. The amount first (``fit``), then
    the nearer day, then the nearer amount. When the nearest pull's
    daily book is not entered yet it ranks with CLOSE: only an exact
    amount beats its nearer day. A batch does not say its
    stream, so it is a money order pull only when the amount says so.
    Pulls from before the calendar's first day are among them: a batch
    typed for one is no pull of the calendar's.

    ``guesses``: the pulls whose bank row is only the matcher's guess
    (``_guesses``). Their batch is no figure to go by, and a typed batch
    that is exactly that pull takes it."""

    def __init__(
        self, db: Session, store_id: int, book: Book | None = None,
        guesses: Iterable[PullKey] = (),
    ) -> None:
        self.db, self.store_id = db, store_id
        self.guesses = frozenset(guesses)
        self.book = book or Book(db, store_id)
        self.scheds: dict[str, list[ACHSchedule]] = {}
        for s in _schedules(db, store_id):
            self.scheds.setdefault((s.company or "").strip().lower(), []).append(s)
        self.pulls = _pulls_by_key(db, store_id)
        self.held = {int(p.batch_id): key for key, p in self.pulls.items() if p.batch_id}
        self._amounts = {
            int(i): int(c or 0) for i, c in
            db.query(ACHBatch.id, ACHBatch.ach_amount_cents)
              .filter(ACHBatch.store_id == store_id, ACHBatch.id.in_(self.held))
        } if self.held else {}

    def has_own(self, key: PullKey, score: Score | None = None) -> bool:
        if score is not None and key in self.guesses and score[0] == EXACT:
            return False
        pull = self.pulls.get(key)
        return pull is not None and bool(pull.batch_id or pull.bank_transaction_id)

    def _expects(self, s: ACHSchedule, key: PullKey, starts_on: date) -> int:
        """The batch the pull already has, else what the book says."""
        pull = self.pulls.get(key)
        if pull is not None and pull.batch_id and key not in self.guesses:
            return self._amounts.get(int(pull.batch_id), int(pull.expected_cents or 0))
        days = days_of(s, key[2], starts_on)
        return expected_cents(self.book.figures(s.company, days), parse_parts(s.parts))

    def best(self, company: str, day: date, cents: int) -> list[tuple[Score, PullKey]]:
        name = (company or "").strip().lower()
        near = timedelta(days=10)       # a weekend and holidays either side
        out: list[tuple[Score, PullKey]] = []
        for s in self.scheds.get(name, []):
            real = set(runs_of(s, day - near, day + near))
            for p in runs_of(s, day - near, day + near, date.min):
                bank_day, first, last = cal.bank_window(p)
                if not first <= day <= last:
                    continue
                key = (name, s.stream, p)
                expected = self._expects(s, key, s.starts_on if p in real else date.min)
                how = fit(cents, expected, int(s.tolerance_cents or 0))
                if s.stream != TRANSFERS and how == OTHER:
                    continue
                # With no book, the bigger batch is the pull and a small
                # one beside it is something else.
                unknown = expected <= 0
                out.append(((how, abs((bank_day - day).days),
                             int(unknown), -cents if unknown else abs(cents - expected),
                             0 if s.stream == TRANSFERS else 1), key))
        nearest = min((score[1] for score, _key in out), default=0)
        return sorted(
            ((CLOSE, *score[1:]) if score[2] and score[1] == nearest else score, key)
            for score, key in out)


def _as_good(score: Score, best: Score) -> bool:
    """Two pulls a holiday put on one bank day, no book to tell them
    apart: two batches are one each."""
    return score[0] != OTHER and score[:3] == best[:3]


@dataclass
class TypedBatches:
    # The pull each one covers, one batch for one pull.
    covers: dict[PullKey, ACHBatch] = field(default_factory=dict)
    # Those that cover none: a second pull the same day, one from
    # before the calendar.
    alone: list[ACHBatch] = field(default_factory=list)


def typed_for(
    db: Session, store_id: int, lo: date, hi: date,
    *, fits: _Fits | None = None, leave_out: int | None = None,
) -> TypedBatches:
    """The batches a person typed around ``lo``..``hi`` and the pulls
    they cover. A batch whose own pull is taken covers another only when
    its amount says it is that one."""
    fits = fits or _Fits(db, store_id)
    found = TypedBatches()
    if not fits.scheds:
        return found
    near = timedelta(days=20)           # neighbours that share a window
    rows = [
        b for b in
        db.query(ACHBatch)
          .filter(ACHBatch.store_id == store_id,
                  func.lower(ACHBatch.company).in_(fits.scheds),
                  ACHBatch.ach_date >= lo - near, ACHBatch.ach_date <= hi + near)
          .order_by(ACHBatch.ach_date, ACHBatch.id)
        if int(b.id) not in fits.held and int(b.id) != leave_out
    ]
    if not rows:
        return found
    fits.book.load(rows[0].ach_date - near, rows[-1].ach_date + near)
    pairs = []
    for b in rows:
        best = fits.best(b.company, b.ach_date, int(b.ach_amount_cents or 0))
        if best and not fits.has_own(best[0][1], best[0][0]):
            pairs += [(score, b.ach_date, int(b.id), key, b)
                      for n, (score, key) in enumerate(best)
                      if not fits.has_own(key, score)
                      and (n == 0 or says_so(score) or _as_good(score, best[0][0]))]
    used: set[int] = set()
    for _score, _day, bid, key, b in sorted(pairs, key=lambda p: p[:4]):
        if key not in found.covers and bid not in used:
            found.covers[key] = b
            used.add(bid)
    found.alone = [b for b in rows if int(b.id) not in used]
    return found


def typed_batches(
    db: Session, store_id: int, lo: date, hi: date, *, book: Book | None = None,
) -> dict[PullKey, ACHBatch]:
    """The pulls from ``lo`` to ``hi`` a person typed a batch for."""
    return typed_for(db, store_id, lo, hi, fits=_Fits(db, store_id, book)).covers


def batch_already_there(
    db: Session, store_id: int, company: str, day: date, cents: int,
    *, leave_out: int | None = None,
) -> ACHBatch | None:
    """The batch the pull already has that this one would count again,
    or None. ``leave_out``: the batch being changed; one a pull holds
    stays that pull's while its date and company do."""
    fits = _Fits(db, store_id)
    best = fits.best(company, day, cents)
    if not best:
        return None
    score, key = best[0]
    if leave_out is not None and leave_out in fits.held:
        was = db.query(ACHBatch).filter_by(id=leave_out, store_id=store_id).first()
        if key == fits.held[leave_out] or was is None or (
            (was.ach_date, (was.company or "").strip().lower())
            == (day, (company or "").strip().lower())
        ):
            return None
    covers = typed_for(db, store_id, day, day, fits=fits, leave_out=leave_out).covers
    if any(_as_good(s, score) and k not in covers and not fits.has_own(k) for s, k in best):
        return None
    pull = fits.pulls.get(key)
    if pull is not None and pull.batch_id:
        return db.query(ACHBatch).filter_by(id=pull.batch_id, store_id=store_id).first()
    other = covers.get(key)
    if other is None:
        return None
    # A batch that says nothing about the pull's amount does not stand
    # in the way of the one that does.
    its = dict((k, v) for v, k in fits.best(
        other.company, other.ach_date, int(other.ach_amount_cents or 0)))[key]
    return None if says_so(score) and its[0] == OTHER else other


def batch_was_edited(db: Session, batch: ACHBatch) -> None:
    """A person changed a batch DineroBook made: it is theirs now, so
    no later match rewrites or deletes it."""
    pull = db.query(ACHPull).filter_by(store_id=batch.store_id, batch_id=batch.id).first()
    if pull is not None and not pull.batch_origin:
        pull.batch_origin = EDITED
        db.flush()


def _taken_bank_ids(db: Session, store_id: int) -> set[int]:
    return {
        int(t) for (t,) in
        db.query(ACHPull.bank_transaction_id)
          .filter(ACHPull.store_id == store_id,
                  ACHPull.bank_transaction_id.isnot(None))
    }


def candidates(
    db: Session, sched: ACHSchedule, first: date, last: date,
    *, exclude: set[int], words: bool = True,
) -> list:
    """Bank debits that could be this company's pull: on the store's
    accounts, posted ``first``..``last``, not dismissed or void, with
    no daily book line and either untagged or tagged "MT ACH" for this
    company, carrying the company's bank words (``words=False`` drops
    that test, for a person picking a row by hand)."""
    from api.Modules.BankSync.Models import BankTransaction

    tag = ach_tag_for(sched.company)
    rows = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.store_id == sched.store_id,
              BankTransaction.amount_cents < 0,
              BankTransaction.posted_at >= datetime.combine(first, datetime.min.time()),
              BankTransaction.posted_at <= datetime.combine(last, datetime.max.time()),
              BankTransaction.dismissed_at.is_(None),
              or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
              BankTransaction.daily_line_item_id.is_(None),
              or_(BankTransaction.category_slug.is_(None),
                  BankTransaction.category_slug == "",
                  BankTransaction.category_slug == tag),
          )
          .order_by(BankTransaction.posted_at, BankTransaction.id)
          .all()
    )
    return [
        r for r in rows
        if int(r.id) not in exclude
        and (not words or (r.category_slug or "") == tag
             or has_bank_words(sched, r.description))
    ]


# Words every ACH line carries, never a company's own name: learning
# one of them would make every debit look like the company's.
_NOT_A_NAME = frozenset({
    "ach", "debit", "credit", "web", "ccd", "ppd", "ctx", "tel", "orig",
    "name", "co", "id", "inc", "llc", "corp", "company", "payment", "pmt",
    "transfer", "xfer", "electronic", "withdrawal", "entry", "descr",
    "sec", "ind", "trace", "settlement", "sett", "pos", "online", "bank",
    "from", "the", "and", "for", "acct", "account", "funds", "check",
})


def bank_words(sched: ACHSchedule) -> list[str]:
    """The words that mark this company's debit, lowercased: the
    schedule's comma-separated list, or the company's name."""
    words = [w.strip().lower() for w in (sched.bank_words or "").split(",")]
    words = [w for w in words if w]
    return words or [(sched.company or "").strip().lower()]


def has_bank_words(sched: ACHSchedule, description: str | None) -> bool:
    text = (description or "").lower()
    return any(w and w in text for w in bank_words(sched))


def learned_word(description: str | None) -> str:
    """The word to remember from a bank line a person said is the
    pull: its first word of letters only, at least 4 long, that is
    not ACH boilerplate. Empty when there is none."""
    import re

    for token in re.split(r"[^A-Za-z0-9]+", description or ""):
        if len(token) >= 4 and token.isalpha() and token.lower() not in _NOT_A_NAME:
            return token.upper()
    return ""


def _learn_words(sched: ACHSchedule, description: str | None) -> str:
    """Add the bank's wording to the schedule when the row a person
    accepted does not carry any of its words. Returns the word added,
    or "" (already known, nothing usable, or no room left)."""
    if has_bank_words(sched, description):
        return ""
    word = learned_word(description)
    if not word:
        return ""
    current = [w.strip() for w in (sched.bank_words or "").split(",") if w.strip()]
    if not current:
        current = [(sched.company or "").strip().upper()]
    joined = ", ".join([*current, word])
    if len(joined) > 60:
        return ""
    sched.bank_words = joined
    return word


# ── Writing a pull ─────────────────────────────────────────


def _unique_ref(db: Session, store_id: int, base: str) -> str:
    ref, n = base[:60], 2
    while db.query(ACHBatch.id).filter_by(store_id=store_id, batch_ref=ref).first():
        ref = f"{base[:56]}-{n}"
        n += 1
    return ref


def _ensure_batch(db: Session, pull: ACHPull, txn, *, cleared: bool) -> ACHBatch:
    from api.Modules.BankSync.Services.categorize import bank_date_for

    batch = (
        db.query(ACHBatch).filter_by(id=pull.batch_id, store_id=pull.store_id).first()
        if pull.batch_id else None
    )
    if batch is not None and pull.batch_origin:
        # A person's: only the bank row that clears it is said on it.
        if cleared and not batch.reconciled:
            batch.status, batch.reconciled = "Cleared", True
            if pull.batch_origin == TYPED:
                pull.batch_origin = TYPED_CLEARED
            db.flush()
        return batch
    if batch is None:
        pull.batch_origin = None
        suffix = "-MO" if pull.stream == MONEY_ORDERS else ""
        base = (f"ACH-{(pull.company or '').upper().replace(' ', '')[:30]}"
                f"-{pull.scheduled_on:%Y%m%d}{suffix}")
        batch = ACHBatch(
            store_id=pull.store_id, company=(pull.company or "")[:30],
            batch_ref=_unique_ref(db, int(pull.store_id), base),
        )
        db.add(batch)
    days = parse_days(pull.covered_days)
    batch.ach_date = bank_date_for(txn)
    batch.ach_amount_cents = abs(int(txn.amount_cents or 0))
    batch.transfer_dates = _dates_text(days) if days else ""
    batch.status = "Cleared" if cleared else "Pending"
    batch.reconciled = cleared
    db.flush()
    pull.batch_id = batch.id
    return batch


def _tag(db: Session, pull: ACHPull, txn) -> None:
    """Put "MT ACH: <company>" on the bank row (a tag that books
    nothing). A row already carrying it is left as it is."""
    from api.Modules.BankSync.Services.categorize import categorize_transaction

    tag = ach_tag_for(pull.company)
    if (txn.category_slug or "") == tag:
        return
    categorize_transaction(db, txn, tag, post_to_daily=False, match=False)
    pull.bank_tag_set = True


def _pull_row(
    db: Session, sched: ACHSchedule, scheduled_on: date,
    existing: ACHPull | None,
) -> ACHPull:
    if existing is not None:
        return existing
    pull = ACHPull(
        store_id=sched.store_id, company=sched.company, stream=sched.stream,
        scheduled_on=scheduled_on, covered_days="", expected_cents=0,
        bank_tag_set=False, state=REVIEW, method="auto", note="",
        rejected_bank_ids="",
    )
    db.add(pull)
    return pull


def _link(
    db: Session, sched: ACHSchedule, scheduled_on: date, days: list[date],
    expected: int, txn, *, existing: ACHPull | None, state: str,
    method: str, user_id: int | None = None, note: str = "",
    typed: ACHBatch | None = None,
) -> ACHPull:
    """``typed``: the batch a person typed for this pull. The bank row
    is put on it, and no second batch is made."""
    pull = _pull_row(db, sched, scheduled_on, existing)
    if typed is not None and not pull.batch_id:
        pull.batch_id, pull.batch_origin = typed.id, TYPED
    pull.covered_days = _iso_days(days)
    pull.expected_cents = expected
    pull.bank_transaction_id = int(txn.id)
    pull.state = state
    pull.method = method
    pull.note = note[:255]
    pull.matched_at = utc_now()
    pull.matched_by = user_id
    done = state in (RECONCILED, ACCEPTED)
    if done:
        _tag(db, pull, txn)
    _ensure_batch(db, pull, txn, cleared=done)
    db.flush()
    return pull


# ── The matcher ────────────────────────────────────────────


@dataclass
class RunResult:
    reconciled: int = 0
    review: int = 0


@dataclass
class _Todo:
    sched: ACHSchedule
    scheduled_on: date
    days: list[date]
    expected: int
    first: date
    last: date
    existing: ACHPull | None
    # The batch a person typed for it.
    typed: ACHBatch | None = None

    @property
    def key(self) -> PullKey:
        return (self.sched.company or "").lower(), self.sched.stream, self.scheduled_on

    @property
    def typed_cents(self) -> int:
        return 0 if self.typed is None else int(self.typed.ach_amount_cents or 0)

    @property
    def on_typed(self) -> bool:
        """The typed batch is this pull's money, so the bank row wanted
        is the one for its amount, to the cent. One far from the daily
        book's figure may be something else: it is never matched by
        itself, and the row the book gives is the pull."""
        return self.typed is not None and (self.expected <= 0 or fit(
            self.typed_cents, self.expected, int(self.sched.tolerance_cents or 0),
        ) != OTHER)

    @property
    def wanted(self) -> int:
        return self.typed_cents if self.on_typed else self.expected

    def exact(self, rows: list[Any], tolerance: int | None = None) -> list[Any]:
        """The rows that are exactly this pull. None when one row is the
        typed amount and another what the book gives: a person says."""
        def of(cents: int, tol: int) -> list[Any]:
            return [r for r in rows if abs(abs(int(r.amount_cents)) - cents) <= tol]

        tol = int(self.sched.tolerance_cents or 0) if tolerance is None else tolerance
        booked = of(self.expected, tol) if self.expected > 0 else []
        if not self.on_typed:
            return booked
        typed = of(self.typed_cents, 0)
        return typed if all(r in typed for r in booked) else []

    @property
    def batch(self) -> ACHBatch | None:
        """The typed batch the bank row goes on."""
        return self.typed if self.on_typed else None


def _schedules(db: Session, store_id: int, *, active_only: bool = True) -> list[ACHSchedule]:
    q = db.query(ACHSchedule).filter(ACHSchedule.store_id == store_id)
    if active_only:
        q = q.filter(ACHSchedule.active.is_(True))
    return q.order_by(ACHSchedule.company, ACHSchedule.stream).all()


def _pulls_by_key(db: Session, store_id: int) -> dict[PullKey, ACHPull]:
    return {
        ((p.company or "").lower(), p.stream, p.scheduled_on): p
        for p in db.query(ACHPull).filter(ACHPull.store_id == store_id)
    }


def _guesses(db: Session, pulls: dict[PullKey, ACHPull]) -> dict[PullKey, ACHPull]:
    """The pulls that are only the matcher's guess: it put the nearest
    bank row it saw on them, or found several, and nobody has answered.
    A person's pick, their "no" with no row since, and a batch they
    typed, changed, gave a status or put sends on are answers."""
    from api.Modules.Transfers.Models import Transfer

    found = {
        key: p for key, p in pulls.items()
        if p.state == REVIEW and not p.batch_origin and p.method != "confirmed"
    }
    ids = {int(p.batch_id) for p in found.values() if p.batch_id}
    if not ids:
        return found
    batches = {int(b.id): b for b in db.query(ACHBatch).filter(ACHBatch.id.in_(ids))}
    with_sends = {
        (int(s), ref) for s, ref in
        db.query(Transfer.store_id, Transfer.batch_id)
          .filter(Transfer.store_id.in_({int(b.store_id) for b in batches.values()}),
                  Transfer.batch_id.in_({b.batch_ref for b in batches.values()}))
          .distinct()
    }

    def answered(p: ACHPull) -> bool:
        b = batches.get(int(p.batch_id)) if p.batch_id else None
        return b is not None and (
            bool(b.reconciled) or (b.status or "Pending") != "Pending"
            or (int(b.store_id), b.batch_ref) in with_sends)

    return {key: p for key, p in found.items() if not answered(p)}


def _let_go(db: Session, pull: ACHPull) -> None:
    """A guess no longer stands: its row and batch come off. A pull a
    person said "not this row" on keeps that answer."""
    _release(db, pull)
    if _rejected(pull):
        pull.method = "confirmed"
    else:
        db.delete(pull)


def run_store(
    db: Session, store_id: int, today: date | None = None,
    *, ruled: Callable[[Any], bool] | None = None,
) -> RunResult:
    """Match every due pull of the store against the bank feed.
    Exact matches first, across every company and stream, so a row
    that is exactly one pull is never offered as another's near miss.
    Idempotent; a reconciled or accepted pull is never touched again.
    A guess (``_guesses``) is worked out afresh every time, so the bank
    row that is exactly the pull wins also when it comes days after a
    wrong one. It keeps its batch while it has a bank row.
    Caller commits.

    ``ruled`` (the one reconcile engine, BankSync ``engine.py``, which
    runs this before the bank rules) says a store or built-in rule
    would tag the row: such a row is never taken on amount alone, so
    rent of the same amount stays rent."""
    result = RunResult()
    if not enabled(db, store_id):
        return result

    def in_review() -> dict[PullKey, int | None]:
        # Not a person's "no" with no row since: nothing new to ask.
        return {key: p.bank_transaction_id
                for key, p in _pulls_by_key(db, store_id).items()
                if p.state == REVIEW and (p.bank_transaction_id or p.method != "confirmed")}

    before = in_review()
    today = today or store_local_today(db, store_id)
    # A guess let go frees its pull for a batch a person typed, so the
    # rest is looked at once more: one run settles everything.
    for _ in range(5):
        reconciled, let_go = _one_pass(db, store_id, today, ruled)
        result.reconciled += reconciled
        if not let_go:
            break
    result.review = sum(
        1 for key, row in in_review().items() if key not in before or before[key] != row)
    return result


def _one_pass(
    db: Session, store_id: int, today: date, ruled: Callable[[Any], bool] | None,
) -> tuple[int, int]:
    """How many pulls found their bank row, and how many guesses were
    let go."""
    reconciled = 0

    def ours(c: Any) -> bool:
        """No bank rule would tag the row as something else."""
        return ruled is None or bool(c.category_slug) or not ruled(c)

    book = Book(db, store_id)
    book.load(today - timedelta(days=LOOKBACK_DAYS + 10), today + timedelta(days=1))
    # Dynamic (owner, 2026-12-15): an automatic match the daily book
    # or the schedule no longer gives is let go and matched afresh.
    for s in _schedules(db, store_id):
        replan(db, s, ((s.company or "").lower(), s.stream), today=today, book=book)
    existing = _pulls_by_key(db, store_id)
    due: list[_Todo] = []
    guesses = _guesses(db, existing)
    for s in _schedules(db, store_id):
        parts = parse_parts(s.parts)
        lo = max(s.starts_on, today - timedelta(days=LOOKBACK_DAYS))
        for p in runs_of(s, lo, today + timedelta(days=1)):
            _bank_day, first, last = cal.bank_window(p)
            if first > today:
                continue
            key = ((s.company or "").lower(), s.stream, p)
            pull = existing.get(key)
            if pull is not None and pull.bank_transaction_id is not None and key not in guesses:
                continue
            days = days_of(s, p)
            expected = expected_cents(book.figures(s.company, days), parts)
            due.append(_Todo(s, p, days, expected, first, last, pull))
    in_reach = {t.key for t in due}
    guesses = {key: g for key, g in guesses.items() if key in in_reach}
    own_row = {key: g.bank_transaction_id for key, g in guesses.items()}
    taken = _taken_bank_ids(db, store_id) - {int(i) for i in own_row.values() if i}
    typed = typed_for(db, store_id, today - timedelta(days=LOOKBACK_DAYS), today,
                      fits=_Fits(db, store_id, book, guesses))
    for t in due:
        t.typed = typed.covers.get(t.key)
    todo = [t for t in due if t.wanted > 0]

    def link(t: _Todo, txn: Any, state: str, method: str = "auto") -> None:
        """The same guess again is left as it is."""
        taken.add(int(txn.id))
        batch = t.batch if state == RECONCILED else None
        guess = guesses.pop(t.key, None)
        if state == REVIEW and own_row.get(t.key) == int(txn.id):
            return
        if guess is not None and batch is not None:
            _release(db, guess)     # ours goes, theirs is the batch
        _link(db, t.sched, t.scheduled_on, t.days, t.expected, txn,
              existing=t.existing, state=state, method=method, typed=batch)

    left = [(t, candidates(db, t.sched, t.first, t.last,
                           exclude=taken | _rejected(t.existing))) for t in todo]
    found = True
    while found:        # a row one pull takes can leave another with one
        found, still = False, []
        for t, rows in left:
            rows = [c for c in rows if int(c.id) not in taken]
            exact = t.exact(rows)
            if len(exact) > 1:      # a rule's row is not the one of several
                exact = [c for c in exact if ours(c)]
            if len(exact) == 1:
                link(t, exact[0], RECONCILED)
                reconciled += 1
                found = True
            else:
                still.append((t, rows))
        left = still

    typed_left = [t for t, _rows in left if t.typed is not None]

    def anothers(c: Any, t: _Todo) -> bool:
        """The row is nearer to a typed pull still without its row, or
        is a typed batch's that covers no pull: a near miss taken here
        would count that money twice."""
        cents, day = abs(int(c.amount_cents)), c.posted_at.date()
        name = (t.sched.company or "").strip().lower()
        return any(
            o.first <= day <= o.last and (o.sched.company or "").strip().lower() == name
            and min(abs(cents - o.typed_cents), abs(cents - o.expected))
            < abs(cents - t.expected)
            for o in typed_left
        ) or any(
            int(b.ach_amount_cents or 0) == cents and abs((b.ach_date - day).days) <= 4
            and (b.company or "").strip().lower() == name
            for b in typed.alone
        )

    near: list[tuple[_Todo, list[Any]]] = []
    for t, rows in left:
        exact = [c for c in t.exact(rows) if ours(c)]
        if t.typed is None and len(exact) > 1:
            # Several rows are exactly this pull: a person picks, and
            # they are no near miss of another pull.
            taken |= {int(c.id) for c in exact}
            guess = guesses.pop(t.key, None)
            if guess is not None and guess.bank_transaction_id is None:
                continue        # already said
            if guess is not None:
                _release(db, guess)
            pull = _pull_row(db, t.sched, t.scheduled_on, t.existing)
            pull.covered_days = _iso_days(t.days)
            pull.expected_cents = t.expected
            pull.state = REVIEW
            continue
        near.append((t, [
            c for c in rows
            # The nearest row is a guess: one a rule would tag is the rule's.
            if t.typed is not None or (ours(c) and not anothers(c, t))]))

    # The nearest pair first, across every pull, so a row stays with the
    # pull it is nearest to. Equally near: the row the pull has already.
    pairs = sorted(
        ((abs(abs(int(c.amount_cents)) - t.expected), own_row.get(t.key) != int(c.id), n, m)
         for n, (t, cands) in enumerate(near) if t.typed is None
         for m, c in enumerate(cands)))
    done: set[int] = set()
    for _off, _other, n, m in pairs:
        t, cands = near[n]
        if n not in done and int(cands[m].id) not in taken:
            done.add(n)
            link(t, cands[m], REVIEW)
    # A typed batch stands; its row is a person's to pick.
    unseen = [t for n, (t, cands) in enumerate(near)
              if n not in done and all(int(c.id) in taken for c in cands)]

    # No row carries the company's words (the bank calls it something
    # else, "ACH/Viamericas - ePay" for "ViaAmerica"): one untagged
    # debit in the window for exactly the expected amount, to the
    # cent, is the pull. Two such rows, or none, wait for a person,
    # who picks one by hand and so teaches the schedule the word.
    others = _other_names(db, store_id)
    for t in unseen:
        mine = (t.sched.company or "").strip().lower()
        same = t.exact([c for c in candidates(db, t.sched, t.first, t.last,
                                              exclude=taken | _rejected(t.existing),
                                              words=False)
                        if not _names_another(c.description, others, mine)
                        and not (ruled is not None and ruled(c))], tolerance=0)
        if len(same) == 1:
            link(t, same[0], RECONCILED, "amount")
            reconciled += 1
    for guess in guesses.values():
        _let_go(db, guess)
    db.flush()
    return reconciled, len(guesses)


def _other_names(db: Session, store_id: int) -> dict[str, set[str]]:
    """Each company's words (its schedules' bank words and its name),
    keyed by the lowercased company: a debit that names one company
    is never matched to another by amount alone."""
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Services.companies import store_mt_company_roster

    out: dict[str, set[str]] = {}
    for name, _on in store_mt_company_roster(db.get(Store, store_id)):
        out.setdefault(name.strip().lower(), set()).add(name.strip().lower())
    for s in _schedules(db, store_id, active_only=False):
        out.setdefault((s.company or "").strip().lower(), set()).update(bank_words(s))
    return out


def _names_another(description: str | None, others: dict[str, set[str]], mine: str) -> bool:
    text = (description or "").lower()
    return any(w and w in text for co, words in others.items() if co != mine for w in words)


def run_after_sync(db: Session, store_id: int) -> None:
    """The bank sync's hook: match when the store has the switch on.
    A fault never fails the sync (the caller rolls back and logs)."""
    if enabled(db, store_id) and db.query(ACHSchedule.id).filter_by(store_id=store_id).first():
        run_store(db, store_id)


# ── Reading: the pulls list, one pull, one day ─────────────


@dataclass
class PullView:
    schedule_id: int
    company: str
    stream: str
    scheduled_on: date
    bank_day: date
    days: list[date]
    expected_cents: int
    status: str
    pull: ACHPull | None = None
    bank_amount_cents: int | None = None
    bank_date: date | None = None
    bank_description: str = ""
    figures: list[DayFigures] = field(default_factory=list)

    @property
    def difference_cents(self) -> int | None:
        if self.bank_amount_cents is None:
            return None
        return self.bank_amount_cents - self.expected_cents


def _view(
    db: Session, sched: ACHSchedule, scheduled_on: date, today: date,
    pull: ACHPull | None, *, txns: dict[int, object] | None = None,
    typed: ACHBatch | None = None, book: Book | None = None,
) -> PullView | None:
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.categorize import bank_date_for

    days = (parse_days(pull.covered_days) if pull is not None and pull.covered_days
            else days_of(sched, scheduled_on))
    figs = (book or Book(db, int(sched.store_id))).figures(sched.company, days)
    expected = expected_cents(figs, parse_parts(sched.parts))
    bank_day, _first, last = cal.bank_window(scheduled_on)
    waits = pull is None or (pull.state == REVIEW and not pull.bank_transaction_id)
    view = PullView(
        schedule_id=int(sched.id), company=sched.company, stream=sched.stream,
        scheduled_on=scheduled_on, bank_day=bank_day, days=days,
        expected_cents=expected, status=WAITING, pull=pull, figures=figs,
    )
    txn = None
    if pull is not None and pull.bank_transaction_id:
        txn = (txns or {}).get(int(pull.bank_transaction_id)) or db.get(
            BankTransaction, int(pull.bank_transaction_id))
    if txn is not None:
        view.bank_amount_cents = abs(int(txn.amount_cents or 0))  # type: ignore[attr-defined]
        view.bank_date = bank_date_for(txn)  # type: ignore[arg-type]
        view.bank_description = str(txn.description or "")  # type: ignore[attr-defined]
    if pull is not None and not (waits and typed is not None):
        # On a batch a person typed, their amount is the one that counts.
        if (pull.state in (RECONCILED, ACCEPTED)
                and pull.batch_origin not in TYPED_ORIGINS
                and expected != int(pull.expected_cents or 0)):
            view.status = CHANGED
        else:
            view.status = pull.state
        return view
    if typed is None and expected <= 0:
        return None
    if typed is not None:
        view.status = BY_HAND
        view.bank_amount_cents = int(typed.ach_amount_cents or 0)
        view.bank_date = typed.ach_date
        view.bank_description = str(typed.batch_ref or "")
        return view
    view.status = NOT_SEEN if today > last else WAITING
    return view


# Why a pull is not reconciled, for the pull popup: the store reads
# it and fixes it there, never asking us.
REASON_NOT_DUE = "not_due"          # the bank's window is still open
REASON_NO_BOOK = "no_book"          # a covered sales day has no daily book
REASON_NO_WORDS = "no_words"        # no debit carries the bank words
REASON_AMOUNT_OFF = "amount_off"    # the debit found differs from the book
REASON_TWO_ROWS = "two_rows"        # several debits are exactly the pull
REASON_CHANGED = "changed"          # the book changed after reconciling
REASON_BY_HAND = "by_hand"          # a typed batch already covers it


def explain(view: PullView) -> str:
    """The one reason that best tells a person what to do next, or ""
    when the pull is reconciled or accepted."""
    if view.status in (RECONCILED, ACCEPTED):
        return ""
    if view.status == BY_HAND:
        return REASON_BY_HAND
    if view.status == CHANGED:
        return REASON_CHANGED
    if any(not f.has_book for f in view.figures):
        return REASON_NO_BOOK
    if view.status == WAITING:
        return REASON_NOT_DUE
    if view.status == REVIEW:
        has_row = view.pull is not None and view.pull.bank_transaction_id
        return REASON_AMOUNT_OFF if has_row else REASON_TWO_ROWS
    return REASON_NO_WORDS


def list_pulls(db: Session, store_id: int, today: date | None = None) -> list[PullView]:
    """The Expected pulls list: every scheduled pull from
    ``LIST_BACK_DAYS`` ago to ``LIST_AHEAD_DAYS`` ahead, plus any older
    pull still waiting for a person; newest first."""
    from api.Modules.BankSync.Models import BankTransaction

    today = today or store_local_today(db, store_id)
    pulls = _pulls_by_key(db, store_id)
    ids = [int(p.bank_transaction_id) for p in pulls.values() if p.bank_transaction_id]
    txns = {int(t.id): t for t in db.query(BankTransaction).filter(
        BankTransaction.id.in_(ids))} if ids else {}
    out: list[PullView] = []
    lo, hi = today - timedelta(days=LIST_BACK_DAYS), today + timedelta(days=LIST_AHEAD_DAYS)
    book = Book(db, store_id)
    book.load(lo - timedelta(days=10), hi)
    typed = typed_batches(db, store_id, lo, hi, book=book)
    for s in _schedules(db, store_id, active_only=False):
        key_base = (s.company or "").lower()
        dates = set(runs_of(s, lo, hi)) if s.active else set()
        dates |= {d for (c, st, d), p in pulls.items()
                  if c == key_base and st == s.stream
                  and (d >= lo or p.state == REVIEW)}
        for d in dates:
            key = (key_base, s.stream, d)
            v = _view(db, s, d, today, pulls.get(key), txns=txns, typed=typed.get(key), book=book)
            if v is not None:
                out.append(v)
    out.sort(key=lambda v: (v.scheduled_on, v.company, v.stream), reverse=True)
    return out


def needs_person(views: Iterable[PullView]) -> list[PullView]:
    return [v for v in views if v.status in (REVIEW, NOT_SEEN, CHANGED)]


def find_schedule(db: Session, store_id: int, schedule_id: int) -> ACHSchedule:
    s = db.query(ACHSchedule).filter_by(id=schedule_id, store_id=store_id).first()
    if s is None:
        raise AchError("not_found", "ACH schedule not found")
    return s


def _check_scheduled(sched: ACHSchedule, scheduled_on: date) -> list[date]:
    days = days_of(sched, scheduled_on)
    if not days:
        raise AchError("not_scheduled", "The company does not pull on that day.")
    return days


def pull_detail(
    db: Session, store_id: int, schedule_id: int, scheduled_on: date,
    today: date | None = None,
) -> tuple[PullView, list]:
    """One pull with its per-day figures, and the bank rows a person
    may pick for it (the company's debits from three days before to a
    week after its bank day, any description, not taken)."""
    sched = find_schedule(db, store_id, schedule_id)
    today = today or store_local_today(db, store_id)
    key = ((sched.company or "").lower(), sched.stream, scheduled_on)
    pull = _pulls_by_key(db, store_id).get(key)
    if pull is None:
        _check_scheduled(sched, scheduled_on)
    view = _view(db, sched, scheduled_on, today, pull,
                 typed=typed_batches(db, store_id, scheduled_on, scheduled_on).get(key))
    if view is None:
        bank_day, _f, _l = cal.bank_window(scheduled_on)
        days = days_of(sched, scheduled_on)
        view = PullView(
            schedule_id=int(sched.id), company=sched.company, stream=sched.stream,
            scheduled_on=scheduled_on, bank_day=bank_day, days=days,
            expected_cents=0, status=WAITING,
            figures=day_figures(db, store_id, sched.company, days),
        )
    # A row the person unmatched before is still offered here: the
    # "no" only keeps the automatic matcher off it (owner, 2026-12-15:
    # an unmatched row must be pickable again).
    exclude = _taken_bank_ids(db, store_id) - (
        {int(pull.bank_transaction_id)} if pull is not None and pull.bank_transaction_id else set())
    cands = candidates(
        db, sched, view.bank_day - timedelta(days=3), view.bank_day + timedelta(days=7),
        exclude=exclude, words=False,
    )
    cands.sort(key=lambda c: abs(abs(int(c.amount_cents)) - view.expected_cents))
    return view, cands[:20]


def day_states(db: Session, store_id: int, day: date) -> list[PullView]:
    """For the daily book's pill: the pull of each company and stream
    that takes ``day``. Reading only."""
    today = store_local_today(db, store_id)
    pulls = _pulls_by_key(db, store_id)
    book = Book(db, store_id)
    book.load(day - timedelta(days=7), day + timedelta(days=7))
    typed = typed_batches(db, store_id, day, day + timedelta(days=7), book=book)
    out = []
    for s in _schedules(db, store_id, active_only=False):
        if day < s.starts_on:
            continue
        p = run_of(s, day)
        stored = None
        for (c, st, d), row in pulls.items():
            if c == (s.company or "").lower() and st == s.stream and day in parse_days(row.covered_days):
                stored, p = row, d
                break
        if p is None or (stored is None and not s.active):
            continue
        v = _view(db, s, p, today, stored,
                  typed=typed.get(((s.company or "").lower(), s.stream, p)), book=book)
        if v is not None:
            out.append(v)
    return out


# ── A person's actions ─────────────────────────────────────


# ── An accepted difference on the Monthly P&L ──────────────
#
# Owner, 2026-12-15: a company that keeps a $300 bonus off the ACH
# pulls $300 less than the daily book says; accepting that pull must
# put the $300 on the P&L. The person picks the line on Accept: an
# INCOME line when the bank took less, an EXPENSE line when it took
# more (the P&L sums absolutes; the line's bucket gives the sign).
# It counts in the month of the bank row's booking day, as a
# bank-fed figure (BankSync `bank_pl_sums_for_month`) and as its own
# row on the P&L Transactions tab (Monthly `ledger.py`).


def difference_lines(bank_took_less: bool) -> list[tuple[str, str]]:
    """(slug, P&L column) a difference may go on, by direction."""
    from api.Modules.BankSync.Services.categories import BANK_PL_CATEGORIES
    from api.Modules.Monthly.Services.monthly import EXPENSE_FIELDS, INCOME_FIELDS

    bucket = INCOME_FIELDS if bank_took_less else EXPENSE_FIELDS
    return [(slug, col) for slug, col in BANK_PL_CATEGORIES.items() if col in bucket]


SUGGESTED_INCOME_SLUG = "pl_mt_commission_in_bank"

# Reconcile (owner, 2026-12-16): a pull off by a SMALL amount (up to
# the store's "small difference", $5.00 unless set) is accepted in one
# click onto its own P&L line, "ACH differences": income when the bank
# took less, an expense (a negative figure on the line) when it took
# more. It has no stored column; the summary reads it live from the
# bank feed, like over / short (Monthly `INCOME_FIELDS`).
ACH_DIFFERENCES_SLUG = "ach_differences"
ACH_DIFFERENCES_FIELD = "ach_differences"
DEFAULT_SMALL_DIFFERENCE_CENTS = 500


def small_difference_cents(store: Any) -> int:
    """The store's "small difference" for ACH pulls, in cents."""
    v = getattr(store, "ach_small_difference_cents", None)
    return DEFAULT_SMALL_DIFFERENCE_CENTS if v is None else max(int(v), 0)


@dataclass
class PlDifference:
    pull: ACHPull
    txn: object
    field: str
    cents: int


def pl_differences(
    db: Session, store_id: int, year: int, month: int,
    *, by_booking_day: bool = False,
) -> list[PlDifference]:
    """The month's accepted pull differences on a P&L line, in the
    month of their bank row (the same clauses as every bank row)."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.categories import BANK_PL_CATEGORIES
    from api.Modules.BankSync.Services.charges import month_clauses

    rows = (
        db.query(ACHPull, BankTransaction)
          .join(BankTransaction, BankTransaction.id == ACHPull.bank_transaction_id)
          .filter(ACHPull.store_id == store_id,
                  BankTransaction.store_id == store_id,
                  ACHPull.state == ACCEPTED,
                  ACHPull.pl_slug.isnot(None),
                  ACHPull.pl_cents > 0,
                  *month_clauses(year, month, by_booking_day=by_booking_day))
          .order_by(ACHPull.scheduled_on, ACHPull.id)
          .all()
    )
    out: list[PlDifference] = []
    for p, t in rows:
        slug = str(p.pl_slug)
        cents = int(p.pl_cents or 0)
        if slug == ACH_DIFFERENCES_SLUG:
            # Signed: the bank took less than the book (+, the store
            # keeps it) or more (−).
            took_less = abs(int(t.amount_cents or 0)) < int(p.expected_cents or 0)
            out.append(PlDifference(pull=p, txn=t, field=ACH_DIFFERENCES_FIELD,
                                    cents=cents if took_less else -cents))
        elif slug in BANK_PL_CATEGORIES:
            out.append(PlDifference(pull=p, txn=t, field=BANK_PL_CATEGORIES[slug],
                                    cents=cents))
    return out


def accept(
    db: Session, store_id: int, schedule_id: int, scheduled_on: date,
    bank_transaction_id: int, *, note: str, user_id: int | None,
    pl_slug: str = "",
) -> tuple[ACHPull, str]:
    """A person says this bank row IS the pull. Equal within the
    allowed difference → reconciled; otherwise accepted, and a note
    saying why is required. A row without the schedule's bank words
    teaches it the bank's word for the company (returned, "" when
    nothing was learned). Moves no money."""
    from api.Modules.BankSync.Models import BankTransaction

    sched = find_schedule(db, store_id, schedule_id)
    key = ((sched.company or "").lower(), sched.stream, scheduled_on)
    pull = _pulls_by_key(db, store_id).get(key)
    days = parse_days(pull.covered_days) if pull is not None and pull.covered_days else _check_scheduled(sched, scheduled_on)
    expected = expected_cents(day_figures(db, store_id, sched.company, days),
                              parse_parts(sched.parts))
    # A done pull is closed, unless the daily book or the schedule's
    # figures changed since ("changed"): then the person accepts again.
    if (pull is not None and pull.state in (RECONCILED, ACCEPTED)
            and int(pull.expected_cents or 0) == expected):
        raise AchError("already_reconciled", "This pull is already reconciled.")
    txn = db.get(BankTransaction, bank_transaction_id)
    tag = ach_tag_for(sched.company)
    if (
        txn is None or int(txn.store_id) != store_id
        or int(txn.amount_cents or 0) >= 0
        or txn.dismissed_at is not None
        or (txn.status or "") == "void"
        or txn.daily_line_item_id is not None
        or (txn.category_slug or "") not in ("", tag)
    ):
        raise AchError("bad_bank_row", "That bank row cannot be this pull.")
    current = int(pull.bank_transaction_id) if pull is not None and pull.bank_transaction_id else None
    if bank_transaction_id != current and bank_transaction_id in _taken_bank_ids(db, store_id):
        raise AchError("bank_row_taken", "That bank row is already another pull.")
    bank_cents = abs(int(txn.amount_cents))
    diff = abs(bank_cents - expected)
    exact = diff <= int(sched.tolerance_cents or 0)
    # Within the allowed difference there is nothing to book: a
    # picked line is let go (the screen does not know the tolerance).
    pl_slug = "" if exact else (pl_slug or "").strip()
    # A line picked says why on its own (Reconcile's one-click
    # answers); with no line, the person says why in a note.
    if not exact and not note.strip() and not pl_slug:
        raise AchError("note_required", "Say why the amounts differ.")
    if pl_slug == ACH_DIFFERENCES_SLUG:
        from api.Modules.Tenancy.Models import Store
        if diff > small_difference_cents(db.get(Store, store_id)):
            raise AchError("not_small", "This difference is bigger than the store's small difference.")
    elif pl_slug and pl_slug not in dict(difference_lines(bank_cents < expected)):
        raise AchError("bad_pl_line", "That P&L line does not fit this difference.")
    if pull is not None and current is not None and current != bank_transaction_id:
        _release(db, pull)
    # Their batch is this money only when an amount says so: a small one
    # typed beside the pull is not what the bank took.
    typed = typed_batches(db, store_id, scheduled_on, scheduled_on).get(key)
    if typed is not None:
        cents = int(typed.ach_amount_cents or 0)
        if fit(cents, bank_cents, 0) == OTHER and fit(
                cents, expected, int(sched.tolerance_cents or 0)) == OTHER:
            typed = None
    learned = _learn_words(sched, txn.description)
    linked = _link(db, sched, scheduled_on, days, expected, txn, existing=pull,
                   state=RECONCILED if exact else ACCEPTED, method="confirmed",
                   user_id=user_id, note=note.strip(), typed=typed)
    linked.pl_slug = pl_slug or None
    linked.pl_cents = diff if pl_slug else None
    db.flush()
    return linked, learned


def _release(db: Session, pull: ACHPull) -> None:
    """Take the bank row off a pull: DineroBook's own tag comes off,
    the batch it made goes. A person's batch stays (Pending again
    when it was the bank row that cleared it)."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.categorize import uncategorize_transaction

    txn = db.get(BankTransaction, int(pull.bank_transaction_id)) if pull.bank_transaction_id else None
    if (
        txn is not None and pull.bank_tag_set
        and (txn.category_slug or "") == ach_tag_for(pull.company)
        and txn.daily_line_item_id is None and txn.dismissed_at is None
    ):
        uncategorize_transaction(db, txn)
    if pull.batch_id:
        batch = db.query(ACHBatch).filter_by(id=pull.batch_id, store_id=pull.store_id).first()
        if batch is not None and pull.batch_origin is None:
            db.delete(batch)
        elif batch is not None and pull.batch_origin != TYPED:
            batch.status, batch.reconciled = "Pending", False
    pull.batch_id = None
    pull.batch_origin = None
    pull.bank_transaction_id = None
    pull.bank_tag_set = False
    pull.pl_slug = None
    pull.pl_cents = None


def unmatch(
    db: Session, store_id: int, schedule_id: int, scheduled_on: date,
    *, user_id: int | None,
) -> ACHPull:
    """"Not this bank row": unlink it, remember the no, and leave the
    pull for a person. Moves no money."""
    sched = find_schedule(db, store_id, schedule_id)
    pull = _pulls_by_key(db, store_id).get(
        ((sched.company or "").lower(), sched.stream, scheduled_on))
    if pull is None or pull.bank_transaction_id is None:
        raise AchError("not_matched", "This pull has no bank row to unmatch.")
    rejected = _rejected(pull) | {int(pull.bank_transaction_id)}
    _release(db, pull)
    pull.rejected_bank_ids = ",".join(str(i) for i in sorted(rejected))[-255:].lstrip(",")
    pull.state = REVIEW
    pull.method = "confirmed"
    pull.note = ""
    pull.matched_at = utc_now()
    pull.matched_by = user_id
    db.flush()
    return pull


# ── Schedules ──────────────────────────────────────────────


def save_schedule(
    db: Session, store_id: int, *, schedule_id: int | None, company: str,
    stream: str, pull_days: str, bank_words: str, parts: list[str],
    tolerance_cents: int, starts_on: date, active: bool,
) -> ACHSchedule:
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Services.companies import store_mt_company_roster

    if stream not in STREAMS:
        raise AchError("bad_stream", "Unknown stream.")
    if not cal.valid_pull_days(pull_days):
        raise AchError("bad_pull_days", "Pick the bank day for at least one sales day.")
    if tolerance_cents < 0:
        raise AchError("bad_tolerance", "The allowed difference cannot be negative.")
    roster = {n.strip().lower(): n for n, _on in store_mt_company_roster(db.get(Store, store_id))}
    name = roster.get((company or "").strip().lower())
    if name is None:
        raise AchError("unknown_company", "That company is not on the store's list.")
    clean = clean_parts(stream, parts)
    clash = (
        db.query(ACHSchedule)
          .filter(ACHSchedule.store_id == store_id, ACHSchedule.stream == stream)
          .all()
    )
    for c in clash:
        if (c.company or "").lower() == name.lower() and c.id != schedule_id:
            raise AchError("duplicate", "That company already has this ACH schedule.")
    old_key: tuple[str, str] | None = None
    if schedule_id is not None:
        row = find_schedule(db, store_id, schedule_id)
        old_key = ((row.company or "").lower(), row.stream)
    else:
        row = ACHSchedule(store_id=store_id, created_at=utc_now())
        db.add(row)
    if old_key not in (None, (name.lower(), stream)):
        row.moved_days = None       # those were another company's pulls
    row.company = name
    row.stream = stream
    row.pull_days = pull_days
    row.bank_words = (bank_words or "").strip()[:60]
    row.parts = clean
    row.tolerance_cents = int(tolerance_cents)
    row.starts_on = starts_on
    row.active = bool(active)
    row.updated_at = utc_now()
    db.flush()
    if old_key is not None and replan(db, row, old_key) and row.active:
        run_store(db, store_id)   # re-plans the rest too
    return row


def replan(
    db: Session, sched: ACHSchedule, old_key: tuple[str, str],
    *, today: date | None = None, book: Book | None = None,
) -> int:
    """After a schedule is edited, its stored pulls follow it (owner,
    2026-12-15: "everything needs to work together"). A pull whose
    sales days are no longer the calendar's, or one the matcher
    linked by itself whose amount the new figures no longer give, is
    let go (its tag and batch come off, the "no"s are forgotten) and
    worked out again; the caller then runs the matcher. A pull a
    person accepted for the same days stays, showing "changed" when
    its amount moved, and they accept it again. Returns how many
    pulls were let go. Only pulls the matcher still reaches
    (``LOOKBACK_DAYS``) are let go, so an old one is never lost.
    A pull whose batch a person edited keeps it and its bank row, with
    the new days; the matcher finishes one in review once the daily book
    gives its bank row. Never touches the daily book."""
    today = today or store_local_today(db, int(sched.store_id))
    since = today - timedelta(days=LOOKBACK_DAYS)
    keys = {old_key, ((sched.company or "").lower(), sched.stream)}
    parts = parse_parts(sched.parts)
    book = book or Book(db, int(sched.store_id))
    let_go = 0
    for pull in db.query(ACHPull).filter(ACHPull.store_id == sched.store_id).all():
        if ((pull.company or "").lower(), pull.stream) not in keys or pull.scheduled_on < since:
            continue
        days = days_of(sched, pull.scheduled_on)
        stale = (parse_days(pull.covered_days) != days
                 or pull.stream != sched.stream)
        if pull.batch_origin == EDITED and days and pull.stream == sched.stream:
            pull.covered_days = _iso_days(days)
            if pull.state == REVIEW and pull.method != "confirmed":
                _finish_review(db, sched, pull, days,
                               expected_cents(book.figures(sched.company, days), parts))
            continue
        if not stale and pull.method != "confirmed" and not pull.batch_origin:
            now = expected_cents(book.figures(sched.company, days), parts)
            stale = now != int(pull.expected_cents or 0)
        if (not stale and pull.method != "confirmed" and int(pull.expected_cents or 0) <= 0
                and pull.batch_origin in TYPED_ORIGINS and pull.bank_transaction_id):
            # Matched on the typed amount alone, before the daily book
            # was entered: the book may say it was another pull.
            now = expected_cents(book.figures(sched.company, days), parts)
            typed = db.get(ACHBatch, int(pull.batch_id or 0))
            stale = typed is not None and now > 0 and fit(
                int(typed.ach_amount_cents or 0), now, int(sched.tolerance_cents or 0)) == OTHER
        if stale:
            _release(db, pull)
            db.delete(pull)
            let_go += 1
    db.flush()
    return let_go


def _finish_review(
    db: Session, sched: ACHSchedule, pull: ACHPull, days: list[date], expected: int,
) -> None:
    from api.Modules.BankSync.Models import BankTransaction

    txn = db.get(BankTransaction, int(pull.bank_transaction_id)) if pull.bank_transaction_id else None
    if txn is not None and expected > 0 and (
        abs(abs(int(txn.amount_cents or 0)) - expected) <= int(sched.tolerance_cents or 0)
    ):
        _link(db, sched, pull.scheduled_on, days, expected, txn,
              existing=pull, state=RECONCILED, method="auto")


def delete_schedule(db: Session, store_id: int, schedule_id: int) -> ACHSchedule:
    """A schedule with reconciled pulls is switched off, never
    deleted: the pulls and batches it made stay as they are."""
    row = find_schedule(db, store_id, schedule_id)
    has_pulls = any(
        (company or "").lower() == (row.company or "").lower()
        for (company,) in db.query(ACHPull.company).filter(
            ACHPull.store_id == store_id, ACHPull.stream == row.stream,
        )
    )
    if has_pulls:
        raise AchError("in_use", "This schedule has pulls; switch it off instead.")
    db.delete(row)
    db.flush()
    return row
