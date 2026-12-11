"""StoreBook — a store's own daily book lines.

The owner (2026-11-28): each store has its own daily book fields, the
way their current back office lets a store add fields (two of their
stores show different sets). So, per store:

* **Add a line**: a name and a column (Sales, Tenders, Deposit &
  balance). Its key is ``line:<id>``; it is a box on the day like any
  other, counts in its column, and a department can be put on it on
  the Chart of accounts page (Sales and Tenders lines only, like the
  built-in ones).
* **Switch a line off** it does not use, built-in or its own. A day
  that holds money or a register figure on it still shows it: hiding
  clears an empty box off the page, it never hides money. The
  register never fills a built-in line that is off (the store's
  choice, like a report unticked on the register); a line of the
  store's own still takes the departments put on it.
* Built-in lines (``FIELD_GROUPS``): Opening balance and Closing cash
  are always on, the register's extra day close lines start off
  (``DEFAULT_OFF_FIELDS``), every other line starts on.
* **Rename** its own line, and **delete** one that nothing uses yet
  (no money on any day, no register figure, no department on it).
  Anything else is hidden instead, so no figure loses its line.

No row = a built-in line's default. Rows live in ``StoreBookLine``
(``Models``); a line made for a department type is ``type_lines``.
"""
from __future__ import annotations

import copy
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department
from api.Modules.StoreBook.Models import (
    ALWAYS_ON_FIELDS, DEFAULT_OFF_FIELDS, FIELD_COLUMN, FIELD_GROUPS,
    NOT_IN_TOTAL_FIELDS, StoreBookAccount, StoreBookLine, StoreDailyEntry,
    StoreDailyEntryOriginal, StoreDailyLineValue, line_id_of, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError, get_cents
from api.Modules.StoreBook.Services.type_lines import split_type_key

COLUMNS: tuple[str, ...] = ("sales", "tenders", "deposit")
NAME_MAX = 40
# The section a store's own lines sit in, at the end of their column.
OWN_SECTION_KEY = "store_lines"
OWN_SECTION_LABEL = "Your lines"


class LineNotFound(StoreBookError):
    """The key names no line of this store."""


def own_lines(db: Session, store_id: int) -> list[StoreBookLine]:
    """The lines this store added, in the order it added them."""
    return (
        db.query(StoreBookLine)
        .filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        )
        .order_by(StoreBookLine.sort_order, StoreBookLine.id)
        .all()
    )


def off_lines(db: Session, store_id: int) -> set[str]:
    """The built-in lines this store has off: its own choice, else
    the line's default (``DEFAULT_OFF_FIELDS``)."""
    chosen = {
        str(k): bool(h) for k, h in db.query(
            StoreBookLine.builtin_key, StoreBookLine.hidden,
        ).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.isnot(None),
        )
        if str(k) in FIELD_COLUMN
    }
    return {
        key for key in FIELD_COLUMN
        if key not in ALWAYS_ON_FIELDS
        and chosen.get(key, key in DEFAULT_OFF_FIELDS)
    }


def _holds_something(entry: StoreDailyEntry | None, key: str) -> bool:
    """True when this day has money or a register figure on ``key``."""
    if entry is None:
        return False
    if get_cents(entry, key):
        return True
    return any(o.field_key == key for o in entry.originals)


def layout_for(
    db: Session, store_id: int, entry: StoreDailyEntry | None = None, *,
    include_hidden: bool = False,
) -> list[dict[str, Any]]:
    """The sheet's layout for this store: the built-in lines it has
    not hidden, then its own lines at the end of their column. A
    hidden line is kept for a day that holds something on it, and
    always with ``include_hidden`` (the setup page names every line).
    """
    hidden = off_lines(db, store_id)
    own = own_lines(db, store_id)
    layout: list[dict[str, Any]] = []
    for column in FIELD_GROUPS:
        sections: list[dict[str, Any]] = []
        for section in column["sections"]:
            fields = [
                copy.deepcopy(f) for f in section["fields"]
                if include_hidden or f["key"] not in hidden
                or _holds_something(entry, f["key"])
            ]
            if fields:
                sections.append({**section, "fields": fields})
        mine = [
            {"key": line_key(int(line.id)), "label": str(line.name or "")}
            for line in own
            if line.column == column["column"]
            and (include_hidden or not line.hidden
                 or _holds_something(entry, line_key(int(line.id))))
        ]
        if mine:
            sections.append({
                "key": OWN_SECTION_KEY, "label": OWN_SECTION_LABEL,
                "fields": mine,
            })
        # Deposit & balance has no built-in line: it shows only with a
        # line of the store's own in it.
        if sections or column["column"] != "deposit":
            layout.append({**column, "sections": sections})
    return layout


def own_values(
    db: Session, store_id: int, entry: StoreDailyEntry,
) -> dict[str, int]:
    """``{line:<id>: cents}`` for every line this store added."""
    return {
        line_key(int(line.id)): get_cents(entry, line_key(int(line.id)))
        for line in own_lines(db, store_id)
    }


def _in_use(db: Session, store_id: int, line: StoreBookLine) -> bool:
    key = line_key(int(line.id))
    money = (
        db.query(func.count(StoreDailyLineValue.id))
        .filter(
            StoreDailyLineValue.line_id == line.id,
            StoreDailyLineValue.amount_cents != 0,
        ).scalar()
    )
    figures = (
        db.query(func.count(StoreDailyEntryOriginal.id))
        .filter(
            StoreDailyEntryOriginal.store_id == store_id,
            StoreDailyEntryOriginal.field_key == key,
        ).scalar()
    )
    departments = (
        db.query(func.count(StoreBookAccount.id))
        .filter(
            StoreBookAccount.store_id == store_id,
            StoreBookAccount.line == key,
        ).scalar()
    )
    # Departments that land on it by their type (a payout line: the
    # type's negative departments).
    typed = 0
    if line.type_key:
        kind, payout = split_type_key(str(line.type_key))
        q = db.query(func.count(Department.id)).filter(
            Department.store_id == store_id,
            Department.department_type == kind,
            Department.is_active.is_(True),
        )
        if payout:
            q = q.filter(Department.is_negative_sales.is_(True))
        typed = int(q.scalar() or 0)
    return bool(money or figures or departments or typed)


def lines_overview(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Every line of the sheet for the setup page, in sheet order:
    built-in ones, then the store's own at the end of each column."""
    hidden = off_lines(db, store_id)
    own = own_lines(db, store_id)
    out: list[dict[str, Any]] = []
    for column in FIELD_GROUPS:
        for section in column["sections"]:
            for field in section["fields"]:
                out.append({
                    "key": field["key"], "name": field["label"],
                    "section": section["key"], "column": column["column"],
                    "custom": False, "hidden": field["key"] in hidden,
                    "in_use": True,
                    "always_on": field["key"] in ALWAYS_ON_FIELDS,
                    "in_total": field["key"] not in NOT_IN_TOTAL_FIELDS,
                    "type_key": None, "type_payout": False,
                })
        for line in own:
            if line.column == column["column"]:
                out.append({
                    "key": line_key(int(line.id)),
                    "name": str(line.name or ""), "section": OWN_SECTION_KEY,
                    "column": column["column"], "custom": True,
                    "hidden": bool(line.hidden),
                    "in_use": _in_use(db, store_id, line),
                    "always_on": False, "in_total": True,
                    "type_key": (
                        split_type_key(str(line.type_key))[0]
                        if line.type_key else None
                    ),
                    "type_payout": bool(
                        line.type_key and split_type_key(str(line.type_key))[1]
                    ),
                })
    return out


def _clean_name(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        raise StoreBookError("A line needs a name.")
    if len(cleaned) > NAME_MAX:
        raise StoreBookError(f"A line's name is at most {NAME_MAX} characters.")
    return cleaned


def _assert_name_free(
    db: Session, store_id: int, name: str, *, except_id: int | None = None,
) -> None:
    for line in own_lines(db, store_id):
        if except_id is not None and int(line.id) == except_id:
            continue
        if str(line.name or "").lower() == name.lower():
            raise StoreBookError(f"There is already a line named {line.name!r}.")


def _own_line(db: Session, store_id: int, key: str) -> StoreBookLine:
    line_id = line_id_of(key)
    line = None if line_id is None else db.get(StoreBookLine, line_id)
    if (
        line is None or int(line.store_id) != store_id
        or line.builtin_key is not None
    ):
        raise LineNotFound("Line not found.")
    return line


def add_line(
    db: Session, store_id: int, *, name: str, column: str,
    user_id: int | None,
) -> StoreBookLine:
    cleaned = _clean_name(name)
    if column not in COLUMNS:
        raise StoreBookError(f"Unknown column {column!r}.")
    _assert_name_free(db, store_id, cleaned)
    last = (
        db.query(func.max(StoreBookLine.sort_order))
        .filter(StoreBookLine.store_id == store_id).scalar()
    )
    line = StoreBookLine(
        store_id=store_id, name=cleaned, column=column,
        sort_order=int(last or 0) + 1, updated_by=user_id,
    )
    db.add(line)
    db.flush()
    return line


def update_line(
    db: Session, store_id: int, key: str, *, name: str | None = None,
    hidden: bool | None = None, user_id: int | None,
) -> str:
    """Rename the store's own line and / or hide or show any line.
    Returns a short summary of what changed, for the audit log ("" when
    nothing did)."""
    if key in FIELD_COLUMN:
        if name is not None:
            raise StoreBookError("A built-in line keeps its name.")
        if hidden is None:
            return ""
        if hidden and key in ALWAYS_ON_FIELDS:
            raise StoreBookError("This line is always on.")
        row = (
            db.query(StoreBookLine)
            .filter_by(store_id=store_id, builtin_key=key).first()
        )
        default = key in DEFAULT_OFF_FIELDS
        before = bool(row.hidden) if row is not None else default
        if hidden == before:
            return ""
        if hidden == default:
            # The default is no row.
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(StoreBookLine(
                store_id=store_id, builtin_key=key, hidden=hidden,
                updated_by=user_id,
            ))
        else:
            row.hidden = hidden
            row.updated_by = user_id
        db.flush()
        return f"{key}: {'off' if hidden else 'on'}"

    line = _own_line(db, store_id, key)
    changes: list[str] = []
    if name is not None:
        cleaned = _clean_name(name)
        if cleaned != line.name:
            _assert_name_free(db, store_id, cleaned, except_id=int(line.id))
            changes.append(f"renamed {line.name!r} to {cleaned!r}")
            line.name = cleaned
    if hidden is not None and bool(hidden) != bool(line.hidden):
        line.hidden = bool(hidden)
        changes.append("hidden" if hidden else "shown")
    if changes:
        line.updated_by = user_id
        db.flush()
    return f"{line.name}: " + ", ".join(changes) if changes else ""


def delete_line(db: Session, store_id: int, key: str) -> str:
    """Delete one of the store's own lines that nothing uses. Returns
    its name. A line with money, a register figure or a department on
    it is refused: hide it instead."""
    line = _own_line(db, store_id, key)
    if _in_use(db, store_id, line):
        raise StoreBookError(
            f"{line.name!r} is in use (money on a day, a register figure or "
            "a department). Hide it instead.",
        )
    name = str(line.name or "")
    # Days that only ever held 0.00 on it.
    db.query(StoreDailyLineValue).filter(
        StoreDailyLineValue.line_id == line.id,
    ).delete(synchronize_session=False)
    db.delete(line)
    db.flush()
    return name


__all__ = [
    "COLUMNS", "LineNotFound", "OWN_SECTION_KEY", "add_line", "delete_line",
    "layout_for", "lines_overview", "off_lines", "own_lines",
    "own_values", "update_line",
]
