"""Scan codes → one identity per product.

The same can of soda reaches us in several spellings: a 12-digit UPC-A
from a Modisoft export, an 11-digit code with the check digit left off,
a 13-digit EAN, or any of them zero-padded to 14. Two stores share a
product (the universal catalog, ``retail_product``) when their codes
reduce to the same key, so every spelling is normalized here and
nowhere else.

The rule is the owner's (2026-12-25: "chote upc ho ya bare, universal
mein nahi hai toh jane do; koi digital length nahi lagao, log custom
upc bhi banate hain", "phir bhi tum 5 rakhna"):

* **5 characters or more is shared.** The key is the GTIN-14 of a real
  barcode, else the code as typed: a code a store made itself, one with
  a wrong check digit, one with letters.
* **1 to 4 characters stays the store's own**: "1" is a paper bag at one
  store and a hot dog at the next.
* No code is refused for its length (``MAX_CODE_LENGTH`` is only what
  the column holds, more than any barcode).

Register exports drop digits. Two shapes were checked against a second
store's export (2026-11-18, two Modisoft price books): an 11-digit code
is a UPC-A without its check digit (45 of 112 then matched the other
store, none as typed) and a 10-digit code is a UPC-A without its
leading zero and check digit (94 of 228 matched, none as typed).

Papers print a barcode in groups ("0 12345-67890 5", "12345-67890"); no
register code has a space or a dash in it (3,020 of them read on
2026-12-27). So they are no part of a barcode (``clean_code``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Container, Iterable, Literal

from api.Modules.Catalog.Models import CODE_LENGTH

ScanKind = Literal["gtin", "custom", "store", "invalid"]

MAX_CODE_LENGTH = CODE_LENGTH
# A code of this many characters or more is shared by every store.
SHARED_FROM = 5


@dataclass(frozen=True)
class ScanCode:
    raw: str
    # gtin = a real barcode; custom = shared as typed; store = this
    # store's own; invalid = no code at all.
    kind: ScanKind
    # What the shared product is found by (kind gtin or custom).
    key: str | None = None
    # Why a code is invalid: "empty", "all_zeros", "too_long".
    # "check_digit_added" marks a 10/11-digit UPC-A that arrived
    # without its check digit.
    note: str = ""


def check_digit(body: str) -> int:
    """GS1 mod-10 check digit for the digits before it (same rule for
    GTIN-8, UPC-A, EAN-13 and GTIN-14)."""
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


def has_valid_check_digit(code: str) -> bool:
    if not code.isdigit() or len(code) < 2:
        return False
    return check_digit(code[:-1]) == int(code[-1])


_GROUPED = re.compile(r"[\s\-\u2010-\u2015\u2212]+")
# A code of this many digits or more is a barcode; a shorter one may be
# a store's own ("1-2").
_BARCODE_FROM = 8


def digits_typed(raw: object) -> str:
    """The digits of a code that is still being typed, as far as they
    go ("28400-724"); "" when it is no barcode yet, or none at all."""
    code = str(raw if raw is not None else "").strip()
    bare = _GROUPED.sub("", code)
    if not (bare.isascii() and bare.isdigit()):
        return ""
    return bare if bare == code or len(bare) >= SHARED_FROM else ""


def clean_code(raw: object) -> str:
    """The code as the register has it: the spaces and dashes a paper
    prints a barcode's digits with are taken out. Any other code is as
    it was typed."""
    code = str(raw if raw is not None else "").strip()
    bare = _GROUPED.sub("", code)
    whole = len(bare) >= _BARCODE_FROM and bare.isascii() and bare.isdigit()
    return bare if whole else code


def normalize_scan_code(raw: object) -> ScanCode:
    code = clean_code(raw)
    if not code:
        return ScanCode(code, "invalid", note="empty")
    if len(code) > MAX_CODE_LENGTH:
        return ScanCode(code, "invalid", note="too_long")
    if set(code) == {"0"}:
        return ScanCode(code, "invalid", note="all_zeros")
    n = len(code)
    if n < SHARED_FROM:
        return ScanCode(code, "store")
    if code.isascii() and code.isdigit():
        if n in (8, 12, 13, 14) and has_valid_check_digit(code):
            return ScanCode(code, "gtin", code.zfill(14))
        if n in (10, 11):
            # UPC-A without its check digit (11) or without its leading
            # zero and check digit (10): see the module docstring.
            body = code.zfill(11)
            full = body + str(check_digit(body))
            return ScanCode(code, "gtin", full.zfill(14), "check_digit_added")
    return ScanCode(code, "custom", code.upper())


def short_barcode_in_full(raw: object) -> str | None:
    """The 12 digits a short barcode (UPC-E, the 8 digits on a can or a
    small pack) stands for; None when it is not one. A scanner reads the
    short one, a price book often has the long one."""
    code = clean_code(raw)
    if len(code) != 8 or not (code.isascii() and code.isdigit()) or code[0] not in "01":
        return None
    a, last = code[1:6], code[6]
    if last in "012":
        body = f"{a[:2]}{last}0000{a[2:]}"
    elif last == "3":
        body = f"{a[:3]}00000{a[3:]}"
    elif last == "4":
        body = f"{a[:4]}00000{a[4]}"
    else:
        body = f"{a}0000{last}"
    full = f"{code[0]}{body}{code[7]}"
    return full if has_valid_check_digit(full) else None


def _short_ones(full: str) -> list[str]:
    """The short barcodes that stand for these 12 digits."""
    if len(full) != 12:
        return []
    a, b, end = full[1:6], full[6:11], full[11]
    made = (
        a[:2] + b[2:] + a[2], a[:3] + b[3:] + "3", a[:4] + b[4:] + "4", a + b[4:],
    )
    return [
        code for code in (full[0] + body + end for body in made)
        if short_barcode_in_full(code) == full
    ]


def code_in_full(raw: object) -> str:
    """The code as the register sends it: a short barcode's 12 digits,
    any other code as it is."""
    code = clean_code(raw)
    return short_barcode_in_full(code) or code


def shown_code(key: str) -> str:
    """A shared product's key the way it is printed under its barcode:
    a GTIN-14 without the zeros that only pad it."""
    if len(key) != 14 or not has_valid_check_digit(key):
        return key
    for zeros, digits in ((6, 8), (2, 12), (1, 13)):
        if key.startswith("0" * zeros) and (digits != 8 or key[6] != "0"):
            return key[zeros:]
    return key


def inside_box(raw: object) -> str | None:
    """The barcode of what is in a box, from the barcode on the box; None
    when it is not one. 14 digits that begin with 1 to 8 are a box of
    one item: the item's own digits without its check digit, then the
    box's (GS1 General Specifications 2.1.7). How many are in it is not
    in there. 9 is goods sold by weight, 0 no box."""
    code = clean_code(raw)
    if len(code) != 14 or code[0] not in "12345678" or not has_valid_check_digit(code):
        return None
    body = "0" + code[1:13]
    return shown_code(body + str(check_digit(body)))


def _with_its_zeros(raw: str) -> str | None:
    """9 to 11 digits that are a whole UPC-A but for the zeros it begins
    with: people skip the small one left of the bars, Excel drops all."""
    whole = raw.zfill(12)
    if 9 <= len(raw) <= 11 and raw.isascii() and has_valid_check_digit(whole):
        return whole
    return None


def keys_of(raw: object, own: Container[str] = ()) -> list[str]:
    """The barcodes this code may stand for, the likeliest first: two
    codes with one in common are one product. A short barcode is its 12
    digits, unless the register sells it exactly as it is (``own``): a
    store may make a code that reads like one."""
    code = normalize_scan_code(raw)
    full = None if code.raw in own else short_barcode_in_full(code.raw)
    ways = (code.raw, _with_its_zeros(code.raw)) if full is None else (full,)
    keys = [normalize_scan_code(way).key for way in ways if way is not None]
    return [key for key in keys if key is not None]


def written(raw: object) -> list[str]:
    """Every way a register may write this very barcode: as it is, padded
    to 13 or 14, a UPC-A without its first zeros or its check digit."""
    code = normalize_scan_code(raw)
    out = [code.raw]
    if code.kind == "gtin" and code.key is not None:
        out += [
            code.key[zeros:] for zeros in range(7)
            if code.key.startswith("0" * zeros)
        ]
        if code.key.startswith("00"):
            body = code.key[2:-1]
            out += [body] + ([body[1:]] if body.startswith("0") else [])
    return list(dict.fromkeys(c for c in out if c))


def spellings(raw: object) -> list[str]:
    """Those (``written``), then what the code may also stand for: a
    short barcode and its 12 digits for each other, and 9 to 11 digits
    for the 12 they are with their first zeros. The one is a spelling of
    the other whichever is asked."""
    code = normalize_scan_code(raw)
    out = written(raw)
    for whole in (short_barcode_in_full(code.raw), _with_its_zeros(code.raw)):
        if whole is not None:
            out += [*written(whole), *_short_ones(whole)]
    if code.kind == "gtin" and code.key is not None and code.key.startswith("00"):
        out += _short_ones(code.key[2:])
    return list(dict.fromkeys(out))


def near_codes(codes: Iterable[str]) -> set[str]:
    """Every code that may be read as one of these, and every other that
    one of those may be read as: two barcodes may both be written as the
    same digits, where those are fewer than a whole one's 12."""
    near = {way for code in codes for way in spellings(code)}
    return near | {
        way for code in near if len(code) < 12 for way in spellings(code)
    }


def whose_sales(
    codes: Iterable[str], deleted: Iterable[str] = (),
) -> dict[str, str]:
    """Every code the register may send for these items → the one of them
    it is a sale of. ``codes``: every item's own that may be meant, the
    oldest first, and the ``deleted`` ones'. A code is its own item's;
    one written another way is the item's of that barcode; and a short
    barcode and its 12 digits stand for each other where neither is
    somebody's own, a deleted one's too: the register sends a real one's
    12 digits, so the short one is a code the store made. What no item
    there is may mean, is the deleted one's."""
    mine, gone = list(dict.fromkeys(codes)), list(dict.fromkeys(deleted))
    out = {code: code for code in mine}
    for items, ways in (
        (mine, written), (gone, lambda code: [code]), (mine, spellings),
        (gone, written), (gone, spellings),
    ):
        for code in items:
            for way in ways(code):
                out.setdefault(way, code)
    return out


__all__ = [
    "MAX_CODE_LENGTH", "SHARED_FROM", "ScanCode", "ScanKind", "check_digit",
    "clean_code", "code_in_full", "has_valid_check_digit", "inside_box",
    "keys_of", "near_codes", "normalize_scan_code",
    "short_barcode_in_full", "shown_code", "spellings", "whose_sales",
    "written",
]
