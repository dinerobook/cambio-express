"""A store's own P&L categories (`MonthlyPLCategory`, owner
2026-11-27: as many as it likes) — Monthly INVARIANTS "Store
categories".

Only with the Transactions tab on (`pl_transactions`): off, the
store has none (none offered, none counted). A bank row goes on one
with the slug ``plc_<id>``; the month counts their signed sum
by their booking day, in the category's half of the P&L.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

PREFIX = "plc_"
SECTIONS = ("income", "expense")
MAX_NAME = 60


class CategoryError(ValueError):
    """A name that is empty, too long or already taken."""


def category_id(slug: str | None) -> int | None:
    """The category id a ``plc_<id>`` slug names, else None."""
    if not slug or not slug.startswith(PREFIX):
        return None
    tail = slug[len(PREFIX):]
    return int(tail) if tail.isdigit() else None


def enabled(db: Session, store_id: int) -> bool:
    from api.Modules.Monthly.Services.ledger import pl_transactions_enabled
    return pl_transactions_enabled(db, store_id)


def store_categories(
    db: Session, store_id: int, *, include_archived: bool = True,
) -> list[Any]:
    from api.Modules.Monthly.Models import MonthlyPLCategory

    q = db.query(MonthlyPLCategory).filter(MonthlyPLCategory.store_id == store_id)
    if not include_archived:
        q = q.filter(MonthlyPLCategory.archived_at.is_(None))
    return list(q.order_by(MonthlyPLCategory.section.desc(), MonthlyPLCategory.name))


def _clean(name: str) -> str:
    text = " ".join((name or "").split())
    if not text:
        raise CategoryError("Give the category a name.")
    if len(text) > MAX_NAME:
        raise CategoryError(f"Keep the name to {MAX_NAME} characters.")
    return text


def _taken(db: Session, store_id: int, name: str, but: int | None = None) -> bool:
    return any(
        c.name.lower() == name.lower() and c.id != but and c.archived_at is None
        for c in store_categories(db, store_id)
    )


def parent_section(db: Session, store_id: int, parent: str) -> str:
    """The section a sub-category under ``parent`` counts in: a
    built-in line's half of the P&L, or the store category's. Raises
    CategoryError when ``parent`` cannot hold a sub-category (two
    levels only: a sub-category never has its own)."""
    from api.Modules.Monthly.Services.labels import (
        MONTHLY_LINE_DEFAULTS, MONTHLY_LINE_SECTIONS,
    )
    from api.Modules.Monthly.Services.monthly import BELOW_NET_FIELDS

    if parent in BELOW_NET_FIELDS:
        raise CategoryError("Money taken out has no sub-categories.")
    if parent in MONTHLY_LINE_DEFAULTS:
        return "income" if MONTHLY_LINE_SECTIONS[parent] == "Income" else "expense"
    cid = category_id(parent)
    row = find_category(db, store_id, cid) if cid is not None else None
    if row is None or row.archived_at is not None:
        raise CategoryError("Pick a category to put it under.")
    if row.parent:
        raise CategoryError("A sub-category cannot have its own sub-categories.")
    return str(row.section)


def create_category(
    db: Session, store_id: int, name: str, section: str,
    parent: str | None = None,
) -> Any:
    """A store category, or with ``parent`` a sub-category under a
    built-in line or one of the store's categories (its section is
    the parent's, whatever ``section`` says)."""
    from api.Modules.Monthly.Models import MonthlyPLCategory

    text = _clean(name)
    parent = (parent or "").strip() or None
    if parent is not None:
        section = parent_section(db, store_id, parent)
    if section not in SECTIONS:
        raise CategoryError("Pick income or expense.")
    if _taken(db, store_id, text):
        raise CategoryError("The store already has a category with that name.")
    row = MonthlyPLCategory(store_id=store_id, name=text, section=section, parent=parent)
    db.add(row)
    db.flush()
    return row


def find_category(db: Session, store_id: int, cat_id: int) -> Any | None:
    from api.Modules.Monthly.Models import MonthlyPLCategory

    row = db.get(MonthlyPLCategory, cat_id)
    return row if row is not None and int(row.store_id) == store_id else None


def rename_category(db: Session, row: Any, name: str) -> Any:
    text = _clean(name)
    if _taken(db, int(row.store_id), text, but=int(row.id)):
        raise CategoryError("The store already has a category with that name.")
    row.name = text
    return row


def in_use(db: Session, store_id: int) -> dict[int, int]:
    """``{category id: bank rows and daily entries on it}``, ever."""
    from api.Modules.BankSync.Models import BankTransaction

    out: dict[int, int] = {}
    for slug, n in db.query(
        BankTransaction.category_slug, func.count(BankTransaction.id),
    ).filter(
        BankTransaction.store_id == store_id,
        BankTransaction.category_slug.like(f"{PREFIX}%"),
    ).group_by(BankTransaction.category_slug):
        cid = category_id(str(slug))
        if cid is not None:
            out[cid] = int(n)
    # Daily entries put on one (`entry_categories.py`) count too.
    from api.Modules.DailyBook.Models import DailyLineItem
    for slug, n in db.query(
        DailyLineItem.pl_category, func.count(DailyLineItem.id),
    ).filter(
        DailyLineItem.store_id == store_id,
        DailyLineItem.pl_category.like(f"{PREFIX}%"),
    ).group_by(DailyLineItem.pl_category):
        cid = category_id(str(slug))
        if cid is not None:
            out[cid] = out.get(cid, 0) + int(n)
    return out


@dataclass
class CustomLine:
    id: int
    slug: str
    name: str
    section: str
    amount: float
    # A sub-category's parent (a built-in field or ``plc_<id>``) and
    # its name; "" at the top level. Display only: the line counts on
    # its own.
    parent: str = ""
    parent_name: str = ""
    # What its rows come to, when it has any, and whether a person's
    # own figure counts instead (`own_figures.py`).
    auto: float | None = None
    own: bool = False


def custom_lines_for_month(
    db: Session, store_id: int, year: int, month: int,
) -> list[CustomLine]:
    """The month's figure for every store category with rows on it
    (by booking day; dismissed and void rows count nowhere), signed by
    its half: a refund lowers it. Empty with the switch off."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.charges import month_clauses

    if not enabled(db, store_id):
        return []
    sums = {
        str(slug): int(cents or 0)
        for slug, cents in db.query(
            BankTransaction.category_slug,
            func.coalesce(func.sum(BankTransaction.amount_cents), 0),
        ).filter(
            BankTransaction.store_id == store_id,
            BankTransaction.category_slug.like(f"{PREFIX}%"),
            BankTransaction.amount_cents != 0,
            *month_clauses(year, month, by_booking_day=True),
        ).group_by(BankTransaction.category_slug)
    }
    cats = store_categories(db, store_id)
    names = parent_names(db, store_id, cats)
    return [
        CustomLine(
            id=int(c.id), slug=c.slug, name=str(c.name), section=str(c.section),
            amount=(sums[c.slug] if c.section == "income" else -sums[c.slug]) / 100.0,
            parent=str(c.parent or ""), parent_name=names.get(c.slug, ""),
        )
        for c in cats
        if c.slug in sums
    ]


def parent_names(db: Session, store_id: int, cats: list[Any]) -> dict[str, str]:
    """``{sub-category slug: its parent's name}`` (the store's name for
    a built-in line, or the parent category's)."""
    subs = [c for c in cats if c.parent]
    if not subs:
        return {}
    from api.Modules.Monthly.Services.labels import line_label, resolved_line_labels
    by_slug = {x.slug: str(x.name) for x in cats}
    labels = resolved_line_labels(db, store_id)
    return {
        c.slug: by_slug.get(str(c.parent)) or line_label(labels, str(c.parent))
        for c in subs
    }


def category_options(db: Session, store_id: int) -> list[tuple[str, str]]:
    """The store's categories for the bank picker: every active one,
    plus an archived one rows are still on (so they keep a name)."""
    if not enabled(db, store_id):
        return []
    used = in_use(db, store_id)
    cats = store_categories(db, store_id)
    return [
        (c.slug, option_name(db, store_id, c, cats) + (" (archived)" if c.archived_at else ""))
        for c in cats
        if c.archived_at is None or int(c.id) in used
    ]


def option_name(db: Session, store_id: int, c: Any, cats: list[Any]) -> str:
    """A category's name in a picker: a sub-category reads
    "Utilities › Electricity", so the picker says where it counts."""
    if not c.parent:
        return str(c.name)
    return f"{parent_names(db, store_id, [*cats, c]).get(c.slug, '')} › {c.name}"
