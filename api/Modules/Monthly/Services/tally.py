"""The month-end tally (owner, 2026-12-23: "a full tally of every cent
out and in at the end of the month which includes bank and cash";
Monthly INVARIANTS "Month-end tally").

Two counts that must agree to the cent:

1. **The money.** What the business holds on the last day less what it
   held the evening before the month: cash, bank, what is on its way
   between the two, what is owed to it, less what belongs to others
   (``places``).
2. **The P&L.** Net profit less what was taken out.

``gap`` is 1 - 2. ``reasons`` name where it comes from, each worked out
from its own rows and never from the gap, so what they do not explain
is said plainly (``unexplained``). A figure that is not known (a bank
with no balance, a company with no ACH calendar) is in ``unknown`` and
the month has no verdict: nothing is guessed, and never a $0.

Read only: nothing here writes the daily book, the bank or the P&L.
Signs: a reason is + when the business holds more than the P&L says.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Monthly.Services.daily_feed import month_bounds

# The first month with a verdict (owner, 2026-12-23): no bank balance
# was saved before it.
FIRST_MONTH = (2027, 1)
# How far back a movement still on its way is looked for.
REACH_DAYS = 90
# Cash and check trips to the bank take a few days, not more.
SLOW_DAYS = 5

CASH_DEPOSITED = "cash_deposited"

# Daily report column -> its entries' kind and the sign its part typed
# without an entry has: nothing can be matched to a bank row there.
_TYPED_COLUMNS: dict[str, tuple[str, int]] = {
    "from_bank": ("from_bank", 1), "checks_deposit": ("check_deposit", -1),
    "checks_held": ("check_hold", -1), "check_purchases": ("check_purchase", 1),
    "check_expense": ("check_expense", 1), "payroll_check": ("payroll_check", 1),
    "other_cash_in": ("other_cash_in", 1), "other_cash_out": ("other_cash_out", -1),
}
# Boxes of the first daily book, retired since: cash in with no company.
_OLD_BOXES = ("bill_payment_charge", "phone_recargas", "boost_mobile", "money_order")


@dataclass
class Place:
    """Where the business's money sits. ``-`` is money of others."""
    key: str
    opening_cents: int
    closing_cents: int


@dataclass
class Reason:
    key: str
    cents: int
    day: date | None = None
    text: str = ""            # a description, a company, a P&L line
    transaction_id: int | None = None


@dataclass
class Unknown:
    key: str                  # no_cash | no_balance | no_calendar | before_calendar
    text: str = ""


@dataclass
class Tally:
    start: date
    as_of: date | None
    final: bool = False       # the whole month is in it
    places: list[Place] = field(default_factory=list)
    net_profit_cents: int = 0
    taken_out_cents: int = 0
    reasons: list[Reason] = field(default_factory=list)
    unknown: list[Unknown] = field(default_factory=list)
    # On its way for longer than it should take: the other side may
    # never have happened. Counted in ``places``, so not in the gap.
    slow: list[Reason] = field(default_factory=list)

    @property
    def opening_cents(self) -> int:
        return sum(p.opening_cents for p in self.places)

    @property
    def closing_cents(self) -> int:
        return sum(p.closing_cents for p in self.places)

    @property
    def gap_cents(self) -> int:
        return (self.closing_cents - self.opening_cents
                - self.net_profit_cents + self.taken_out_cents)

    @property
    def unexplained_cents(self) -> int:
        return self.gap_cents - sum(r.cents for r in self.reasons)

    @property
    def tallies(self) -> bool | None:
        """None while a figure is missing."""
        if self.as_of is None or self.unknown:
            return None
        return self.gap_cents == 0


def _c(value: Any) -> int:
    return int(value or 0)


def _dollars(value: float) -> int:
    return round(float(value or 0) * 100)


def _last_counted(db: Session, store_id: int, start: date, end: date) -> date | None:
    """The last day of the month somebody closed: a month still running
    is tallied up to it."""
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.DailyBook.Services.reports import is_kept_day

    days = db.query(DailyReport).filter(
        DailyReport.store_id == store_id,
        DailyReport.report_date >= start, DailyReport.report_date <= end,
    ).order_by(DailyReport.report_date.desc())
    return next((r.report_date for r in days if is_kept_day(r)), None)


def _opening_cash(db: Session, store_id: int, day: date) -> int | None:
    """The cash the store opens ``day`` with, as the daily book says it."""
    from api.Modules.DailyBook.Services.reports import summarize_report

    s = summarize_report(db, store_id, day)
    return None if s is None else _dollars(s.forward_balance)


class _Month:
    """Everything the tally reads, once."""

    def __init__(self, db: Session, store_id: int, start: date, as_of: date) -> None:
        from api.Modules.BankSync.Models import BankTransaction
        from api.Modules.DailyBook.Models import DailyLineItem, DailyReport
        from api.Modules.Monthly.Services.tally_sides import _bank_days, asks

        self.db, self.store_id = db, store_id
        self.start, self.as_of = start, as_of
        self.end = month_bounds(start.year, start.month)[1]
        self.eve = start - timedelta(days=1)
        self.since = start - timedelta(days=REACH_DAYS)
        self.reports = list(db.query(DailyReport).filter(
            DailyReport.store_id == store_id,
            DailyReport.report_date >= self.since, DailyReport.report_date <= as_of))
        self.entries = list(db.query(DailyLineItem).filter(
            DailyLineItem.store_id == store_id,
            DailyLineItem.report_date >= self.since, DailyLineItem.report_date <= as_of))
        self.rows = [t for t in db.query(BankTransaction).filter(
            BankTransaction.store_id == store_id,
            BankTransaction.posted_at >= datetime.combine(self.since, time.min),
            BankTransaction.posted_at < datetime.combine(as_of + timedelta(days=1), time.min),
        ) if (t.status or "") != "void"]
        self.bank_days = _bank_days(db, store_id, self.since)
        self.asked = {a.transaction_id for a in asks(db, store_id, as_of, since=self.since)}
        self.linked = self._linked()

    def _linked(self) -> dict[int, list[Any]]:
        """bank row -> the daily book entries that are the same money."""
        from api.Modules.BankSync.Models import BankDailyMatch, BankTransaction
        from api.Modules.BankSync.Services.reconcile import MATCHED
        from api.Modules.DailyBook.Models import DailyLineItem

        out: dict[int, list[Any]] = defaultdict(list)
        for x, t in self.db.query(DailyLineItem, BankTransaction.id).join(
            BankTransaction, BankTransaction.daily_line_item_id == DailyLineItem.id,
        ).filter(BankTransaction.store_id == self.store_id,
                 DailyLineItem.report_date >= self.since):
            out[int(t)].append(x)
        for x, t in self.db.query(DailyLineItem, BankDailyMatch.bank_transaction_id).join(
            BankDailyMatch, BankDailyMatch.daily_line_item_id == DailyLineItem.id,
        ).filter(BankDailyMatch.store_id == self.store_id,
                 BankDailyMatch.state == MATCHED,
                 DailyLineItem.report_date >= self.since):
            if all(int(e.id) != int(x.id) for e in out[int(t)]):
                out[int(t)].append(x)
        return {t: xs for t, xs in out.items() if xs}

    def days(self) -> list[Any]:
        """The month's daily book days."""
        return [r for r in self.reports if r.report_date >= self.start]

    def in_month(self) -> list[Any]:
        return [t for t in self.rows if t.posted_at.date() >= self.start]

    def tagged(self, slug: str, day: date) -> int:
        """Unlinked bank rows with a tag, up to a day."""
        return sum(_c(t.amount_cents) for t in self.rows
                   if t.category_slug == slug and t.dismissed_at is None
                   and int(t.id) not in self.linked and t.posted_at.date() <= day)

    def entered(self, kind: str, day: date) -> int:
        return sum(_c(x.amount_cents) for x in self.entries
                   if x.kind == kind and x.report_date <= day)


# ── where the money sits ─────────────────────────────────────


def _bank(m: _Month, unknown: list[Unknown]) -> Place:
    """Each account's saved balance, brought to the day with the rows
    posted between the two."""
    from api.Modules.BankSync.Models import BankDailyBalance, StripeBankAccount

    saved: dict[int, list[Any]] = defaultdict(list)
    for b in m.db.query(BankDailyBalance).filter(
        BankDailyBalance.store_id == m.store_id,
    ).order_by(BankDailyBalance.balance_date):
        saved[int(b.stripe_bank_account_id)].append(b)
    place = Place("bank", 0, 0)
    accounts = m.db.query(StripeBankAccount).filter(
        StripeBankAccount.store_id == m.store_id).all()
    if not accounts:
        unknown.append(Unknown("no_balance"))
    for a in accounts:
        have = saved.get(int(a.id), [])
        if not have:
            if a.disconnected_at is None:
                unknown.append(Unknown("no_balance", str(a.label)))
            continue

        def at(day: date) -> int:
            before = [b for b in have if b.balance_date <= day]
            b = before[-1] if before else have[0]
            lo, hi = sorted((b.balance_date, day))
            moved = sum(
                _c(t.amount_cents) for t in _rows_between(m, int(a.id), lo, hi))
            return _c(b.balance_cents) + (moved if b.balance_date <= day else -moved)

        place.opening_cents += at(m.eve)
        place.closing_cents += at(m.as_of)
    return place


def _rows_between(m: _Month, account_id: int, lo: date, hi: date) -> list[Any]:
    """The account's rows posted after ``lo`` and up to ``hi``."""
    from api.Modules.BankSync.Models import BankTransaction

    if lo == hi:
        return []
    return [t for t in m.db.query(BankTransaction).filter(
        BankTransaction.store_id == m.store_id,
        BankTransaction.stripe_bank_account_id == account_id,
        BankTransaction.posted_at >= datetime.combine(lo + timedelta(days=1), time.min),
        BankTransaction.posted_at < datetime.combine(hi + timedelta(days=1), time.min),
    ) if (t.status or "") != "void"]


def _on_the_way(m: _Month) -> list[Place]:
    """Between the cash and the bank, by kind (``tally_sides``)."""
    from api.Modules.Monthly.Services.tally_sides import in_transit

    out = {k: Place(k, 0, 0) for k in ("checks_to_bank", "bank_cash", "checks_written")}
    where = {"check_deposit": "checks_to_bank", "from_bank": "bank_cash"}
    for attr, day in (("opening_cents", m.eve), ("closing_cents", m.as_of)):
        for s in in_transit(m.db, m.store_id, day, since=m.since):
            if s.kind == "held_check_deposit":
                continue        # with the checks on hold, below
            p = out[where.get(s.kind, "checks_written")]
            setattr(p, attr, getattr(p, attr) + s.cents)

    def cash(day: date) -> int:
        return sum(_c(r.cash_deposit_cents) for r in m.reports
                   if r.report_date <= day) - m.tagged(CASH_DEPOSITED, day)

    def held(day: date) -> int:
        banked = sum(
            _c(x.amount_cents) for x in m.entries if x.kind == "held_check_deposit"
            and (on := m.bank_days.get(int(x.id))) is not None and on <= day)
        return m.entered("check_hold", day) - banked - m.tagged("held_checks_deposited", day)

    def redated(day: date, counted_to: date) -> int:
        """P&L rows the P&L has up to ``counted_to`` and the bank does
        not have by ``day``, or the other way round: dated by a person
        or a rule, or newer than the last counted day."""
        total = 0
        for t in m.db.query(_txn()).filter(
            _txn().store_id == m.store_id, _txn().dismissed_at.is_(None),
            _txn().report_date_override.isnot(None)
            | (_txn().posted_at >= datetime.combine(day + timedelta(days=1), time.min)),
        ):
            if (t.status or "") == "void" or int(t.id) in m.linked or not _on_pl(t):
                continue
            posted = t.posted_at.date() <= day
            booked = (t.report_date_override or t.posted_at.date()) <= counted_to
            total += _c(t.amount_cents) * (int(booked) - int(posted))
        return total

    out["cash_to_bank"] = Place("cash_to_bank", cash(m.eve), cash(m.as_of))
    out["checks_on_hold"] = Place("checks_on_hold", held(m.eve), held(m.as_of))
    out["bank_other_day"] = Place("bank_other_day", redated(m.eve, m.eve),
                                  redated(m.as_of, m.end))
    return list(out.values())


def _txn() -> Any:
    from api.Modules.BankSync.Models import BankTransaction
    return BankTransaction


def _on_pl(t: Any) -> bool:
    from api.Modules.BankSync.Services.categories import counts_on_pl
    return counts_on_pl(t.category_slug)


def _returned(m: _Month, reasons: list[Reason]) -> Place:
    """Returned checks still owed: the face amount from the day the bank
    took it back, less what was paid of it, until written off."""
    from api.Modules.ReturnChecks.Models import ReturnCheck

    checks = m.db.query(ReturnCheck).filter(ReturnCheck.store_id == m.store_id).all()
    posted = {int(t.id): t.posted_at.date() for t in m.db.query(_txn()).filter(
        _txn().id.in_([c.bank_transaction_id for c in checks if c.bank_transaction_id]),
        _txn().store_id == m.store_id)}

    def came_back(c: Any) -> date:
        return posted.get(_c(c.bank_transaction_id), c.bounced_on)

    def owed(day: date) -> int:
        total = 0
        for c in checks:
            closed = c.status in ("loss", "fraud") and (
                c.status_changed_on or c.bounced_on) <= day
            if closed or came_back(c) > day:
                continue
            paid = sum(_c(p.amount_cents) for p in c.payments if p.paid_on <= day)
            total += max(0, _c(c.amount_cents) - paid)
        return total

    def here(day: date) -> bool:
        return m.start <= day <= m.as_of

    faces: dict[int, int] = defaultdict(int)
    for c in checks:
        if _c(c.bank_transaction_id) in posted:
            faces[int(c.bank_transaction_id)] += _c(c.amount_cents)
        elif here(c.bounced_on):
            reasons.append(Reason("returned_not_in_bank", _c(c.amount_cents),
                                  c.bounced_on, str(c.customer_name)))
    for t in m.in_month():
        if (t.category_slug == "returned_check" and int(t.id) not in m.asked
                and t.dismissed_at is None and int(t.id) not in m.linked):
            _add(reasons, "returned_differs", _c(t.amount_cents) + faces[int(t.id)],
                 t.posted_at.date(), str(t.description or ""), int(t.id))
    paid = [p for c in checks for p in c.payments if here(p.paid_on)]
    by_bank = sum(_c(p.amount_cents) for p in paid if p.on_daily_book is False)
    _add(reasons, "paybacks_by_bank",
         m.tagged("returned_check_paid", m.as_of) - m.tagged("returned_check_paid", m.eve)
         - by_bank)
    _add(reasons, "paybacks_in_book",
         sum(_c(r.return_check_paid_back_cents) for r in m.days())
         - sum(_c(p.amount_cents) for p in paid) + by_bank)
    return Place("returned_checks", owed(m.eve), owed(m.as_of))


def _lent(m: _Month) -> tuple[Place, set[int]]:
    """Cash lent out less cash borrowed, still open (the daily book's
    "Owed to us" / "We owe"), and the entries that are part of it."""
    from api.Modules.DailyBook.Models import DailyLineItem

    marked = {int(i) for (i,) in m.db.query(DailyLineItem.id).filter(
        DailyLineItem.store_id == m.store_id,
        DailyLineItem.expects_settlement.is_(True))}
    parts = [x for x in m.db.query(DailyLineItem).filter(
        DailyLineItem.store_id == m.store_id,
        DailyLineItem.kind.in_(("other_cash_in", "other_cash_out")),
        DailyLineItem.report_date <= m.as_of,
    ) if int(x.id) in marked or _c(x.settles_item_id) in marked]

    def owed(day: date) -> int:
        return sum(_c(x.amount_cents) * (1 if x.kind == "other_cash_out" else -1)
                   for x in parts if x.report_date <= day)

    return Place("lent", owed(m.eve), owed(m.as_of)), {int(x.id) for x in parts}


def _sales_tax(m: _Month) -> Place:
    """Collected and not paid to the state yet, from ``since`` on: only
    its change counts."""
    def held(day: date) -> int:
        return (sum(_c(r.sales_tax_cents) for r in m.reports if r.report_date <= day)
                + m.tagged("sales_tax_paid", day))
    return Place("sales_tax", -held(m.eve), -held(m.as_of))


def _companies(m: _Month, unknown: list[Unknown], reasons: list[Reason]) -> Place:
    """What belongs to the money transfer companies (Batches
    ``owed_on``), and the counter money their pulls never take."""
    from api.Modules.Batches.Models import ACHSchedule
    from api.Modules.Batches.Services import ach_auto as ach
    from api.Modules.Batches.Services.owed import owed_on

    before = {(o.company.lower(), o.stream): o for o in owed_on(m.db, m.store_id, m.eve)}
    place = Place("companies", 0, 0)
    for now in owed_on(m.db, m.store_id, m.as_of):
        then = before.get((now.company.lower(), now.stream))
        if now.owed_cents is None or then is None or then.owed_cents is None:
            reason = now.reason or (then.reason if then is not None else "no_calendar")
            unknown.append(Unknown(reason or "no_calendar", now.company))
            continue
        place.opening_cents -= then.owed_cents
        place.closing_cents -= now.owed_cents
        _add(reasons, "pulls_differ",
             _c(now.difference_cents) - _c(then.difference_cents), text=now.company)
    book = ach.Book(m.db, m.store_id)
    days = [m.start + timedelta(days=n) for n in range((m.as_of - m.start).days + 1)]
    pulled: dict[str, list[str]] = defaultdict(list)
    for s in m.db.query(ACHSchedule).filter(ACHSchedule.store_id == m.store_id):
        pulled[str(s.company).strip()] += ach.parse_parts(s.parts)
    for company, parts in pulled.items():
        # Cash at the counter: every figure, the money order fee less
        # the company's charge is on the P&L.
        extra = 0
        for f in book.figures(company, days):
            p = f.parts
            cash = (sum(p.get(k, 0) for k in ("sends", "tax", "fees", "commission",
                                              "bill_payment", "top_up", "recharge",
                                              "mo_amount", "mo_charge"))
                    - p.get("debit_card", 0) - p.get("payouts", 0))
            extra += cash - f.total(parts)
        _add(reasons, "not_in_pulls", extra, text=company)
    return place


# ── what the P&L and the money do not share ──────────────────


def _add(
    out: list[Reason], key: str, cents: int, day: date | None = None,
    text: str = "", transaction_id: int | None = None,
) -> None:
    if cents:
        out.append(Reason(key, cents, day, text, transaction_id))


# Tags whose money is found on its other side somewhere above.
_PLACED = {"returned_check", "returned_check_paid", "held_checks_deposited",
           "sales_tax_paid", CASH_DEPOSITED}


def _bank_reasons(m: _Month, bank: Place, out: list[Reason]) -> None:
    from api.Modules.Monthly.Services.tally_sides import _SIGN

    moved = 0
    for t in m.in_month():
        cents, slug, tid = _c(t.amount_cents), t.category_slug or "", int(t.id)
        moved += cents
        where = (t.posted_at.date(), str(t.description or ""), tid)
        if tid in m.linked:
            entered = sum(_c(x.amount_cents) * _SIGN.get(str(x.kind), 0)
                          for x in m.linked[tid])
            _add(out, "bank_not_as_entered", cents - entered, *where)
        elif t.dismissed_at is not None:
            _add(out, "dismissed", cents, *where)
        elif tid in m.asked:
            _add(out, "needs_answer", cents, *where)
        elif slug == "internal_transfer":
            if not t.transfer_pair_id:
                _add(out, "transfer_one_side", cents, *where)
        elif slug in _PLACED or slug.startswith("mt_ach_") or _on_pl(t):
            continue
        else:
            _add(out, "ignored", cents, *where)
    _add(out, "balance_differs", bank.closing_cents - bank.opening_cents - moved)


def _cash_reasons(m: _Month, cash: Place, lent: set[int], summary: Any,
                  out: list[Reason]) -> None:
    from api.Modules.DailyBook.Models import MoneyServiceSummary, MoneyTransferSummary

    expected = sum(
        r.total_receipts_cents - _c(r.forward_balance_cents)
        - r.total_disbursements_cents + _c(r.outside_cash_drops_cents)
        + _c(r.check_purchases_cents) + _c(r.check_expense_cents) for r in m.days())
    counted = sum(summary.daily.cash.figures.values()) if summary else 0
    _add(out, "cash_not_counted",
         cash.closing_cents - cash.opening_cents - expected - counted)
    for r in m.days():
        for attr, (kind, sign) in _TYPED_COLUMNS.items():
            entries = sum(_c(x.amount_cents) for x in m.entries
                          if x.kind == kind and x.report_date == r.report_date)
            _add(out, "typed_total", sign * (_c(getattr(r, f"{attr}_cents")) - entries),
                 r.report_date, attr)
        for attr in _OLD_BOXES:
            _add(out, "old_box", _c(getattr(r, f"{attr}_cents")), r.report_date, attr)
    for x in m.entries:
        if (x.kind in ("other_cash_in", "other_cash_out") and x.report_date >= m.start
                and int(x.id) not in lent):
            _add(out, str(x.kind),
                 _c(x.amount_cents) * (1 if x.kind == "other_cash_in" else -1),
                 x.report_date, str(x.note or ""))
    # Older days typed one Money transfer total with no company.
    by_company = 0
    for model, cols in (
        (MoneyTransferSummary, ("amount", "fees", "commission", "federal_tax")),
        (MoneyServiceSummary, ("amount", "fees")),
    ):
        rows: Any = m.db.query(model).filter(
            model.store_id == m.store_id,
            model.report_date >= m.start, model.report_date <= m.as_of)
        for r in rows:
            by_company += sum(_c(getattr(r, f"{c}_cents")) for c in cols)
            if model is MoneyTransferSummary:
                by_company -= _c(r.debit_card_cents) + _c(r.payouts_cents)
    _add(out, "no_company",
         sum(_c(r.money_transfer_cents) for r in m.days()) - by_company)


def _pl_reasons(m: _Month, summary: Any, labels: dict[str, str], out: list[Reason]) -> None:
    """P&L figures no money moved for: typed ones, and those of the
    store daily book, whose cash is its own drawer."""
    from api.Modules.Monthly.Services.monthly import (
        BELOW_NET_FIELDS, EXPENSE_FIELDS, INCOME_FIELDS,
    )
    from api.Modules.StoreBook.Models import StoreDailyEntry

    auto = {f.line: _dollars(f.amount) for f in summary.auto_figures}
    d = summary.daily
    daily = {**d.fed, **d.derived, **d.extra}
    for sign, lines in ((1, INCOME_FIELDS), (-1, EXPENSE_FIELDS + BELOW_NET_FIELDS)):
        for line in lines:
            _add(out, "typed_on_pl",
                 -sign * (_dollars(summary.value(line)) - auto.get(line, 0)),
                 text=labels.get(line, line))
            if line in summary.bank_fed and line in daily:
                _add(out, "bank_counts_instead", sign * _dollars(daily[line]),
                     text=labels.get(line, line))
    for c in summary.custom:
        if c.own:
            sign = 1 if c.section == "income" else -1
            _add(out, "typed_on_pl",
                 -sign * (_dollars(c.amount) - _dollars(c.auto or 0)), text=c.name)
    sales = m.db.query(func.coalesce(func.sum(
        StoreDailyEntry.taxable_sales_cents + StoreDailyEntry.non_taxable_sales_cents
        - StoreDailyEntry.paid_out_purchases_cents), 0)).filter(
        StoreDailyEntry.store_id == m.store_id,
        StoreDailyEntry.entry_date >= m.start,
        StoreDailyEntry.entry_date <= m.as_of).scalar()
    _add(out, "store_book", -_c(sales))


def _slow(m: _Month) -> list[Reason]:
    """One side only for longer than a trip to the bank takes."""
    from api.Modules.Monthly.Services.tally_sides import in_transit

    late = m.as_of - timedelta(days=SLOW_DAYS)
    out = [Reason(s.kind, s.cents, s.day, s.note)
           for s in in_transit(m.db, m.store_id, m.as_of, since=m.start)
           if s.kind in ("check_deposit", "from_bank") and s.bank_day is None
           and s.day < late]
    # Cash trips have no entry to tie to a bank row: the oldest are
    # taken to have arrived first.
    trips = {r.report_date: _c(r.cash_deposit_cents) for r in m.days()
             if _c(r.cash_deposit_cents)}
    arrived = m.tagged(CASH_DEPOSITED, m.as_of) - m.tagged(CASH_DEPOSITED, m.eve)
    for day in sorted(trips):
        left = max(0, trips[day] - max(0, arrived))
        arrived -= trips[day]
        if left and day < late:
            out.append(Reason("cash_deposit", left, day))
    return sorted(out, key=lambda r: (-abs(r.cents), r.day or m.start))


def tally_month(
    db: Session, store_id: int, year: int, month: int, *, today: date,
) -> Tally:
    """The month's tally: the whole month once it is over, else up to
    the last day somebody counted."""
    from api.Modules.Monthly.Services.labels import resolved_line_labels
    from api.Modules.Monthly.Services.closing import changes, find_close
    from api.Modules.Monthly.Services.monthly import live_summary, summarize_monthly

    start, end = month_bounds(year, month)
    final = today > end
    as_of = end if final else _last_counted(db, store_id, start, min(end, today))
    out = Tally(start, as_of, final=final)
    if as_of is None:
        out.unknown.append(Unknown("no_cash"))
        return out
    m = _Month(db, store_id, start, as_of)
    opening = _opening_cash(db, store_id, start)
    closing = _opening_cash(db, store_id, as_of + timedelta(days=1))
    if opening is None or closing is None:
        out.unknown.append(Unknown("no_cash"))
    cash = Place("cash", opening or 0, closing or 0)
    bank = _bank(m, out.unknown)
    lent, lent_ids = _lent(m)
    out.places = [
        cash, bank, *_on_the_way(m), _returned(m, out.reasons), lent,
        _companies(m, out.unknown, out.reasons), _sales_tax(m),
    ]
    summary = live_summary(db, store_id, year, month)
    shown = summarize_monthly(db, store_id, year, month)
    if shown is not None:
        out.net_profit_cents = _dollars(shown.net_profit)
        out.taken_out_cents = _dollars(shown.taken_out)
    close = find_close(db, store_id, year, month)
    if close is not None:
        labels = resolved_line_labels(db, store_id)
        out.reasons += [
            Reason("after_closing", c.effect_cents, text=c.name or labels.get(c.line, ""))
            for c in changes(close, summary) if c.effect_cents
        ]
    if summary is not None:
        _pl_reasons(m, summary, resolved_line_labels(db, store_id), out.reasons)
    _bank_reasons(m, bank, out.reasons)
    _cash_reasons(m, cash, lent_ids, summary, out.reasons)
    out.reasons.sort(key=lambda r: (-abs(r.cents), r.key))
    out.slow = _slow(m)
    return out


__all__ = ["CASH_DEPOSITED", "FIRST_MONTH", "Place", "Reason", "Tally", "Unknown", "tally_month"]
