"""What a person types into a box that searches items, or their sales.

A part of the name, or the scan code from its first digit on, also
while it is being typed: zeros in front, blanks and dashes do not count.
A whole barcode is found however it is written, as a scan finds it
(``barcodes.py``). The vendor's own number for the item, as it stands on
the vendor's paper, finds it the same way; a scan never reads as one.
``%`` and ``_`` are letters like any other here.
"""
from __future__ import annotations

from functools import reduce
from operator import or_
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.Catalog.Services.barcodes import (
    clean_code, digits_typed, spellings,
)

# How many numbers one IN (...) query carries.
_CHUNK = 500


def code_says(column: Any, typed: str) -> Any:
    """The rows whose scan code (``column``) this is, or begins with it."""
    ways = [column.istartswith(clean_code(typed), autoescape=True)]
    if digits := digits_typed(typed).lstrip("0"):
        ways.append(func.ltrim(column, "0").startswith(digits))
    if len(also := spellings(typed)) > 1:
        ways.append(column.in_(also))
    return reduce(or_, ways)


def number_says(typed: str) -> Any:
    """The items whose vendor's number begins like this."""
    number, needle = PriceBookItem.item_number, typed.strip()
    ways = number.istartswith(needle, autoescape=True)
    if bare := needle.lstrip("0"):
        ways |= func.ltrim(number, "0").istartswith(bare, autoescape=True)
    return ways


def item_says(typed: str) -> Any:
    """The items these words are about; None = nothing was typed."""
    needle = typed.strip()
    if not needle:
        return None
    return (
        PriceBookItem.name.icontains(needle, autoescape=True)
        | code_says(PriceBookItem.pos_code, needle)
        | number_says(needle)
    )


def items_numbered(
    db: Session, store_id: int, typed: Iterable[str], vendor_id: int | None = None,
) -> dict[str, PriceBookItem]:
    """The one item whose vendor's number each of these is, by the number
    as it was typed. Not there where two have it: that is for the person
    to choose. ``vendor_id``: on an invoice of this vendor, whose numbers
    are no other vendor's; an item that has no vendor yet may be
    theirs."""
    bare = {one: one.strip().lstrip("0").lower() for one in typed}
    wanted = sorted({number for number in bare.values() if number})
    column = func.lower(func.ltrim(PriceBookItem.item_number, "0"))
    having: dict[str, list[PriceBookItem]] = {}
    for i in range(0, len(wanted), _CHUNK):
        for item, number in db.query(PriceBookItem, column).filter(
            PriceBookItem.store_id == store_id,
            PriceBookItem.is_active.is_(True), column.in_(wanted[i:i + _CHUNK]),
        ):
            having.setdefault(str(number), []).append(item)
    if vendor_id is not None:
        having = {
            number: [item for item in items if item.vendor_id == vendor_id] or [
                item for item in items if item.vendor_id is None
            ] for number, items in having.items()
        }
    return {
        one: having[number][0] for one, number in bare.items()
        if len(having.get(number, [])) == 1
    }


__all__ = ["code_says", "item_says", "items_numbered"]
