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

The list lives in code for now; a bank is added by appending to
``MSB_BANKS``. A superadmin page to manage it can follow.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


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


def msb_bank_for_key(key: str | None) -> MsbBank | None:
    return MSB_BANKS.get(str(key or "").strip().lower())


def store_msb_bank(store: Any) -> MsbBank | None:
    """The bank the store picked, or None (none picked, or a key no
    longer in the list)."""
    return msb_bank_for_key(getattr(store, "msb_bank", None) if store else None)


def effective_msb_bank(store: Any) -> MsbBank:
    """The bank whose rules and tags apply: the one picked, else the
    legacy one."""
    return store_msb_bank(store) or LEGACY_BANK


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
    desc = (getattr(txn, "description", "") or "").upper()
    last4 = (getattr(account, "last4", "") or "") if account else ""
    for rule in effective_msb_bank(store).rules:
        if rule.substring not in desc:
            continue
        if not _account_matches(rule, account, store):
            continue
        if rule.target == PER_ACCOUNT_CHARGE:
            return _per_account_slug(last4)
        return rule.target
    return None
