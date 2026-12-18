"""Transfers between the store's own accounts (owner, 2026-12-16).

Money moved from one of the store's accounts to another is neither
income nor expense. At Nizari both bank lines start "PC CU TRANSFER"
and land the same day (the bank's ``transfer_words``,
``msb_banks.py``). Every sync, before the ACH pulls and the rules
(engine.py "One engine"), each untagged row with those words is paired
with the row on the other side:

  * a different account of the same store;
  * the same amount, the other sign (out of one, into the other);
  * the same bank day;
  * also untagged, also with the words, never paired or unpaired.

Both rows are tagged ``internal_transfer`` (not P&L money, not the
daily book) and point at each other (``transfer_pair_id``): Reconcile
shows them as Done, "Transfer between your accounts".

A row with the words and no other side stays in Needs you: the money
left the business, so the person says what it was for, like any row
(owner: "it has gone out of the business to somewhere else"). If the
other side arrives later, the next sync still pairs it while the row
is untagged.

A person changing or clearing the tag of a paired row lets the pair
go: the other row goes back to Needs you, and both are marked 0 so the
sync never pairs them again. Owner put money in / took money out is
never picked here (only by a person). Nothing here writes the daily
book.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from api.Modules.BankSync.Models import BankTransaction

TRANSFER_SLUG = "internal_transfer"
# ``transfer_pair_id`` of a row a person said is not a pair.
NOT_A_PAIR = 0


def transfer_words(store: Any) -> tuple[str, ...]:
    """The words a transfer between the store's accounts starts with
    (the store's bank; no bank picked = the legacy bank's)."""
    from api.Modules.BankSync.Services.msb_banks import effective_msb_bank
    return tuple(w.upper() for w in effective_msb_bank(store).transfer_words if w)


def has_transfer_words(description: str | None, words: tuple[str, ...]) -> bool:
    text = (description or "").strip().upper()
    return bool(text) and any(text.startswith(w) for w in words)


def _bank_day(txn: Any) -> Any:
    from api.Modules.BankSync.Services.categorize import bank_date_for
    return bank_date_for(txn)


def pair_store(db: Session, store_id: int) -> int:
    """Pair every untagged transfer row of the store with its other
    side. Returns how many pairs were made. Idempotent. Caller
    commits."""
    from api.Modules.Tenancy.Models import Store

    words = transfer_words(db.get(Store, store_id))
    if not words:
        return 0
    rows = [
        r for r in (
            db.query(BankTransaction)
              .filter(
                  BankTransaction.store_id == store_id,
                  BankTransaction.dismissed_at.is_(None),
                  BankTransaction.transfer_pair_id.is_(None),
                  BankTransaction.daily_line_item_id.is_(None),
                  or_(BankTransaction.status.is_(None), BankTransaction.status != "void"),
                  or_(BankTransaction.category_slug.is_(None),
                      BankTransaction.category_slug == ""),
              )
              .order_by(BankTransaction.posted_at, BankTransaction.id)
              .all()
        )
        if int(r.amount_cents or 0) != 0 and has_transfer_words(r.description, words)
    ]
    # Out of one account and into another, same amount, same bank day.
    outs: dict[tuple[Any, int], list[Any]] = defaultdict(list)
    ins: dict[tuple[Any, int], list[Any]] = defaultdict(list)
    for r in rows:
        key = (_bank_day(r), abs(int(r.amount_cents)))
        (outs if int(r.amount_cents) < 0 else ins)[key].append(r)
    made = 0
    for key, debits in outs.items():
        credits = ins.get(key, [])
        for out in debits:
            other = next(
                (c for c in credits
                 if int(c.stripe_bank_account_id) != int(out.stripe_bank_account_id)),
                None,
            )
            if other is None:
                continue
            credits.remove(other)
            for a, b in ((out, other), (other, out)):
                a.category_slug = TRANSFER_SLUG
                a.matched_rule_id = None
                a.transfer_pair_id = int(b.id)
            made += 1
    if made:
        db.flush()
    return made


def release(db: Session, txn: Any) -> None:
    """A person changed or cleared a paired row: the pair goes, the
    other row goes back to Needs you, and the sync leaves both. Does
    nothing for a row that is not paired. Caller commits."""
    pair = int(txn.transfer_pair_id or 0)
    if pair <= 0:
        return
    other = db.get(BankTransaction, pair)
    if (other is not None and int(other.store_id) == int(txn.store_id)
            and int(other.transfer_pair_id or 0) == int(txn.id)):
        if (other.category_slug or "") == TRANSFER_SLUG and other.dismissed_at is None:
            other.category_slug = ""
            other.matched_rule_id = None
        other.transfer_pair_id = NOT_A_PAIR
    txn.transfer_pair_id = NOT_A_PAIR


def account_labels(db: Session, store_id: int, txns: list[Any]) -> dict[int, str]:
    """For each paired row, the label of the account on the other side
    (one query for the page)."""
    from api.Modules.BankSync.Models import StripeBankAccount

    pairs = {int(t.id): int(t.transfer_pair_id) for t in txns
             if int(t.transfer_pair_id or 0) > 0}
    if not pairs:
        return {}
    others = {
        int(o.id): int(o.stripe_bank_account_id) for o in
        db.query(BankTransaction).filter(
            BankTransaction.store_id == store_id,
            BankTransaction.id.in_(list(set(pairs.values()))),
        )
    }
    accounts = {
        int(a.id): a.label for a in
        db.query(StripeBankAccount).filter(StripeBankAccount.store_id == store_id)
    }
    return {
        tid: str(accounts.get(others.get(oid, -1), "") or "")
        for tid, oid in pairs.items() if oid in others
    }
