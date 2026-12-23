"""StoreBook — the Daily book line a person picks for a department.

The owner (2026-12-22): what Gilbarco has built in shows by itself; the
rest a person makes, first on the register, then here. So saving a
department never makes a line. Its form asks where the sales go
(``book_line`` on the department routes):

* ``type``: what the department's type says (the default): its
  built-in place, or the store's line for that type. No line yet = the
  department is on no line, and the day lists it;
* a line's key, ``merchandise`` or ``none``: as on the Chart of
  accounts page, which can change it later. On a line in Out the
  department subtracts, because the register reports money paid out as
  a minus amount;
* ``new``: a line the person names, made now. The type's first line is
  the type's own (its other departments follow it); a further one is a
  plain line of the store's with this department on it.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department, DepartmentType
from api.Modules.StoreBook.Models import StoreBookLine, line_id_of, line_key
from api.Modules.StoreBook.Services.accounts import (
    ADD, SUBTRACT, save_changes, target_columns,
)
from api.Modules.StoreBook.Services.lines import add_line, delete_unused_made_line
from api.Modules.StoreBook.Services.type_lines import (
    TYPE_CATEGORY, ensure_type_line, fit_category, line_type_key, type_lines,
)

FOLLOW = "type"
NEW = "new"


def _type_line_key(db: Session, dept_type: str, negative: bool) -> str | None:
    """The ``type_key`` a department of this type lands on, None for a
    type with a built-in place (or one that is gone)."""
    dtype = db.query(DepartmentType).filter_by(key=dept_type).first()
    if dtype is None or dtype.book_line:
        return None
    side = "out" if dtype.book_side == "out" else "in"
    return line_type_key(dept_type, negative=negative, side=side)


def place_department(
    db: Session, store_id: int, dept: Department, choice: str, *,
    name: str | None = None, user_id: int | None,
) -> list[str]:
    """Put ``dept`` where the person chose. What changed, in words, for
    the audit log. Raises ``StoreBookError`` for a line the sheet does
    not offer or a name already taken; the caller rolls back."""
    dept_id = int(dept.id)
    negative = bool(dept.is_negative_sales)
    made: list[str] = []
    dtype = db.query(DepartmentType).filter_by(
        key=str(dept.department_type),
    ).first()
    line: str | None = None if choice == FOLLOW else choice
    if choice == NEW:
        key = _type_line_key(db, str(dept.department_type), negative)
        if key is not None and key not in type_lines(db, store_id):
            new = ensure_type_line(
                db, store_id, str(dept.department_type), negative=negative,
                name=name or str(dept.name), user_id=user_id,
            )
            line = None  # it is the type's line: the department follows it
        else:
            out = negative or (dtype is not None and dtype.book_side == "out")
            new = add_line(
                db, store_id, name=name or str(dept.name),
                column="tenders" if out else "sales", user_id=user_id,
                # As on the type's own line: tickets are not sales.
                category=TYPE_CATEGORY.get(
                    str(dtype.revenue_mode or ""),
                ) if dtype is not None else None,
            )
            line = line_key(int(new.id))
        if new is not None:
            made.append(f"new daily book line {new.name!r} ({new.column})")
    elif dtype is not None and (own := db.query(StoreBookLine).filter(
        StoreBookLine.store_id == store_id,
        StoreBookLine.id == line_id_of(choice),
    ).first()) is not None:
        fit_category(db, own, dtype)
    effect = ADD
    if line is not None and target_columns(db, store_id).get(line) == "tenders":
        effect = SUBTRACT
    return made + save_changes(
        db, store_id,
        [{"department_id": dept_id, "line": line, "effect": effect}],
        user_id=user_id,
    )


def leave_type_line(
    db: Session, store_id: int, dept_type: str, negative: bool, *,
    keep: str | None = None,
) -> str | None:
    """After a department left a type (deleted, or changed): the type's
    line goes with it when the app made that line itself and nothing
    uses it (``delete_unused_made_line``), unless it is ``keep``, the
    line the person just picked. Its name, else None."""
    key = _type_line_key(db, dept_type, negative)
    line = type_lines(db, store_id).get(key) if key else None
    if line is None or line_key(int(line.id)) == keep:
        return None
    return delete_unused_made_line(db, store_id, line)


__all__ = ["FOLLOW", "NEW", "leave_type_line", "place_department"]
