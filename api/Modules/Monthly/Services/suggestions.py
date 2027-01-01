"""What a bank row to review probably is: Reconcile's "Last time"
(BankSync `engine.answers`; Monthly INVARIANTS "Suggestions").

Read-only: nothing is tagged until a person accepts (one row, or the
ones shown). One source, **history**: the store tagged a row with
the same words before (the description without its numbers, the way
"Make a rule" reads it: "SQUARE INC 8834412" and "SQUARE INC 9921"
are the same payee) and money going the same way: the newest such
tag. Platform rule templates were a second source until they were
removed (owner, 2026-12-04: a store's rules are its own).

A suggestion is offered only when the store may pick that category
(`is_valid_bank_category`). Last time a vendor's invoice: nothing is
offered, this one is an invoice's too and not what it was before that.
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

# How far back the store's own tags are read.
HISTORY_DAYS = 400

_DATE = re.compile(r"\b\d{1,4}[/:.-]\d{1,2}([/:.-]\d{1,4})?\b")
_HAS_DIGIT = re.compile(r"\S*\d\S*")
_SEPARATORS = re.compile(r"[#*|_]+")
_SPACES = re.compile(r"\s+")
_TRAILING = re.compile(r"[\s\-–—:,.]+$")


def description_words(description: str | None) -> str:
    """The description without what changes every time (dates,
    reference numbers, card suffixes), upper-cased — the same reading
    as the SPA's `matchTextFromDescription`. Falls back to the whole
    description when nothing but numbers is left."""
    raw = (description or "").strip()
    text = _DATE.sub(" ", raw)
    text = _HAS_DIGIT.sub(" ", text)
    text = _SEPARATORS.sub(" ", text)
    text = _TRAILING.sub("", _SPACES.sub(" ", text).strip())
    return (text or raw).upper()


def _key(t: Any) -> tuple[str, bool]:
    return description_words(t.description), int(t.amount_cents or 0) > 0


def suggestions_for(
    db: Session, store_id: int, txns: list[Any],
) -> dict[int, tuple[str, str]]:
    """``{txn_id: (slug, "history")}`` for the rows given (rows to
    review): the store's own newest tag for the same words. (Platform
    rule templates were a second source until they were removed,
    2026-12-04.)"""
    from api.Core.Clock import utc_now
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.categories import (
        ONLY_A_LINK, is_valid_bank_category,
    )

    if not txns:
        return {}
    valid: dict[str, bool] = {}

    def ok(slug: str) -> bool:
        if slug not in valid:
            valid[slug] = bool(slug) and is_valid_bank_category(db, slug, store_id)
        return valid[slug]

    wanted = {_key(t) for t in txns}
    since = utc_now() - timedelta(days=HISTORY_DAYS)
    history: dict[tuple[str, bool], str] = {}
    tagged = (
        db.query(BankTransaction)
          .filter(
              BankTransaction.store_id == store_id,
              BankTransaction.category_slug.isnot(None),
              BankTransaction.category_slug != "",
              BankTransaction.dismissed_at.is_(None),
              BankTransaction.posted_at >= since,
          )
          .order_by(BankTransaction.posted_at.desc(), BankTransaction.id.desc())
    )
    for t in tagged:
        k = _key(t)
        if k not in wanted or k in history:
            continue
        slug = str(t.category_slug)
        if slug in ONLY_A_LINK or ok(slug):
            history[k] = "" if slug in ONLY_A_LINK else slug

    out: dict[int, tuple[str, str]] = {}
    for t in txns:
        slug = history.get(_key(t))
        if slug:
            out[int(t.id)] = (slug, "history")
    return out
