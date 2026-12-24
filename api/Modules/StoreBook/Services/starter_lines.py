"""StoreBook — ready-made Daily book lines (owner, 2026-12-22).

"Super admin sub stores ke liye bana dega (basic to advance), phir
store wala bhi sub kar paye": the superadmin keeps ONE list of lines
in three levels (``StarterLine``: System → Starting lines); a store
ticks the ones it needs on Chart of accounts → Lines and gets them as
its own lines, once.

* Nothing is added to a store by itself, and changing the list changes
  no store: what a store took is its own, to rename, move, switch off
  or delete.
* A line for a department type becomes that type's line
  (``type_lines``), on the side the type says; the store's departments
  of the type go on it, for the person who ticked it asked for just
  that. One added later waits to be asked (``accounts.WAITING``).
* A line the store already has (the same name, or its type's line) is
  skipped, so pressing twice adds nothing twice.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import DepartmentType
from api.Modules.StoreBook.Models import (
    ACCOUNT_CATEGORIES, COLUMN_CATEGORY, StarterLine,
)
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.accounts import stop_waiting
from api.Modules.StoreBook.Services.lines import (
    COLUMNS, add_line, clean_name, own_lines,
)
from api.Modules.StoreBook.Services.type_lines import (
    TYPE_CATEGORY, ensure_type_line, type_lines,
)

# From what nearly every store needs to what few do.
LEVELS: tuple[str, ...] = ("basic", "more", "advanced")
NOTE_MAX = 160


def _key(name: str | None) -> str:
    return " ".join(str(name or "").split()).lower()


def list_starters(db: Session) -> list[StarterLine]:
    rows = db.query(StarterLine).order_by(StarterLine.position, StarterLine.id)
    return sorted(rows, key=lambda r: LEVELS.index(str(r.level)))


def _values(
    db: Session, *, level: str, name: str, column: str,
    category: str | None, type_key: str | None, note: str,
    but: int | None = None,
) -> dict[str, Any]:
    """The cleaned row, or ``StoreBookError`` saying what is wrong."""
    if level not in LEVELS:
        raise StoreBookError("Pick a level.")
    cleaned = clean_name(name)
    others = [r for r in list_starters(db) if r.id != but]
    if any(_key(r.name) == _key(cleaned) for r in others):
        raise StoreBookError("The list already has a line with that name.")
    kind = str(type_key or "").strip() or None
    if kind is not None:
        dtype = db.query(DepartmentType).filter_by(key=kind).first()
        if dtype is None:
            raise StoreBookError("That department type does not exist.")
        if dtype.book_line:
            raise StoreBookError(
                f"{dtype.name!r} already has a built-in place on the Daily book.",
            )
        if any(r.type_key == kind for r in others):
            raise StoreBookError(
                f"The list already has a line for {dtype.name!r}.",
            )
        # The type says the side; money paid out goes on Out.
        column = "tenders" if dtype.book_side == "out" else "sales"
        category = category or TYPE_CATEGORY.get(str(dtype.revenue_mode or ""))
    if column not in COLUMNS:
        raise StoreBookError(f"Unknown column {column!r}.")
    category = category or COLUMN_CATEGORY[column]
    if category not in ACCOUNT_CATEGORIES:
        raise StoreBookError(f"Unknown category {category!r}.")
    text = " ".join(str(note or "").split())
    if len(text) > NOTE_MAX:
        raise StoreBookError(f"The note is at most {NOTE_MAX} characters.")
    return dict(
        level=level, name=cleaned, column=column, category=category,
        type_key=kind, note=text,
    )


def create_starter(db: Session, **fields: Any) -> StarterLine:
    values = _values(db, **fields)
    last = max((int(r.position or 0) for r in list_starters(db)), default=-1)
    row = StarterLine(position=last + 1, **values)
    db.add(row)
    db.flush()
    return row


def update_starter(db: Session, row: StarterLine, **fields: Any) -> StarterLine:
    for key, value in _values(db, but=int(row.id), **fields).items():
        setattr(row, key, value)
    db.flush()
    return row


def _names(db: Session, store_id: int) -> set[str]:
    return {_key(str(line.name)) for line in own_lines(db, store_id)}


def for_store(db: Session, store_id: int) -> list[tuple[StarterLine, bool]]:
    """Every ready-made line, and whether the store has it already."""
    names = _names(db, store_id)
    typed = type_lines(db, store_id)
    return [
        (r, _key(str(r.name)) in names or (r.type_key or "") in typed)
        for r in list_starters(db)
    ]


def take(
    db: Session, store_id: int, ids: list[int], *, user_id: int | None,
) -> list[str]:
    """Give the store the ticked lines it does not have yet; the names
    added. The caller commits and audits."""
    wanted = set(ids)
    rows = {int(r.id): (r, have) for r, have in for_store(db, store_id)}
    if not wanted or not wanted <= set(rows):
        raise StoreBookError("Pick lines from the list.")
    added: list[str] = []
    for row_id, (row, have) in rows.items():
        if row_id not in wanted or have:
            continue
        line = None
        if row.type_key:
            line = ensure_type_line(
                db, store_id, str(row.type_key), name=str(row.name),
                user_id=user_id,
            )
            if line is not None:
                line.category = row.category
                stop_waiting(db, store_id, str(row.type_key))
        if line is None:
            # No type, or a type that has been deleted since or given a
            # built-in place: a plain line of the store's own.
            line = add_line(
                db, store_id, name=str(row.name), column=str(row.column),
                category=str(row.category), user_id=user_id,
            )
        added.append(str(line.name))
    db.flush()
    return added


__all__ = [
    "LEVELS", "NOTE_MAX", "create_starter", "for_store", "list_starters",
    "take", "update_starter",
]
