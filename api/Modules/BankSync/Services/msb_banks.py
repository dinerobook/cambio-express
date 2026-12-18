"""The banks a store's money services can run through (Store settings
→ Money services → Bank for money services).

The bank a store picks (``Store.msb_bank``) says two things:

- how many accounts the store should connect, and what each one is
  for (``accounts``);
- which built-in bank rules tag its charges (``rules``), and which
  fixed bank charge tags its picker shows (``charge_tags``).

A store that has picked no bank (NULL) keeps exactly what every store
had before the setting existed: the Nizari rules and the ••0210 /
••0230 tags (``LEGACY_BANK``). So nothing changes for anyone until a
bank is picked.

The banks in code (``MSB_BANKS``) are the defaults. The superadmin
adds and edits banks from System → Banks (table ``bank_catalog``): a
row with the key of a bank in code replaces it, a row with a new key
adds one. ``catalog(db)`` is the one list every reader uses.

A store can turn each of its bank's rules off (``rules_off``), and
after a bank change the new bank's rules apply only from the day it
picked (``Store.msb_bank_since``): older rows keep their answers.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session, object_session


# A rule's account condition. "" = any account; "msb" = the store's MSB
# account (``Store.msb_bank_account_id``) — or, while none is picked,
# an account ending in ``legacy_last4``, which is how the rule matched
# before the setting existed.
ANY_ACCOUNT = ""
MSB_ACCOUNT = "msb"

# Sentinel target resolved to ``bank_charge_<last4>`` by the matcher,
# so the operator sees which account each charge hit.
PER_ACCOUNT_CHARGE = "bank_charge_per_account"


@dataclass(frozen=True)
class BankRule:
    """Description substring (case-insensitive), the account it must
    hit, and the tag it gives."""

    substring: str
    account: str = ANY_ACCOUNT
    target: str = PER_ACCOUNT_CHARGE
    legacy_last4: str = ""


@dataclass(frozen=True)
class MsbBank:
    key: str
    name: str
    # What each account the store should connect is for, in order. Its
    # length is how many accounts to connect.
    accounts: tuple[str, ...]
    rules: tuple[BankRule, ...] = ()
    # Fixed bank charge tags offered in the bank tag picker (on top of
    # one per connected account, which every store gets).
    charge_tags: tuple[str, ...] = ()
    # How a transfer between the store's own accounts starts on the
    # bank line (upper case). Two such rows, out of one account and
    # into another for the same amount on the same day, pair up as a
    # transfer that counts nothing (BankSync `transfers.py`).
    transfer_words: tuple[str, ...] = ()


_NIZARI_RULES: tuple[BankRule, ...] = (
    # The remote deposit fee only ever hits the MSB account.
    BankRule("REMOTE DEPOSIT FEE", MSB_ACCOUNT, legacy_last4="0230"),
    BankRule("BELOW AVG BAL FEE"),
    BankRule("CHECK DEPOSIT FEE"),
    BankRule("MSB MONTHLY FEE"),
    BankRule("MONTHLY SERVICE FEE"),
    BankRule("MSB W/D FEE"),
)

NIZARI = MsbBank(
    key="nizari",
    name="Nizari Progressive Federal Credit Union",
    accounts=("Operating account", "MSB account"),
    rules=_NIZARI_RULES,
    charge_tags=("bank_charge_210", "bank_charge_230"),
    # Owner, 2026-12-16: a move between ••0210 and ••0230 reads
    # "PC CU TRANSFER ..." on both sides, the same day.
    transfer_words=("PC CU TRANSFER",),
)

OTHER = MsbBank(
    key="other",
    name="Another bank",
    accounts=("MSB account",),
)

MSB_BANKS: dict[str, MsbBank] = {b.key: b for b in (NIZARI, OTHER)}

# What a store with no bank picked gets: what every store had before
# the setting existed.
LEGACY_BANK = NIZARI


# ── The catalog: code defaults + the superadmin's rows ───────

_CACHE = "msb_bank_catalog"


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
def _forget_catalog(session: Session) -> None:
    """The catalog is read once per transaction (a sync matches many
    rows); a commit or rollback forgets it, so an edit is seen next."""
    session.info.pop(_CACHE, None)


def _json_list(raw: Any) -> list[Any]:
    try:
        value = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _words(value: Any) -> str:
    return " ".join(str(value or "").split()).upper()


def bank_from_row(row: Any) -> MsbBank:
    """A ``bank_catalog`` row as a bank. Rules keep the legacy account
    ending of the code bank's rule with the same words, so a store that
    never picked an MSB account still matches as before."""
    base = MSB_BANKS.get(str(row.key))
    legacy = {r.substring: r.legacy_last4 for r in base.rules} if base else {}
    rules: list[BankRule] = []
    for item in _json_list(row.rules):
        if not isinstance(item, dict):
            continue
        words = _words(item.get("words"))
        if not words or any(r.substring == words for r in rules):
            continue
        rules.append(BankRule(
            words,
            MSB_ACCOUNT if item.get("msb_only") else ANY_ACCOUNT,
            legacy_last4=legacy.get(words, ""),
        ))
    accounts = tuple(
        str(a).strip() for a in _json_list(row.accounts) if str(a).strip()
    )
    return MsbBank(
        key=str(row.key),
        name=str(row.name),
        accounts=accounts or ("MSB account",),
        rules=tuple(rules),
        charge_tags=base.charge_tags if base else (),
        transfer_words=tuple(
            w for w in (_words(x) for x in _json_list(row.transfer_words)) if w
        ),
    )


def catalog(db: Session | None = None) -> dict[str, MsbBank]:
    """Every bank a store can pick, by key: the code defaults with the
    superadmin's rows over them. Without a session, the defaults."""
    if db is None:
        return dict(MSB_BANKS)
    cached = db.info.get(_CACHE)
    if cached is not None:
        return dict(cached)
    from api.Modules.BankSync.Models import BankCatalog
    banks = dict(MSB_BANKS)
    for row in db.query(BankCatalog).order_by(BankCatalog.id).all():
        banks[str(row.key)] = bank_from_row(row)
    db.info[_CACHE] = banks
    return dict(banks)


def forget_catalog(db: Session) -> None:
    db.info.pop(_CACHE, None)


def _session(store: Any) -> Session | None:
    try:
        return object_session(store) if store is not None else None
    except Exception:  # not a mapped object (a test stand-in)
        return None


def msb_bank_for_key(key: str | None, db: Session | None = None) -> MsbBank | None:
    return catalog(db).get(str(key or "").strip().lower())


def store_msb_bank(store: Any) -> MsbBank | None:
    """The bank the store picked, or None (none picked, or a key no
    longer in the list)."""
    return msb_bank_for_key(
        getattr(store, "msb_bank", None) if store else None, _session(store),
    )


def effective_msb_bank(store: Any) -> MsbBank:
    """The bank whose rules and tags apply: the one picked, else the
    legacy one (as the superadmin keeps it)."""
    picked = store_msb_bank(store)
    if picked is not None:
        return picked
    return catalog(_session(store)).get(LEGACY_BANK.key, LEGACY_BANK)


def rules_off(store: Any) -> set[str]:
    """The words of the bank rules this store turned off."""
    raw = getattr(store, "msb_bank_rules_off", None) if store else None
    return {_words(w) for w in _json_list(raw) if _words(w)}


def set_rule_on(store: Any, words: str, on: bool) -> None:
    """Turn one of the store's bank rules on or off. Raises ValueError
    for words that are not one of its bank's rules."""
    words = _words(words)
    if words not in {r.substring for r in effective_msb_bank(store).rules}:
        raise ValueError("That is not one of your bank's rules.")
    off = rules_off(store)
    if on:
        off.discard(words)
    else:
        off.add(words)
    store.msb_bank_rules_off = json.dumps(sorted(off)) if off else None


def rules_since(store: Any) -> date | None:
    return getattr(store, "msb_bank_since", None) if store else None


def _per_account_slug(last4: str) -> str | None:
    """``bank_charge_<last4>``, leading zeros stripped (the historic
    210 / 230 convention). None without a last4: better no tag than
    a phantom one."""
    if not last4:
        return None
    return f"bank_charge_{last4.lstrip('0') or last4}"


def _account_matches(rule: BankRule, account: Any, store: Any) -> bool:
    if rule.account != MSB_ACCOUNT:
        return True
    picked = getattr(store, "msb_bank_account_id", None) if store else None
    if picked:
        return account is not None and getattr(account, "id", None) == picked
    last4 = (getattr(account, "last4", "") or "") if account else ""
    return bool(rule.legacy_last4) and last4 == rule.legacy_last4


def match_bank_rule(txn: Any, account: Any, store: Any = None) -> str | None:
    """The tag the store's bank rules give ``txn``, or None."""
    since = rules_since(store)
    if since is not None:
        from api.Modules.BankSync.Services.categorize import bank_date_for
        day = bank_date_for(txn)
        if day is not None and day < since:
            return None
    desc = (getattr(txn, "description", "") or "").upper()
    last4 = (getattr(account, "last4", "") or "") if account else ""
    off = rules_off(store)
    for rule in effective_msb_bank(store).rules:
        if rule.substring in off or rule.substring not in desc:
            continue
        if not _account_matches(rule, account, store):
            continue
        if rule.target == PER_ACCOUNT_CHARGE:
            return _per_account_slug(last4)
        return rule.target
    return None
