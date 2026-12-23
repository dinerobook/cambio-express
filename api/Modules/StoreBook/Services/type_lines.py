"""StoreBook — a Daily book line for each department type a store uses.

The owner: a store starts with the register's own lines only and adds
a service (lottery, money orders) months or years later. What Gilbarco
has built in shows by itself; the rest a person makes, first on the
register, then here (2026-12-22, replacing 2026-12-10's line that made
itself with the first department of a type). So:

* a type with no built-in line (anything but ``merchandise`` and
  ``fuel``) has no line until a person makes one, from the department's
  form (``department_line``) or on the Lines tab;
* the first line made from a department's form is its type's own
  (``StoreBookLine.type_key`` links the two), in Sales or Tenders by
  the type's ``book_side``; every department of that type lands on it
  until the store puts one elsewhere. A line in Tenders subtracts,
  because the register reports money paid out as a minus amount;
* a department whose type has no line is on no line; the day lists it.

So "Lottery cashed" and "Lotto cashed" can have a line each; a
store that keeps one "Lotto payout" line puts both departments on it.

**A negative department** (``Department.is_negative_sales``, the prompt:
"a minus POS value shows plus in OUT") pays money out whatever its
type, so it lands on a Tenders line: its type's own line when the type
is already ``out``, else a second line for the type's payouts
("<type> payout", key ``<type>:out``, ``payout_key``).
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import DEFAULT_BOOK_LINES, DepartmentType
from api.Modules.StoreBook.Models import (
    COLUMN_CATEGORY, StoreBookLine, line_key,
)
from api.Modules.StoreBook.Services import StoreBookError

# The starting types whose sales already have a place on the sheet
# (merchandise in the tax report's split, fuel on the built-in fuel
# line). A type's own ``book_line`` decides (superadmin).
BUILTIN_TYPES: frozenset[str] = frozenset(DEFAULT_BOOK_LINES)
_NAME_MAX = 40
# ``StoreBookLine.type_key`` of the payout line of a type whose own line
# is in Sales: where its negative departments land.
PAYOUT_SUFFIX = ":out"


def payout_key(type_key: str) -> str:
    return f"{type_key}{PAYOUT_SUFFIX}"


def split_type_key(stored: str) -> tuple[str, bool]:
    """(the department type, whether it is the payout line)."""
    if stored.endswith(PAYOUT_SUFFIX):
        return stored[: -len(PAYOUT_SUFFIX)], True
    return stored, False


def line_type_key(type_key: str, *, negative: bool, side: str) -> str:
    """The ``type_key`` of the line a department of ``type_key`` lands
    on: the type's own line, or its payout line for a negative
    department of a type whose own line is in Sales."""
    return payout_key(type_key) if negative and side != "out" else type_key


def type_lines(db: Session, store_id: int) -> dict[str, StoreBookLine]:
    """``{type key: the store's line for it}``."""
    return {
        str(line.type_key): line
        for line in db.query(StoreBookLine).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
            StoreBookLine.type_key.isnot(None),
        ).order_by(StoreBookLine.id)
    }


def type_line_targets(db: Session, store_id: int) -> dict[str, tuple[str, int]]:
    """``{type key: (line key, effect)}`` for the store's type lines
    (payout lines under ``<type>:out``). A line in Tenders subtracts
    (money paid out arrives as a minus amount), any other adds."""
    return {
        kind: (line_key(int(line.id)), -1 if line.column == "tenders" else 1)
        for kind, line in type_lines(db, store_id).items()
    }


def _free_name(db: Session, store_id: int, name: str) -> str:
    taken = {
        str(n).lower() for (n,) in db.query(StoreBookLine.name).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
        ) if n
    }
    candidate = name[:_NAME_MAX]
    n = 2
    while candidate.lower() in taken:
        suffix = f" {n}"
        candidate = name[: _NAME_MAX - len(suffix)] + suffix
        n += 1
    return candidate


# A type line's category, by what the type earns.
TYPE_CATEGORY: dict[str, str] = {
    "full_sale": "revenue",
    "commission_only": "liability",
    "pass_through": "liability",
    "offset_expense": "expense",
}


def type_categories(db: Session) -> dict[str, str]:
    """``{type key: its lines' category}``."""
    return {
        str(key): TYPE_CATEGORY.get(str(mode or ""), "revenue")
        for key, mode in db.query(
            DepartmentType.key, DepartmentType.revenue_mode,
        )
    }


def line_category(line: StoreBookLine, by_type: dict[str, str]) -> str:
    """A store's own line's category: the one kept on it, else what its
    department type earns (``type_categories``), else what its column
    suggests. A type's line made before lines had a category holds
    none, and lottery money must not read as the store's sales."""
    if line.category:
        return str(line.category)
    kind = split_type_key(str(line.type_key))[0] if line.type_key else ""
    return by_type.get(kind) or COLUMN_CATEGORY.get(
        str(line.column or ""), "revenue",
    )


def fit_category(db: Session, line: StoreBookLine, dtype: DepartmentType) -> None:
    """A line of the store's own takes the category of the type whose
    departments go on it, so lottery money never reads as the store's
    sales. Only while it never held a figure: a day already past does
    not change. (The P&L names the ones left, ``pass_through_in_sales``.)"""
    category = TYPE_CATEGORY.get(str(dtype.revenue_mode or ""), "revenue")
    if category == "revenue" or line.source != "entry" or (
        str(line.category or "") != COLUMN_CATEGORY.get(str(line.column or ""))
    ):
        return                          # fits, or a person picked it
    from api.Modules.StoreBook.Models import StoreDailyLineValue
    if db.query(StoreDailyLineValue.id).filter_by(
        line_id=int(line.id),
    ).first() is None:
        line.category = category
        db.flush()


def store_codes(db: Session, store_id: int) -> set[str]:
    """The codes the store's own lines have."""
    return {
        str(c) for (c,) in db.query(StoreBookLine.code).filter(
            StoreBookLine.store_id == store_id,
            StoreBookLine.builtin_key.is_(None),
            StoreBookLine.code.isnot(None),
        )
    }


def ensure_type_line(
    db: Session, store_id: int, type_key: str | None, *,
    negative: bool = False, name: str | None = None,
    user_id: int | None = None,
) -> StoreBookLine | None:
    """The store's line for a department of ``type_key`` (its payout
    line when ``negative``), made now when it has none. Called only
    because a person asked for the line (``department_line``), with the
    ``name`` they gave it; the type's name when left out. None for a
    type with a built-in place (merchandise, fuel) or one that does not
    exist. A line of the store's own that carries the line's name, made
    for no type, is linked instead of a second one. The caller commits."""
    kind = str(type_key or "")
    if not kind:
        return None
    dtype = db.query(DepartmentType).filter_by(key=kind).first()
    if dtype is None or dtype.book_line:
        # Unknown, or its sales have a place of their own on the sheet.
        return None
    side = "out" if dtype.book_side == "out" else "in"
    key = line_type_key(kind, negative=negative, side=side)
    existing = type_lines(db, store_id).get(key)
    if existing is not None:
        return existing
    payout = key != kind
    column = "tenders" if side == "out" or payout else "sales"
    given = " ".join(str(name or "").split())
    name = given or str(dtype.name or kind) + (" payout" if payout else "")
    if len(name) > _NAME_MAX:
        raise StoreBookError(
            f"A line's name is at most {_NAME_MAX} characters.",
        )
    same_name = db.query(StoreBookLine).filter(
        StoreBookLine.store_id == store_id,
        StoreBookLine.builtin_key.is_(None),
        func.lower(StoreBookLine.name) == name.lower(),
    ).first()
    # Linked only when it can take the departments: typed (not worked
    # out from others) and on the side the money goes.
    if (
        same_name is not None and same_name.type_key is None
        and same_name.source == "entry" and same_name.column == column
    ):
        same_name.type_key = key
        fit_category(db, same_name, dtype)
        db.flush()
        return same_name
    if same_name is not None and given:
        raise StoreBookError(f"There is already a line named {same_name.name!r}.")
    last = (
        db.query(func.max(StoreBookLine.sort_order))
        .filter(StoreBookLine.store_id == store_id).scalar()
    )
    from api.Modules.StoreBook.Services.formulas import free_code
    free = _free_name(db, store_id, name)
    line = StoreBookLine(
        store_id=store_id, name=free,
        column=column,
        type_key=key, sort_order=int(last or 0) + 1, updated_by=user_id,
        # Its account: a code from its name, a category from what the
        # type earns (a store may change both on the Lines tab).
        code=free_code(store_codes(db, store_id), free),
        category=TYPE_CATEGORY.get(str(dtype.revenue_mode or ""), "revenue"),
    )
    db.add(line)
    db.flush()
    return line


__all__ = [
    "BUILTIN_TYPES", "PAYOUT_SUFFIX", "TYPE_CATEGORY", "fit_category", "line_category", "type_categories", "store_codes", "ensure_type_line", "line_type_key",
    "payout_key", "split_type_key", "type_line_targets", "type_lines",
]
