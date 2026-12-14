"""Built-in (platform-managed) bank rules + slug predicates.

Two related pieces of "what does a bank-transaction's
category_slug mean?" logic:

  - `match_builtin_bank_rule(txn, account, store)`
    Platform-defined rules that fire after the operator's own
    `BankRule` rows: the rules of the bank the store picked for its
    money services (`msb_banks.MSB_BANKS`; none picked = Nizari's,
    as before the setting existed).
  - `is_bank_charge_slug(slug)`
    Single source of truth for "is this slug part of the
    bank-charges family?" — used by the P&L feed and the
    breakdown helper.

Per CLAUDE.md "Bank-charge automation": built-ins NEVER auto-post
to the daily book (`post_to_daily=False` at the call site).
Adding a new built-in rule = adding a `BankRule` to its bank in
`msb_banks.py`.
"""
from typing import Any


def _legacy_rules() -> list[tuple[str, str, str]]:
    from api.Modules.BankSync.Services.msb_banks import LEGACY_BANK
    return [(r.substring, r.legacy_last4, r.target) for r in LEGACY_BANK.rules]


# The rules a store with no money services bank picked gets, as
# (description substring, account last4 or "", target): Nizari's, as
# before the setting existed. The rules themselves live per bank in
# `msb_banks.py`; this view is what older callers and tests read.
BUILTIN_BANK_RULES: list[tuple[str, str, str]] = _legacy_rules()


def match_builtin_bank_rule(
    txn: Any, account: Any, store: Any = None,
) -> str | None:
    """Return the tag the store's built-in bank rules give ``txn``, or
    None if nothing matches.

    The rules come from the bank the store picked for its money
    services (``msb_banks``); a store that picked none gets the rules
    every store had before (Nizari's). Description substring is
    case-insensitive; a rule limited to the MSB account fires only on
    that account; the per-account target resolves to
    ``bank_charge_<last4>``.
    """
    from api.Modules.BankSync.Services.msb_banks import match_bank_rule
    return match_bank_rule(txn, account, store)


def is_bank_charge_slug(slug: str | None) -> bool:
    """True for any bank-charge category slug — generic or
    per-account (`bank_charge_210`, `bank_charge_230`, or any
    future `bank_charge_<last4>`).

    Single source of truth for "is this a bank-charge slug" used
    by the P&L feed and the breakdown helper.
    """
    if not slug:
        return False
    return slug == "bank_charge" or slug.startswith("bank_charge_")


def builtin_substrings(store: Any = None) -> set[str]:
    """Return the set of description substrings used by the store's
    built-in rules. Useful for the rule-conflict UI (warning the
    operator that their custom rule overlaps a built-in)."""
    from api.Modules.BankSync.Services.msb_banks import effective_msb_bank
    return {r.substring for r in effective_msb_bank(store).rules}
