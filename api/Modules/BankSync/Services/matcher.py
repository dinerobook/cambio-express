"""BankRule matching engine.

Two pure-ish helpers that own the "does this rule fire on this
transaction?" decision:

  - `rule_matches(rule, txn)` — pure function over field
    comparisons. No DB. Works against transient (un-persisted)
    rule rows because SQLAlchemy column defaults only fire on
    insert: `rule.enabled` is None on a freshly-constructed
    rule, treated as True so the operator can preview a match
    before saving.

  - `find_matching_rule(db, store_id, txn)` — first enabled rule
    (lowest priority first) that matches `txn`. None when nothing
    applies.

Match conditions on `BankRule`:
  - description: regex (case-insensitive) / contains / starts_with
    / ends_with / equals (lowercase comparisons for the non-regex
    variants). `DESC_MATCH_TYPES` is the canonical list — the
    request schema and the SPA's dropdown must agree with it.
    Invalid regex → no-match (avoid blowing up the sync).
  - sign filter: credit (amount > 0) / debit (amount <= 0).
  - amount range: min/max as absolute cents.
  - account filter: optional `stripe_bank_account_id` pin.

Conditions left unset are treated as "any" — the rule still
fires on a transaction that doesn't pin them.
"""
import re
from typing import Any

from sqlalchemy.orm import Session


DESC_MATCH_TYPES: tuple[str, ...] = (
    "contains", "starts_with", "ends_with", "equals", "regex",
)


def rule_matches(rule: Any, txn: Any) -> bool:
    """Pure predicate: does `rule` fire on `txn`?

    Disabled rules (`rule.enabled is False`) never match.
    `enabled is None` on a transient row counts as True so
    operators can preview matches before saving.
    """
    if rule.enabled is False:
        return False

    # Description match.
    if rule.desc_match_type and rule.desc_match_value:
        desc = (txn.description or "")
        val = rule.desc_match_value
        mt = rule.desc_match_type
        if mt == "regex":
            try:
                if not re.search(val, desc, re.IGNORECASE):
                    return False
            except re.error:
                # Bad regex — refuse to match rather than crash
                # the sync.
                return False
        else:
            d = desc.lower()
            v = val.lower()
            if mt == "contains" and v not in d:
                return False
            if mt == "starts_with" and not d.startswith(v):
                return False
            if mt == "ends_with" and not d.endswith(v):
                return False
            if mt == "equals" and d != v:
                return False

    # Sign filter — debit at or below zero, credit above.
    if rule.sign_filter == "credit" and (txn.amount_cents or 0) < 0:
        return False
    if rule.sign_filter == "debit" and (txn.amount_cents or 0) >= 0:
        return False

    # Amount range — both bounds use absolute cents so a -210 cent
    # debit checks against |amount|=210.
    abs_cents = abs(txn.amount_cents or 0)
    if (
        rule.amount_min_cents is not None
        and abs_cents < rule.amount_min_cents
    ):
        return False
    if (
        rule.amount_max_cents is not None
        and abs_cents > rule.amount_max_cents
    ):
        return False

    # Account filter — pin the rule to one connected account.
    if (
        rule.account_filter_id
        and rule.account_filter_id != txn.stripe_bank_account_id
    ):
        return False

    return True


def enabled_rules(db: Session, store_id: int) -> list[Any]:
    """The store's rules that are on, in the order they are asked.
    Tie-break on `id` so the order is deterministic when two rules
    share a priority. A rule that puts rows on a business the store has
    switched off waits, and stops no other rule."""
    from api.Modules.BankSync.Models import BankRule
    from api.Modules.BankSync.Services.categories import (
        businesses, slug_is_on,
    )
    rules = (
        db.query(BankRule)
          .filter_by(store_id=store_id, enabled=True)
          .order_by(BankRule.priority.asc(), BankRule.id.asc())
          .all()
    )
    if not rules:
        return []
    does = businesses(db, store_id)
    return [r for r in rules if slug_is_on(str(r.target_kind), does)]


def find_matching_rule(
    db: Session, store_id: int, txn: Any, rules: list[Any] | None = None,
) -> Any:
    """First enabled rule (lowest priority first) that matches
    `txn` for the given store. None when no rule applies. A caller
    with many rows passes `enabled_rules` once."""
    for rule in enabled_rules(db, store_id) if rules is None else rules:
        if rule_matches(rule, txn):
            return rule
    return None
