"""A Daily book line made for a department type.

Until 2026-12-24 the app made such a line (``StoreBookLine.type_key``):
by itself, then when a store ticked a ready-made one. Now a person says
In or Out for each department and gets a line of its name
(``department_line``), but the lines stores already have go on taking
their type's departments, so the tests still need one.
"""
from api.Modules.DayClose.Models import DepartmentType
from api.Modules.StoreBook.Models import StoreBookLine
from api.Modules.StoreBook.Services.formulas import free_code
from api.Modules.StoreBook.Services.type_lines import (
    TYPE_CATEGORY, line_type_key, payout_key, store_codes, type_lines,
)


def ensure_type_line(db, store_id, kind, *, negative=False, user_id=None):
    """The store's line for ``kind`` (its payout line when
    ``negative``); None for a type with a built-in place."""
    dtype = db.query(DepartmentType).filter_by(key=kind).first()
    if dtype is None or dtype.book_line:
        return None
    side = "out" if dtype.book_side == "out" else "in"
    key = line_type_key(kind, negative=negative, side=side)
    have = type_lines(db, store_id).get(key)
    if have is not None:
        return have
    payout = key == payout_key(kind)
    name = f"{dtype.name} payout" if payout else str(dtype.name)
    line = StoreBookLine(
        store_id=store_id, name=name[:40], type_key=key, updated_by=user_id,
        column="tenders" if side == "out" or payout else "sales",
        sort_order=len(type_lines(db, store_id)) + 1,
        code=free_code(store_codes(db, store_id), name),
        category=TYPE_CATEGORY.get(str(dtype.revenue_mode or ""), "revenue"),
    )
    db.add(line)
    db.flush()
    return line
