"""Money that has moved on one side only, on a given day (owner,
2026-12-23: "every cent out and in"; Monthly INVARIANTS "Month-end
tally").

A check deposited on the 31st leaves the daily book that day and lands
in the bank on the 2nd. Between the two it is in neither the cash nor
the bank balance, so a count of the money at month end must add it by
hand or the month never tallies. ``in_transit`` lists every such
movement as of one day, with the sign that puts it back:

* a check deposit (and a held check's deposit) the bank does not show
  yet is still the store's: **+**;
* cash taken from the bank that the drawer already has is still in the
  bank's balance: **-**;
* a check written (purchase, expense, payroll) the bank has not paid
  yet is already spent: **-**;
* the other way round, a bank row that came BEFORE the day its entry is
  on (a deposit the bank dated a day early) has the opposite sign.

``asks`` are the bank rows up to that day that still need a person: what
they are is not known, so they are listed and never guessed.

A cash drop is not here: the office is the store's own cash on hand
(owner, 2026-12-23) and the daily book's forward balance has it. Read
only: nothing writes the daily book or the bank.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy.orm import Session

# Entry kind -> what putting it back does to the store's money.
_SIGN: dict[str, int] = {
    "check_deposit": 1,
    "held_check_deposit": 1,
    "from_bank": -1,
    "check_purchase": -1,
    "check_expense": -1,
    "payroll_check": -1,
}


@dataclass(frozen=True)
class Side:
    entry_id: int
    kind: str
    day: date                 # the daily book's day
    bank_day: date | None     # None: the bank has not shown it at all
    cents: int                # signed: what it adds to the money counted
    note: str = ""


@dataclass(frozen=True)
class Ask:
    transaction_id: int
    day: date
    cents: int                # as the bank has it: + in, - out
    description: str = ""


def _bank_days(db: Session, store_id: int, since: date) -> dict[int, date]:
    """entry id -> the day the bank itself posted its row, for entries
    the bank confirmed (booked from the feed, or matched)."""
    from api.Modules.BankSync.Models import BankDailyMatch, BankTransaction
    from api.Modules.BankSync.Services.reconcile import MATCHED
    from api.Modules.DailyBook.Models import DailyLineItem

    out: dict[int, date] = {}
    live = (BankTransaction.store_id == store_id, DailyLineItem.report_date >= since)
    for lid, posted in (
        db.query(DailyLineItem.id, BankTransaction.posted_at)
          .join(BankTransaction, BankTransaction.daily_line_item_id == DailyLineItem.id)
          .filter(*live)
    ):
        out[int(lid)] = posted.date()
    for lid, posted in (
        db.query(DailyLineItem.id, BankTransaction.posted_at)
          .join(BankDailyMatch, BankDailyMatch.daily_line_item_id == DailyLineItem.id)
          .join(BankTransaction, BankTransaction.id == BankDailyMatch.bank_transaction_id)
          .filter(*live, BankDailyMatch.state == MATCHED)
    ):
        out.setdefault(int(lid), posted.date())
    return out


def in_transit(db: Session, store_id: int, as_of: date, *, since: date) -> list[Side]:
    """Every movement only one of the two had by the end of ``as_of``,
    oldest first. ``since`` is the day the store's tally starts: what
    was entered before it is part of the opening count."""
    from api.Modules.DailyBook.Models import DailyLineItem

    banked = _bank_days(db, store_id, since)
    # A bank row can come a little before its entry, so days after
    # `as_of` count only when the bank already has them.
    early = [i for i, d in banked.items() if d <= as_of]
    lines: dict[int, Any] = {
        int(x.id): x for x in
        db.query(DailyLineItem).filter(
            DailyLineItem.store_id == store_id,
            DailyLineItem.kind.in_(_SIGN),
            DailyLineItem.report_date >= since,
            DailyLineItem.report_date <= as_of,
        )
    }
    for at in range(0, len(early), 500):
        for x in db.query(DailyLineItem).filter(
            DailyLineItem.id.in_(early[at:at + 500]),
            DailyLineItem.store_id == store_id,
            DailyLineItem.kind.in_(_SIGN),
            DailyLineItem.report_date > as_of,
        ):
            lines[int(x.id)] = x
    out: list[Side] = []
    for lid, x in lines.items():
        on_books = x.report_date <= as_of
        bank_day = banked.get(lid)
        in_bank = bank_day is not None and bank_day <= as_of
        cents = int(x.amount_cents or 0)
        if on_books == in_bank or not cents:
            continue
        sign = _SIGN[str(x.kind)] * (1 if on_books else -1)
        out.append(Side(
            entry_id=lid, kind=str(x.kind), day=x.report_date,
            bank_day=bank_day, cents=sign * cents, note=str(x.note or ""),
        ))
    out.sort(key=lambda s: (s.day, s.entry_id))
    return out


def asks(db: Session, store_id: int, as_of: date, *, since: date) -> list[Ask]:
    """Bank rows from ``since`` to ``as_of`` that still need a person:
    the same rows as Reconcile's Needs you, largest first."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.reconcile import to_reconcile_clauses

    rows = db.query(BankTransaction).filter(
        BankTransaction.store_id == store_id,
        BankTransaction.posted_at >= datetime.combine(since, time.min),
        BankTransaction.posted_at < datetime.combine(as_of + timedelta(days=1), time.min),
        *to_reconcile_clauses(db, store_id),
    )
    return sorted(
        (
            Ask(int(t.id), t.posted_at.date(), int(t.amount_cents or 0),
                str(t.description or ""))
            for t in rows
        ),
        key=lambda a: (-abs(a.cents), a.day, a.transaction_id),
    )
