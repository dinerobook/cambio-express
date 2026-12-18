"""The superadmin's list of banks (System → Banks, owner 2026-12-18,
Q28): add a bank with its accounts, transfer words and rules, so
stores pick it in Money services the way they pick Nizari.

The banks in code (``msb_banks.MSB_BANKS``) come with the software:
an edit saves a ``bank_catalog`` row with the same key that replaces
it, and "Reset" deletes that row. A bank added here is only a row;
it can be deleted while no store has picked it. Readers never touch
the table: they go through ``msb_banks.catalog``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.BankSync.Models import BankCatalog
from api.Modules.BankSync.Services.msb_banks import (
    MSB_BANKS, MSB_ACCOUNT, MsbBank, catalog, forget_catalog,
)

_KEY = re.compile(r"^[a-z0-9_]{2,40}$")


class BankInUse(Exception):
    """A bank a store picked cannot be deleted."""


@dataclass(frozen=True)
class RuleIn:
    words: str
    msb_only: bool = False


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def make_key(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", _clean(name).lower()).strip("_")
    return key[:40]


def store_counts(db: Session) -> dict[str, int]:
    from api.Modules.Tenancy.Models import Store
    rows = (
        db.query(Store.msb_bank, func.count(Store.id))
          .filter(Store.msb_bank.isnot(None))
          .group_by(Store.msb_bank)
          .all()
    )
    return {str(k): int(n) for k, n in rows}


def edited_keys(db: Session) -> set[str]:
    return {str(k) for (k,) in db.query(BankCatalog.key).all()}


def _row(db: Session, key: str) -> BankCatalog | None:
    return db.query(BankCatalog).filter(BankCatalog.key == key).one_or_none()


def _write(
    row: BankCatalog, name: str, accounts: list[str],
    transfer_words: list[str], rules: list[RuleIn],
) -> None:
    name = _clean(name)
    if len(name) < 2:
        raise ValueError("Give the bank a name.")
    accounts = [_clean(a) for a in accounts if _clean(a)]
    if not accounts:
        raise ValueError("List at least one account the store connects.")
    words_seen: set[str] = set()
    rule_rows = []
    for r in rules:
        words = _clean(r.words).upper()
        if len(words) < 2:
            raise ValueError("Each rule needs the words on the bank line.")
        if words in words_seen:
            raise ValueError(f"The rule {words!r} is listed twice.")
        words_seen.add(words)
        rule_rows.append({"words": words, "msb_only": bool(r.msb_only)})
    transfer = sorted({_clean(w).upper() for w in transfer_words if _clean(w)})
    row.name = name
    row.accounts = json.dumps(accounts)
    row.transfer_words = json.dumps(transfer)
    row.rules = json.dumps(rule_rows)


def add_bank(
    db: Session, *, key: str, name: str, accounts: list[str],
    transfer_words: list[str], rules: list[RuleIn],
) -> MsbBank:
    """A new bank. Raises ValueError for a bad or taken key."""
    key = (key or make_key(name)).strip().lower()
    if not _KEY.match(key):
        raise ValueError("Use 2 to 40 letters, numbers or _ for the bank's key.")
    if key in catalog(db):
        raise ValueError("A bank with that key is already in the list.")
    row = BankCatalog(key=key)
    _write(row, name, accounts, transfer_words, rules)
    db.add(row)
    db.flush()
    forget_catalog(db)
    return catalog(db)[key]


def edit_bank(
    db: Session, key: str, *, name: str, accounts: list[str],
    transfer_words: list[str], rules: list[RuleIn],
) -> MsbBank:
    """Edit a bank (a built-in one is replaced by a row). Raises
    LookupError for a bank not in the list."""
    if key not in catalog(db):
        raise LookupError(key)
    row = _row(db, key)
    if row is None:
        row = BankCatalog(key=key)
        db.add(row)
    _write(row, name, accounts, transfer_words, rules)
    db.flush()
    forget_catalog(db)
    return catalog(db)[key]


def remove_bank(db: Session, key: str) -> str:
    """Reset a built-in bank to how it came, or delete an added one.
    Returns "reset" or "deleted". Raises LookupError for a bank not in
    the list (or a built-in one with nothing to reset) and BankInUse
    for an added bank a store picked."""
    row = _row(db, key)
    if key in MSB_BANKS:
        if row is None:
            raise LookupError(key)
        db.delete(row)
        db.flush()
        forget_catalog(db)
        return "reset"
    if row is None:
        raise LookupError(key)
    if store_counts(db).get(key):
        raise BankInUse(key)
    db.delete(row)
    db.flush()
    forget_catalog(db)
    return "deleted"


def rule_dicts(bank: MsbBank) -> list[dict[str, object]]:
    return [
        {"words": r.substring, "msb_only": r.account == MSB_ACCOUNT}
        for r in bank.rules
    ]
