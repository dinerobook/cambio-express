"""Department types: one list for every retail store, kept by the
superadmin (owner, 2026-12-10: "Department Types … no hardcoded enums",
"Sirf superadmin, sab stores ke liye").

A type is a key (what a department stores, never changed once made), a
name, the picker group it sits in, how its sales count as revenue, a
commission rate, and four rules for the department form:

- ``allow_tax`` false: a department of the type is never taxable;
- ``default_track_inventory``: a new department starts with it;
- ``allow_negative_sales`` false: "Is negative sales" stays off;
- ``enable_margin`` false: no retail margin is kept;
- ``book_side``: whether a store's Daily book line for the type sits in
  Sales (``in``) or Tenders (``out``). It decides where the line is
  made (StoreBook ``type_lines``); a line made already stays where it
  is, with its money.

``apply_type_rules`` is the one place a department is held to them.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import (
    BOOK_SIDES, DEFAULT_DEPARTMENT_TYPES, OUT_SIDE_TYPES, REVENUE_MODES,
    TYPE_GROUPS, Department, DepartmentType,
)


class DepartmentTypeError(Exception):
    """A refused change to the type list; ``status`` is the HTTP code."""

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


def keys_by_group(db: Session) -> dict[str, tuple[str, ...]]:
    """{group: (type keys in it)} — the Modisoft import's groups."""
    out: dict[str, list[str]] = {g: [] for g in TYPE_GROUPS}
    for t in list_types(db):
        out.setdefault(str(t.group_key), []).append(str(t.key))
    return {g: tuple(keys) for g, keys in out.items()}


def _key_from_name(db: Session, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24] or "type"
    key, n = base, 2
    while type_by_key(db, key) is not None:
        key = f"{base[:24]}_{n}"
        n += 1
    return key


def _check(fields: dict[str, Any]) -> None:
    if "group_key" in fields and fields["group_key"] not in TYPE_GROUPS:
        raise DepartmentTypeError(f"Unknown group {fields['group_key']!r}.", 422)
    if "book_side" in fields and fields["book_side"] not in BOOK_SIDES:
        raise DepartmentTypeError(f"Unknown side {fields['book_side']!r}.", 422)
    if "revenue_mode" in fields and fields["revenue_mode"] not in REVENUE_MODES:
        raise DepartmentTypeError(
            f"Unknown revenue mode {fields['revenue_mode']!r}.", 422,
        )


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    q = db.query(DepartmentType.id).filter(
        func.lower(DepartmentType.name) == name.lower(),
    )
    if exclude_id is not None:
        q = q.filter(DepartmentType.id != exclude_id)
    return q.first() is not None


def create_type(db: Session, *, name: str, **fields: Any) -> DepartmentType:
    name = name.strip()
    if _name_taken(db, name):
        raise DepartmentTypeError(f"A type named {name!r} already exists.")
    _check(fields)
    typ = DepartmentType(key=_key_from_name(db, name), name=name, **fields)
    if typ.revenue_mode != "commission_only":
        typ.commission_rate = None
    db.add(typ)
    db.flush()
    return typ


def update_type(db: Session, type_id: int, **fields: Any) -> DepartmentType:
    typ = db.get(DepartmentType, type_id)
    if typ is None:
        raise DepartmentTypeError("Department type not found", 404)
    if fields.get("name") is not None:
        name = str(fields["name"]).strip()
        if _name_taken(db, name, exclude_id=typ.id):
            raise DepartmentTypeError(f"A type named {name!r} already exists.")
        fields["name"] = name
    _check({k: v for k, v in fields.items() if v is not None})
    for key, value in fields.items():
        if value is not None:
            setattr(typ, key, value)
    if fields.get("commission_rate") == 0:
        typ.commission_rate = None
    if typ.revenue_mode != "commission_only":
        typ.commission_rate = None
    db.flush()
    # The rules reach the departments that already have the type.
    for dept in db.query(Department).filter_by(department_type=typ.key).all():
        apply_type_rules(dept, typ)
    db.flush()
    return typ


def departments_using(db: Session, key: str) -> int:
    return int(
        db.query(func.count(Department.id))
        .filter(Department.department_type == key, Department.is_active == True)  # noqa: E712
        .scalar() or 0
    )


def delete_type(db: Session, type_id: int) -> DepartmentType:
    """Delete a type nobody uses. A deleted department still names its
    type for the days it sold on, so a type any department (deleted or
    not) holds is refused."""
    typ = db.get(DepartmentType, type_id)
    if typ is None:
        raise DepartmentTypeError("Department type not found", 404)
    held = int(
        db.query(func.count(Department.id))
        .filter(Department.department_type == typ.key)
        .scalar() or 0
    )
    if held:
        raise DepartmentTypeError(
            f"{held} department(s) have this type. Give them another type first.",
        )
    db.delete(typ)
    db.flush()
    return typ


def apply_type_rules(dept: Department, typ: DepartmentType) -> None:
    """Hold a department to its type's rules."""
    if not typ.allow_tax:
        dept.is_taxable = False
        dept.tax_rate = None
    if not typ.allow_negative_sales:
        dept.is_negative_sales = False
    if not typ.enable_margin:
        dept.retail_margin = None


def seed_default_types(db: Session) -> int:
    """Add the starting types a database lacks. A live database got
    them from its migration (and a type the superadmin deleted stays
    deleted); this is for a database built without migrations (the
    tests)."""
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
        ))
        added += 1
    db.flush()
    return added


__all__ = [
    "DepartmentTypeError", "apply_type_rules", "create_type", "delete_type",
    "departments_using", "keys_by_group", "list_types", "require_type",
    "seed_default_types",
    "type_by_key", "update_type",
]
