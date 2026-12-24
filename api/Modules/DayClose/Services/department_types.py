"""Department types: one list for every retail store, kept by the
superadmin (owner, 2026-12-10: "Department Types … no hardcoded enums",
"Sirf superadmin, sab stores ke liye").

A type is a key (what a department stores, never changed once made), a
name, the group it sits under (a row of the superadmin's group list,
named by its key), how its sales count as revenue, a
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
    BOOK_SIDES, DEFAULT_BOOK_LINES, DEFAULT_COMMISSIONS,
    DEFAULT_DEPARTMENT_TYPES, DEFAULT_TYPE_GROUPS,
    OUT_SIDE_TYPES, TAX_SPLIT_LINE,
    REVENUE_MODES, Department, DepartmentType, DepartmentTypeGroup,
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


def _key_from_name(
    db: Session, name: str, *, model: Any = DepartmentType,
    size: int = 24, fallback: str = "type",
) -> str:
    """A new row's key, from its name: lower case, underscores, made
    unique with a ``_2``, ``_3`` … suffix."""
    base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:size] or fallback
    key, n = base, 2
    while db.query(model.id).filter(model.key == key).first() is not None:
        suffix = f"_{n}"
        key = f"{base[:size - len(suffix)]}{suffix}"
        n += 1
    return key


def _check(db: Session, fields: dict[str, Any]) -> None:
    if "group_key" in fields and group_by_key(db, str(fields["group_key"])) is None:
        raise DepartmentTypeError(f"Unknown group {fields['group_key']!r}.", 422)
    if "book_side" in fields and fields["book_side"] not in BOOK_SIDES:
        raise DepartmentTypeError(f"Unknown side {fields['book_side']!r}.", 422)
    if "revenue_mode" in fields and fields["revenue_mode"] not in REVENUE_MODES:
        raise DepartmentTypeError(
            f"Unknown revenue mode {fields['revenue_mode']!r}.", 422,
        )
    if fields.get("book_line") and fields["book_line"] not in book_lines():
        raise DepartmentTypeError(
            f"Unknown Daily book line {fields['book_line']!r}.", 422,
        )


def book_lines() -> tuple[str, ...]:
    """What a type's ``book_line`` may be: the tax report's split or a
    built-in Daily book line a department may be put on."""
    from api.Modules.StoreBook.Services.accounts import TARGET_LINES
    return (TAX_SPLIT_LINE, *TARGET_LINES)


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
    if "book_line" in fields:
        # "" is "the store's own line for the type".
        fields["book_line"] = fields["book_line"] or None
    _check(db, fields)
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
    _check(db, {k: v for k, v in fields.items() if v is not None})
    for key, value in fields.items():
        if value is not None:
            setattr(typ, key, value)
    if fields.get("book_line") == "":
        # Back to the store's own line for the type.
        typ.book_line = None
    if fields.get("commission_rate") == 0:
        typ.commission_rate = None
    if typ.revenue_mode != "commission_only" or typ.book_side == "out":
        typ.commission_rate = None
    db.flush()
    # The rules reach the departments that already have the type.
    for dept in db.query(Department).filter_by(
        department_type=typ.key, is_active=True,
    ).all():
        apply_type_rules(dept, typ)
    db.flush()
    return typ


def departments_using(db: Session, key: str) -> int:
    """How many departments hold the type, deleted ones too: the count
    the superadmin's list shows and the one ``delete_type`` refuses on,
    so a Delete the page offers is never refused."""
    return department_counts(db).get(key, 0)


def department_counts(db: Session, *, active_only: bool = False) -> dict[str, int]:
    """{type key: departments holding it}, deleted departments too (a
    deleted department still names its type for the days it sold).
    ``active_only`` counts the departments stores still use: the number
    the superadmin's list shows, so deleted departments never make a
    type look busier than it is (2026-12-18)."""
    q = db.query(Department.department_type, func.count(Department.id))
    if active_only:
        q = q.filter(Department.is_active == True)  # noqa: E712
    return {
        str(k): int(n) for k, n in
        q.group_by(Department.department_type).all()
    }


# The type fields an edit can change, for the audit's old -> new.
TYPE_FIELDS = (
    "name", "group_key", "revenue_mode", "commission_rate", "allow_tax",
    "default_track_inventory", "allow_negative_sales", "enable_margin",
    "book_side", "book_line", "sort_order",
)


def type_values(typ: DepartmentType) -> dict[str, Any]:
    return {f: getattr(typ, f) for f in TYPE_FIELDS}


def rule_changes(
    db: Session, typ: DepartmentType, *, allow_tax: bool | None = None,
    allow_negative_sales: bool | None = None,
    enable_margin: bool | None = None,
) -> tuple[int, int]:
    """(departments, stores) whose settings ``apply_type_rules`` would
    change if the type took these rules: a rule turned off takes tax,
    "negative sales" or the margin off every active department of the
    type that has it. Reads only. None = the rule stays as it is."""
    tax = typ.allow_tax if allow_tax is None else allow_tax
    neg = typ.allow_negative_sales if allow_negative_sales is None else allow_negative_sales
    margin = typ.enable_margin if enable_margin is None else enable_margin
    hit: list[Any] = []
    if not tax:
        hit.append((Department.is_taxable == True) | Department.tax_rate.isnot(None))  # noqa: E712
    if not neg:
        hit.append(Department.is_negative_sales == True)  # noqa: E712
    if not margin:
        hit.append(Department.retail_margin.isnot(None))
    if not hit:
        return 0, 0
    from sqlalchemy import or_
    rows = (
        db.query(Department.store_id)
        .filter(
            Department.department_type == typ.key,
            Department.is_active.is_(True), or_(*hit),
        )
        .all()
    )
    return len(rows), len({int(sid) for (sid,) in rows})


def delete_type(db: Session, type_id: int) -> DepartmentType:
    """Delete a type nobody uses. A deleted department still names its
    type for the days it sold on, so a type any department (deleted or
    not) holds is refused."""
    typ = db.get(DepartmentType, type_id)
    if typ is None:
        raise DepartmentTypeError("Department type not found", 404)
    held = departments_using(db, str(typ.key))
    if held:
        raise DepartmentTypeError(
            f"{held} department(s) have this type. Give them another type first.",
        )
    from api.Modules.StoreBook.Services.formulas import types_named
    if str(typ.key) in types_named(db):
        raise DepartmentTypeError(
            "A store's Daily book line uses this type's commission in its "
            "formula, so it stays.",
        )
    db.delete(typ)
    db.flush()
    return typ


# ── Groups (owner, 2026-12-14: "superadmin khud group bana aur badal
# sake") ─────────────────────────────────────────────────────────────


def list_groups(db: Session) -> list[DepartmentTypeGroup]:
    return (
        db.query(DepartmentTypeGroup)
        .order_by(DepartmentTypeGroup.sort_order, DepartmentTypeGroup.name)
        .all()
    )


def group_by_key(db: Session, key: str) -> DepartmentTypeGroup | None:
    return db.query(DepartmentTypeGroup).filter_by(key=key).first()


def _group_name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    q = db.query(DepartmentTypeGroup.id).filter(
        func.lower(DepartmentTypeGroup.name) == name.lower(),
    )
    if exclude_id is not None:
        q = q.filter(DepartmentTypeGroup.id != exclude_id)
    return q.first() is not None


def types_in_group(db: Session, key: str) -> int:
    return int(
        db.query(func.count(DepartmentType.id))
        .filter(DepartmentType.group_key == key)
        .scalar() or 0
    )


def create_group(
    db: Session, name: str, example: str = "",
) -> DepartmentTypeGroup:
    """A new group, last in the list. Its key comes from the name and
    never changes, so a rename never moves a type."""
    name = name.strip()
    if _group_name_taken(db, name):
        raise DepartmentTypeError(f"A group named {name!r} already exists.")
    last = db.query(func.max(DepartmentTypeGroup.sort_order)).scalar() or 0
    group = DepartmentTypeGroup(
        key=_key_from_name(
            db, name, model=DepartmentTypeGroup, size=20, fallback="group",
        ),
        name=name, example=example.strip(), sort_order=int(last) + 10,
    )
    db.add(group)
    db.flush()
    return group


def rename_group(
    db: Session, group_id: int, name: str, example: str | None = None,
) -> DepartmentTypeGroup:
    """Change a group's words; its key, and so its types, stay."""
    group = db.get(DepartmentTypeGroup, group_id)
    if group is None:
        raise DepartmentTypeError("Group not found", 404)
    name = name.strip()
    if _group_name_taken(db, name, exclude_id=group.id):
        raise DepartmentTypeError(f"A group named {name!r} already exists.")
    group.name = name
    if example is not None:
        group.example = example.strip()
    db.flush()
    return group


def order_groups(db: Session, group_ids: list[int]) -> list[DepartmentTypeGroup]:
    """Put the groups in this order. The list must name every group
    once, so two people moving groups at once never lose one."""
    groups = {int(g.id): g for g in list_groups(db)}
    if sorted(group_ids) != sorted(groups):
        raise DepartmentTypeError(
            "The order must name every group once. Reload and try again.",
        )
    for i, gid in enumerate(group_ids):
        groups[gid].sort_order = (i + 1) * 10
    db.flush()
    return list_groups(db)


def delete_group(db: Session, group_id: int) -> DepartmentTypeGroup:
    """Delete a group no type sits in."""
    group = db.get(DepartmentTypeGroup, group_id)
    if group is None:
        raise DepartmentTypeError("Group not found", 404)
    held = types_in_group(db, str(group.key))
    if held:
        raise DepartmentTypeError(
            f"{held} type(s) are in this group. Move them to another group first.",
        )
    db.delete(group)
    db.flush()
    return group


def apply_type_rules(dept: Department, typ: DepartmentType) -> None:
    """Hold a department to its type's rules."""
    if not typ.allow_tax:
        dept.is_taxable = False
        dept.tax_rate = None
    if not typ.allow_negative_sales:
        dept.is_negative_sales = False
    if not typ.enable_margin:
        dept.retail_margin = None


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
    database got them from its migrations (and one the superadmin
    deleted stays deleted); this is for a database built without
    migrations (the tests)."""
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
    "DepartmentTypeError", "TYPE_FIELDS", "apply_type_rules", "create_group",
    "create_type", "delete_group", "delete_type", "department_counts",
    "departments_using", "group_by_key", "rule_changes", "type_values",
    "list_groups", "takes_commission", "list_types", "order_groups",
    "book_lines", "rename_group", "require_type", "seed_default_types", "type_by_key",
    "types_in_group", "update_type",
]
