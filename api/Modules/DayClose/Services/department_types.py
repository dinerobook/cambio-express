"""Department types: one list for every retail store, kept in code and
migrations (owner, 2026-12-23: five types to pick from, the superadmin's
page for them removed).

A person picks a ``DepartmentTypeGroup`` (Merchandise, Lottery, Service,
Fuel, Misc). The ``DepartmentType`` rows behind them are the accounting
rules: a key (what a department stores), how its sales count as revenue,
the commission a new department starts with, and

- ``allow_tax`` false: a department of the type is never taxable;
- ``allow_negative_sales`` false: "Negative department" stays off;
- ``book_side``: whether a store's Daily book line for the type sits in
  Sales (``in``) or Tenders (``out``);
- ``book_line``: the built-in place it shows on, if it has one.

``apply_type_rules`` is the one place a department is held to them. A
new type or another word is a migration plus ``DEFAULT_*`` in Models.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import (
    DEFAULT_BOOK_LINES, DEFAULT_COMMISSIONS, DEFAULT_DEPARTMENT_TYPES,
    DEFAULT_TYPE_GROUPS, OUT_SIDE_TYPES, Department, DepartmentType,
    DepartmentTypeGroup,
)


# The accounting rows behind the Lottery type: sold, and paid out.
LOTTERY_TYPES = ("lotto_sell", "lottery_sell", "lotto_cash", "lottery_cash")


class DepartmentTypeError(Exception):
    """A type that cannot be taken; ``status`` is the HTTP code."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def list_types(db: Session) -> list[DepartmentType]:
    return (
        db.query(DepartmentType)
        .order_by(DepartmentType.sort_order, DepartmentType.name)
        .all()
    )


def type_by_key(db: Session, key: str) -> DepartmentType | None:
    return db.query(DepartmentType).filter_by(key=key).first()


def require_type(db: Session, key: str) -> DepartmentType:
    """The type a department names, or a refusal (422)."""
    typ = type_by_key(db, str(key or ""))
    if typ is None:
        raise DepartmentTypeError(f"Unknown department type {key!r}.", 422)
    return typ


def list_groups(db: Session) -> list[DepartmentTypeGroup]:
    return (
        db.query(DepartmentTypeGroup)
        .order_by(DepartmentTypeGroup.sort_order, DepartmentTypeGroup.name)
        .all()
    )


def apply_type_rules(dept: Department, typ: DepartmentType) -> None:
    """Hold a department to its type's rules."""
    if not typ.allow_tax:
        dept.is_taxable = False
        dept.tax_rate = None
    if typ.book_side == "out":
        dept.is_negative_sales = True
    elif not typ.allow_negative_sales:
        dept.is_negative_sales = False


def takes_commission(typ: DepartmentType) -> bool:
    """Whether a department of the type may keep a commission: money
    that is not the store's own sale, coming in. A full sale is income
    already, and prizes paid earn nothing."""
    return (
        typ.revenue_mode in ("commission_only", "pass_through")
        and typ.book_side != "out"
    )


def seed_default_types(db: Session) -> int:
    """Add the starting groups and types a database lacks. A live
    database got them from its migrations (and one deleted there stays
    deleted); this is for a database built without migrations (the
    tests)."""
    groups = {str(k) for (k,) in db.query(DepartmentTypeGroup.key).all()}
    for gkey, gname, example, gorder in DEFAULT_TYPE_GROUPS:
        if gkey not in groups:
            db.add(DepartmentTypeGroup(
                key=gkey, name=gname, example=example, sort_order=gorder,
            ))
    have = {str(k) for (k,) in db.query(DepartmentType.key).all()}
    added = 0
    for key, name, group, mode, tax, inv, neg, margin, order in DEFAULT_DEPARTMENT_TYPES:
        if key in have:
            continue
        db.add(DepartmentType(
            key=key, name=name, group_key=group, revenue_mode=mode,
            allow_tax=tax, default_track_inventory=inv,
            allow_negative_sales=neg, enable_margin=margin, sort_order=order,
            book_side="out" if key in OUT_SIDE_TYPES else "in",
            book_line=DEFAULT_BOOK_LINES.get(key),
            commission_rate=DEFAULT_COMMISSIONS.get(key),
        ))
        added += 1
    db.flush()
    return added


__all__ = [
    "DepartmentTypeError", "apply_type_rules", "list_groups", "list_types",
    "require_type", "seed_default_types", "takes_commission", "type_by_key",
]
