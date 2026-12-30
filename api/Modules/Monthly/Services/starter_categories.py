"""Starting P&L categories by business type (owner, 2026-12-18, Q21/Q22)
— Monthly INVARIANTS "Starting categories".

The superadmin keeps one list per kind of business
(``CategoryTemplate``: System → Starting categories). On Setup →
Categories a store picks ONE OR MORE kinds (a c-store can also do money
services) and gets every category of those lists as its own
``MonthlyPLCategory``, once:

* the union by name (case and spaces ignored), so a name in two lists
  is added once;
* a name the store already has (active) is skipped, so pressing it
  again, or a store that made its own "Rent", adds nothing twice;
* a sub-category goes under its parent: a built-in P&L line's field,
  or the store's category of that name (made first, or already there);
  its half is the parent's.

Every new store with money services is given that list and the list of
its own kind of business (``give_starting_lists``; owner, 2026-12-23).
A shop without them is given nothing: it ticks names of its own kind's
list for its own expenses (RetailPL ``starting_names``).

Changing a list later changes no store: what a store got is its own.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.Monthly.Services.custom_categories import (
    MAX_NAME, SECTIONS, CategoryError, _clean, create_category,
)

# The kinds of business a list is kept for. "msb" is money services
# (a store's business_type msb_hybrid; a c-store may do it too).
TYPES: tuple[str, ...] = ("msb", "cstore", "gas_station", "grocery")


# What only a shop needs of its own kind's list: money services counts
# these on lines it was born with (Cash payroll, Credit card fees ...).
# The bare name alone: one the superadmin put under a line, or put
# sub-categories under, is a category of his own.
_SHOPS_ONLY = frozenset({
    "payroll", "payroll taxes", "credit card fees", "taxes and licenses",
})


class TemplateError(ValueError):
    """A template the list cannot take (422)."""


def _key(name: str) -> str:
    return " ".join((name or "").split()).lower()


def list_templates(db: Session, business_type: str | None = None) -> list[Any]:
    from api.Modules.Monthly.Models import CategoryTemplate

    q = db.query(CategoryTemplate)
    if business_type:
        q = q.filter(CategoryTemplate.business_type == business_type)
    return list(q.order_by(
        CategoryTemplate.business_type, CategoryTemplate.position, CategoryTemplate.id,
    ))


def for_money_services(db: Session) -> list[Any]:
    """Every list as Setup → Categories gives it."""
    every = list_templates(db)
    parents = {(t.business_type, _key(str(t.parent))) for t in every if t.parent}
    return [
        t for t in every
        if t.business_type == "msb" or t.parent
        or _key(str(t.name)) not in _SHOPS_ONLY
        or (t.business_type, _key(str(t.name))) in parents
    ]


def _check(db: Session, business_type: str, section: str, name: str,
           parent: str, but: int | None = None) -> tuple[str, str, str]:
    """The cleaned (section, name, parent), or TemplateError."""
    from api.Modules.Monthly.Services.labels import (
        MONTHLY_LINE_DEFAULTS, MONTHLY_LINE_SECTIONS,
    )
    if business_type not in TYPES:
        raise TemplateError("Pick a kind of business.")
    try:
        text = _clean(name)
    except CategoryError as exc:
        raise TemplateError(str(exc)) from exc
    same = [t for t in list_templates(db, business_type) if t.id != but]
    if any(_key(t.name) == _key(text) for t in same):
        raise TemplateError("This list already has a category with that name.")
    parent = " ".join((parent or "").split())
    if parent:
        if parent in MONTHLY_LINE_DEFAULTS:
            section = "income" if MONTHLY_LINE_SECTIONS[parent] == "Income" else "expense"
        else:
            top = next((t for t in same if _key(t.name) == _key(parent)), None)
            if top is None:
                raise TemplateError("Pick a category of this list to put it under.")
            if top.parent:
                raise TemplateError("A sub-category cannot have its own sub-categories.")
            section = str(top.section)
    if section not in SECTIONS:
        raise TemplateError("Pick income or expense.")
    return section, text, parent


def create_template(db: Session, business_type: str, section: str,
                    name: str, parent: str = "") -> Any:
    from api.Modules.Monthly.Models import CategoryTemplate

    section, text, parent = _check(db, business_type, section, name, parent)
    last = max((int(t.position or 0) for t in list_templates(db, business_type)), default=-1)
    row = CategoryTemplate(
        business_type=business_type, section=section, name=text, parent=parent,
        position=last + 1,
    )
    db.add(row)
    db.flush()
    return row


def update_template(db: Session, row: Any, section: str, name: str, parent: str = "") -> Any:
    old = str(row.name)
    section, text, parent = _check(
        db, str(row.business_type), section, name, parent, but=int(row.id))
    if parent and _key(parent) == _key(old):
        raise TemplateError("A category cannot sit under itself.")
    # Its sub-categories follow a new name, and a new half.
    for t in list_templates(db, str(row.business_type)):
        if t.id != row.id and _key(t.parent) == _key(old):
            if parent:
                raise TemplateError("A category with sub-categories stays at the top.")
            t.parent = text
            t.section = section
    row.section, row.name, row.parent = section, text, parent
    db.flush()
    return row


def delete_template(db: Session, row: Any) -> None:
    """Delete one; its sub-categories go with it. No store changes."""
    for t in list_templates(db, str(row.business_type)):
        if t.id != row.id and _key(t.parent) == _key(str(row.name)):
            db.delete(t)
    db.delete(row)
    db.flush()


def give_starting_lists(db: Session, store_id: int, business_type: str) -> None:
    """A new store's first categories: the money services' and its own
    kind's, at a store with money services. A shop picks its names from
    its own list (RetailPL ``add_starting``). Caller commits."""
    from api.Modules.Billing.Services.feature_flags import module_on
    if not module_on(db, store_id, "module_money_services"):
        return
    apply(db, store_id, ["msb", *([business_type] if business_type in TYPES else [])])


@dataclass
class Applied:
    added: list[str]
    skipped: int


def apply(db: Session, store_id: int, types: list[str]) -> Applied:
    """Give the store every category of the picked lists it does not
    have yet. Caller commits (and audits)."""
    from api.Modules.Monthly.Services.custom_categories import store_categories
    from api.Modules.Monthly.Services.labels import MONTHLY_LINE_DEFAULTS

    picked = [t for t in TYPES if t in set(types)]
    if not picked:
        raise TemplateError("Pick at least one kind of business.")
    templates = [t for t in for_money_services(db) if t.business_type in picked]
    have = {
        _key(c.name): c for c in store_categories(db, store_id, include_archived=False)
    }
    added: list[str] = []
    skipped = 0
    seen: set[str] = set()
    # Top level first, so a sub-category finds its parent.
    for t in sorted(templates, key=lambda x: bool(x.parent and x.parent not in MONTHLY_LINE_DEFAULTS)):
        k = _key(t.name)
        if k in seen:
            continue
        seen.add(k)
        if k in have:
            skipped += 1
            continue
        parent: str | None = None
        if t.parent:
            if t.parent in MONTHLY_LINE_DEFAULTS:
                parent = str(t.parent)
            else:
                top = have.get(_key(t.parent))
                if top is None or top.parent:
                    skipped += 1
                    continue
                parent = top.slug
        try:
            row = create_category(db, store_id, str(t.name)[:MAX_NAME], str(t.section), parent)
        except CategoryError:
            skipped += 1
            continue
        have[k] = row
        added.append(str(row.name))
    return Applied(added=added, skipped=skipped)
