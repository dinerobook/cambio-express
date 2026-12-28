"""What a person types into a box that searches items, or their sales.

A part of the name, or the scan code from its first digit on, also
while it is being typed: zeros in front, blanks and dashes do not count.
A whole barcode is found however it is written, as a scan finds it
(``barcodes.py``).
``%`` and ``_`` are letters like any other here.
"""
from __future__ import annotations

from functools import reduce
from operator import or_
from typing import Any

from sqlalchemy import func

from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.Catalog.Services.barcodes import (
    clean_code, digits_typed, spellings,
)


def code_says(column: Any, typed: str) -> Any:
    """The rows whose scan code (``column``) this is, or begins with it."""
    ways = [column.istartswith(clean_code(typed), autoescape=True)]
    if digits := digits_typed(typed).lstrip("0"):
        ways.append(func.ltrim(column, "0").startswith(digits))
    if len(also := spellings(typed)) > 1:
        ways.append(column.in_(also))
    return reduce(or_, ways)


def item_says(typed: str) -> Any:
    """The items these words are about; None = nothing was typed."""
    needle = typed.strip()
    if not needle:
        return None
    return PriceBookItem.name.icontains(needle, autoescape=True) | code_says(
        PriceBookItem.pos_code, needle)


__all__ = ["code_says", "item_says"]
