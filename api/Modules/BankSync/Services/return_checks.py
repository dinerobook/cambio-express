"""Returned checks and the bank rows that took them back (owner,
2026-12-23; INVARIANTS "Returned checks").

A check comes back: the bank takes its amount out of the account, and
a person (often before the bank row arrives) types it on Returned
checks. That is ONE event. Before this module the bank row had no
answer of its own, so it went on an expense line while the check was
written off too, and the P&L lost the money twice.

* The bank row is tagged ``returned_check``. The tag counts nowhere:
  the money reaches the Monthly P&L only through the returned check
  itself (its write-off or its fee, ReturnChecks ``rollups.py``).
* ``ReturnCheck.bank_transaction_id`` is the link. Several checks may
  share one row (the bank took a batch out as one amount); their face
  amounts add up to it exactly.
* **By itself** only when it is sure: the row reads like a returned
  check (``looks_returned``), nobody answered it, and exactly one
  check (or whole batch) of that amount came back within
  ``SURE_DAYS``, which no other such row could be. Anything else asks.
* A row tagged ``returned_check`` with no check linked still needs a
  person: the check is missing from Returned checks.
* Nothing here writes the daily book.
* **Only with money services on.** A shop without them types no returned
  check: its bounced one takes an expense category like any other row
  (owner, 2026-12-30).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Sequence

from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.Modules.BankSync.Models import BankTransaction
from api.Modules.BankSync.Services.categories import money_services_on
from api.Modules.BankSync.Services.categorize import bank_date_for
from api.Modules.ReturnChecks.Models import ReturnCheck

SLUG = "returned_check"
# How far the bank's day may be from the day typed on the check: to
# link by itself / to be offered to a person.
SURE_DAYS = 10
ASK_DAYS = 45

# "RETURNED ITEM", "RTN CHK", "NSF", "DEPOSITED ITEM CHARGEBACK". The
# bank's own fee for it ("RETURNED ITEM FEE") is a bank charge.
_WORDS = re.compile(
    r"\b(RETURN(ED|S)?|RTND?|RETD|NSF|CHARGE ?BACK|UNPAID)\b", re.I)
_FEE = re.compile(r"\b(FEES?|CHG|SERVICE CHARGE)\b", re.I)


class LinkError(ValueError):
    """Why these checks can't be this bank row. ``code`` is the 409's."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def looks_returned(txn: Any) -> bool:
    """Money the bank took out whose words say a check came back."""
    text = txn.description or ""
    return (
        int(txn.amount_cents or 0) < 0
        and bool(_WORDS.search(text)) and not _FEE.search(text)
    )


@dataclass(frozen=True)
class Candidate:
    """One possible answer: a check, or a whole batch as one amount."""
    checks: tuple[Any, ...]
    returned_on: date

    @property
    def check_ids(self) -> list[int]:
        return [int(c.id) for c in self.checks]


def _live_rows(db: Session, ids: Iterable[int]) -> set[int]:
    """Which of these bank rows still hold a check: a row the bank
    voided holds none."""
    want = sorted({int(i) for i in ids})
    if not want:
        return set()
    return {
        int(i) for (i,) in db.query(BankTransaction.id).filter(
            BankTransaction.id.in_(want),
            or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
        )
    }


def linked_checks(db: Session, txn_ids: Sequence[int]) -> dict[int, list[Any]]:
    """bank row id → the returned checks linked to it."""
    out: dict[int, list[Any]] = defaultdict(list)
    if txn_ids:
        for c in (
            db.query(ReturnCheck)
              .filter(ReturnCheck.bank_transaction_id.in_([int(i) for i in txn_ids]))
              .order_by(ReturnCheck.id)
        ):
            out[int(c.bank_transaction_id)].append(c)
    return dict(out)


class CheckIndex:
    """The checks still waiting for their bank row, around these rows'
    days. One or two queries, whatever the number of rows."""

    def __init__(self, db: Session, store_id: int, txns: Sequence[Any]) -> None:
        self._by_amount: dict[int, list[Candidate]] = defaultdict(list)
        debits = [t for t in txns if int(t.amount_cents or 0) < 0]
        if not debits or not money_services_on(db, store_id):
            return
        days = [bank_date_for(t) for t in debits]
        reach = timedelta(days=ASK_DAYS)
        checks = (
            db.query(ReturnCheck)
              .filter(ReturnCheck.store_id == store_id,
                      ReturnCheck.bounced_on >= min(days) - reach,
                      ReturnCheck.bounced_on <= max(days) + reach)
              .order_by(ReturnCheck.bounced_on, ReturnCheck.id)
              .all()
        )
        held = _live_rows(db, (c.bank_transaction_id for c in checks if c.bank_transaction_id))
        batches: dict[int, list[Any]] = defaultdict(list)
        for c in checks:
            if c.batch_id is not None:
                batches[int(c.batch_id)].append(c)
            if int(c.bank_transaction_id or 0) not in held:
                self._add((c,))
        for members in batches.values():
            if len(members) > 1 and not any(
                int(c.bank_transaction_id or 0) in held for c in members
            ):
                self._add(tuple(members))

    def _add(self, checks: tuple[Any, ...]) -> None:
        total = sum(int(c.amount_cents or 0) for c in checks)
        if total > 0:
            self._by_amount[total].append(Candidate(checks, checks[0].bounced_on))

    def candidates(self, txn: Any, *, days: int = ASK_DAYS) -> list[Candidate]:
        """What this row could be, the nearest day first."""
        cents = int(txn.amount_cents or 0)
        if cents >= 0 or txn.not_returned_check:
            return []
        day = bank_date_for(txn)
        near = [
            c for c in self._by_amount.get(-cents, [])
            if abs((day - c.returned_on).days) <= days
        ]
        return sorted(near, key=lambda c: (abs((day - c.returned_on).days), c.check_ids))

    def fits(self, txn: Any) -> bool:
        """Whether to ask "is it this returned check?": any check in
        reach when the bank's words say so, else only a close day."""
        return bool(self.candidates(
            txn, days=ASK_DAYS if looks_returned(txn) else SURE_DAYS))


def holds(db: Session, txn: Any) -> bool:
    """A bank rule must not put this row on a P&L line: its words say a
    check came back and a typed check has its amount, so the write-off
    would count the money again."""
    return looks_returned(txn) and CheckIndex(db, int(txn.store_id), [txn]).fits(txn)


def link(db: Session, txn: Any, checks: Sequence[Any]) -> None:
    """Tie the row to the checks. The row must have been let through by
    ``check_link``. Caller commits."""
    from api.Modules.BankSync.Services.categorize import categorize_transaction

    if (txn.category_slug or "") != SLUG:
        categorize_transaction(db, txn, SLUG, post_to_daily=False, match=False)
    for c in checks:
        c.bank_transaction_id = int(txn.id)
    txn.not_returned_check = None
    db.flush()


def check_link(db: Session, txn: Any, checks: Sequence[Any]) -> None:
    """Raise ``LinkError`` when these checks can't be this bank row."""
    from api.Modules.BankSync.Services import reconcile

    if int(txn.amount_cents or 0) >= 0:
        raise LinkError("wrong_direction", "A returned check is money the bank took out.")
    if (txn.status or "") == "void":
        raise LinkError("transaction_void", "The bank cancelled this transaction.")
    if reconcile._has_live_booked_line(db, txn) or reconcile.matched_lines(db, txn):
        raise LinkError(
            "already_on_books",
            "This transaction is already on the daily book. Undo that first.")
    if linked_checks(db, [int(txn.id)]):
        raise LinkError(
            "already_linked",
            "This transaction is already a returned check. Undo that first.")
    if _live_rows(db, (c.bank_transaction_id for c in checks if c.bank_transaction_id)):
        raise LinkError(
            "check_taken",
            "That returned check already has its bank transaction.")
    if sum(int(c.amount_cents or 0) for c in checks) != -int(txn.amount_cents):
        raise LinkError(
            "amount_differs", "The checks don't add up to the bank amount.")


def release(db: Session, txn: Any) -> None:
    """The row is not a returned check any more (re-tagged or cleared):
    its checks wait for a bank row again, and the sync does not link
    this one back. Does nothing for a row with no check."""
    checks = linked_checks(db, [int(txn.id)]).get(int(txn.id), []) if txn.id else []
    for c in checks:
        c.bank_transaction_id = None
    if checks:
        txn.not_returned_check = True


def unlink_if_changed(db: Session, txn_id: int) -> None:
    """A linked check got another amount, or was deleted: when what is
    left no longer adds up to the bank row, the row lets go of all of
    it and is asked again."""
    held = linked_checks(db, [txn_id]).get(txn_id, [])
    txn = db.get(BankTransaction, txn_id)
    if txn is not None and sum(
        int(c.amount_cents or 0) for c in held
    ) == -int(txn.amount_cents or 0):
        return
    for c in held:
        c.bank_transaction_id = None


def _open_rows(db: Session, store_id: int) -> list[Any]:
    """Rows that may still get a check: untagged ones, and ones tagged
    ``returned_check`` with none linked."""
    rows = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.store_id == store_id,
              BankTransaction.amount_cents < 0,
              BankTransaction.dismissed_at.is_(None),
              or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
              or_(BankTransaction.not_returned_check.is_(None),
                  BankTransaction.not_returned_check.is_(False)),
              or_(BankTransaction.category_slug.is_(None),
                  BankTransaction.category_slug == "",
                  BankTransaction.category_slug == SLUG),
          )
          .order_by(BankTransaction.posted_at, BankTransaction.id)
          .all()
    )
    rows = [r for r in rows if r.category_slug == SLUG or looks_returned(r)]
    linked = linked_checks(db, [int(r.id) for r in rows])
    return [r for r in rows if int(r.id) not in linked]


def link_store(db: Session, store_id: int) -> int:
    """Link every row that is surely one returned check. Returns how
    many. Idempotent. Caller commits."""
    rows = _open_rows(db, store_id)
    if not rows or not money_services_on(db, store_id):
        return 0
    index = CheckIndex(db, store_id, rows)
    options = {int(r.id): index.candidates(r, days=SURE_DAYS) for r in rows}
    wanted: dict[int, int] = defaultdict(int)
    for cands in options.values():
        for cid in {i for c in cands for i in c.check_ids}:
            wanted[cid] += 1
    made = 0
    for r in rows:
        cands = options[int(r.id)]
        if len(cands) == 1 and all(wanted[i] == 1 for i in cands[0].check_ids):
            link(db, r, cands[0].checks)
            made += 1
    return made


def unlinked_clause() -> Any:
    """SQL for a row tagged ``returned_check`` with no check linked."""
    from sqlalchemy import and_, exists

    return and_(
        BankTransaction.category_slug == SLUG,
        BankTransaction.amount_cents < 0,
        ~exists().where(ReturnCheck.bank_transaction_id == BankTransaction.id),
    )


def possible_doubles(db: Session, store_id: int) -> list[tuple[Any, Candidate]]:
    """Bank rows on a P&L line that may be a returned check somebody
    typed: written off, the check would count the money again. A row a
    store rule put there for its own words ("RENT") is not listed
    unless it reads like a returned check. Listed only."""
    from api.Modules.BankSync.Services.categories import is_bank_charge_family
    from api.Modules.BankSync.Services.reconcile import _pl_tagged

    rows = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.store_id == store_id,
              BankTransaction.amount_cents < 0,
              BankTransaction.dismissed_at.is_(None),
              or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
              _pl_tagged(),
              # Only an amount a waiting check has.
              (-BankTransaction.amount_cents).in_(_waiting_amounts(db, store_id)),
          )
          .order_by(BankTransaction.posted_at.desc(), BankTransaction.id.desc())
          .all()
    )
    rows = [
        r for r in rows if looks_returned(r) or (
            r.matched_rule_id is None and not is_bank_charge_family(r.category_slug))
    ]
    index = CheckIndex(db, store_id, rows)
    out = []
    used: set[int] = set()
    for r in rows:
        if not index.fits(r):
            continue
        for c in index.candidates(r):
            if used.isdisjoint(c.check_ids):
                used.update(c.check_ids)
                out.append((r, c))
                break
    return out


def _waiting_amounts(db: Session, store_id: int) -> list[int]:
    singles: set[int] = set()
    batches: dict[int, int] = defaultdict(int)
    for amount, batch_id in db.query(
        ReturnCheck.amount_cents, ReturnCheck.batch_id,
    ).filter(ReturnCheck.store_id == store_id):
        singles.add(int(amount or 0))
        if batch_id is not None:
            batches[int(batch_id)] += int(amount or 0)
    return sorted(singles | set(batches.values()))


def bank_rows_for(db: Session, check: Any) -> list[Any]:
    """The bank rows this waiting check could be, for its own page:
    the same amount in reach, not answered yet or on a P&L line (where
    it may count twice)."""
    from api.Modules.BankSync.Services.reconcile import _pl_tagged

    lo = check.bounced_on - timedelta(days=ASK_DAYS)
    hi = check.bounced_on + timedelta(days=ASK_DAYS + 1)
    rows = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.store_id == int(check.store_id),
              BankTransaction.amount_cents == -int(check.amount_cents or 0),
              BankTransaction.posted_at >= lo, BankTransaction.posted_at < hi,
              BankTransaction.dismissed_at.is_(None),
              or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
              or_(BankTransaction.not_returned_check.is_(None),
                  BankTransaction.not_returned_check.is_(False)),
              or_(BankTransaction.category_slug.is_(None),
                  BankTransaction.category_slug == "",
                  BankTransaction.category_slug == SLUG, _pl_tagged()),
          )
          .all()
    )
    linked = linked_checks(db, [int(r.id) for r in rows])
    rows = [r for r in rows if int(r.id) not in linked]
    return sorted(rows, key=lambda r: (
        not looks_returned(r), abs((bank_date_for(r) - check.bounced_on).days), int(r.id)))
