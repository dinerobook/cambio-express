"""StoreBook — ready-made Daily book lines (owner, 2026-12-22).

"Super admin sub stores ke liye bana dega (basic to advance), phir
store wala bhi sub kar paye": the superadmin keeps ONE list of lines
in three levels (``StarterLine``: System → Starting fields). "Add
field" on a store's Chart of accounts → Custom fields offers the ones
of that column it does not have yet; a press fills in the form, and
what is saved is the store's own line, to rename or delete
(``lines.add_line``).

* Nothing is added to a store by itself, and changing the list changes
  no store.
* A line a register sells in a department of its own (``type_key``:
  lottery, money orders) is offered only to a store that types its day
  by hand. With a register the person says In or Out for the department
  on the Chart of accounts, which makes that line (``department_line``).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from api.Core.Names import capital_words
from api.Modules.StoreBook.Models import (
    ACCOUNT_CATEGORIES, COLUMN_CATEGORY, StarterLine,
)
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.lines import clean_name, own_lines

# From what nearly every store needs to what few do.
LEVELS: tuple[str, ...] = ("basic", "more", "advanced")
NOTE_MAX = 160
# In and Out: the columns a line is added to.
SIDES: tuple[str, ...] = ("sales", "tenders")


def _key(name: str | None) -> str:
    return " ".join(str(name or "").split()).lower()


def list_starters(db: Session) -> list[StarterLine]:
    rows = db.query(StarterLine).order_by(StarterLine.position, StarterLine.id)
    return sorted(rows, key=lambda r: LEVELS.index(str(r.level)))


def _values(
    db: Session, *, level: str, name: str, column: str,
    category: str | None, note: str,
    but: int | None = None, was: str = "",
) -> dict[str, Any]:
    """The cleaned row, or ``StoreBookError`` saying what is wrong."""
    if level not in LEVELS:
        raise StoreBookError("Pick a level.")
    cleaned = capital_words(clean_name(name), was=was)
    others = [r for r in list_starters(db) if r.id != but]
    if any(_key(r.name) == _key(cleaned) for r in others):
        raise StoreBookError("The list already has a field with that name.")
    if column not in SIDES:
        raise StoreBookError(f"Unknown column {column!r}.")
    category = category or COLUMN_CATEGORY[column]
    if category not in ACCOUNT_CATEGORIES:
        raise StoreBookError(f"Unknown category {category!r}.")
    text = " ".join(str(note or "").split())
    if len(text) > NOTE_MAX:
        raise StoreBookError(f"The note is at most {NOTE_MAX} characters.")
    return dict(
        level=level, name=cleaned, column=column, category=category,
        note=text,
    )


def create_starter(db: Session, **fields: Any) -> StarterLine:
    values = _values(db, **fields)
    last = max((int(r.position or 0) for r in list_starters(db)), default=-1)
    row = StarterLine(position=last + 1, **values)
    db.add(row)
    db.flush()
    return row


def update_starter(db: Session, row: StarterLine, **fields: Any) -> StarterLine:
    for key, value in _values(
        db, but=int(row.id), was=str(row.name or ""), **fields,
    ).items():
        setattr(row, key, value)
    db.flush()
    return row


def ready_for_store(
    db: Session, store_id: int, *, register: bool,
) -> list[StarterLine]:
    """The ready-made lines this store may still add: none it has a line
    of that name for (one it deleted is offered again), and with a
    ``register`` none its departments make."""
    names = {
        _key(str(line.name)) for line in own_lines(db, store_id)
        if not line.hidden
    }
    return [
        r for r in list_starters(db)
        if _key(str(r.name)) not in names and str(r.column) in SIDES
        and not (register and r.type_key)
    ]


def starter_fields(row: StarterLine) -> dict[str, Any]:
    """A row as both pages read it (System → Starting fields, "Add
    field" on Chart of accounts → Custom fields)."""
    return dict(
        id=int(row.id), level=str(row.level), name=str(row.name),
        column=str(row.column), category=str(row.category),
        from_register=bool(row.type_key), note=str(row.note or ""),
    )


__all__ = [
    "LEVELS", "NOTE_MAX", "create_starter", "list_starters",
    "ready_for_store", "starter_fields", "update_starter",
]
