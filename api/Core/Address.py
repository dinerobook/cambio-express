"""A US postal address, the one way the app stores and checks one.

The owner (2026-12-07): "address wala kardo jo usa ka standard ha dono
per karna user aur store dono per". The standard is USPS Publication 28
(and the web's autofill names): **line 1** (street and number),
**line 2** (apartment, suite, unit; optional), **city**, **state** (its
2-letter USPS code) and **ZIP** (5 digits, or ZIP+4).

A store, a login and an employee record each hold these five parts
(the record calls line 1 ``address_line1``). ``address`` is line 1:
the column already held the whole free-text address, so an address
saved before the split keeps showing as line 1. Every part is
optional; a part that is filled in must be valid (a state on the USPS
list, a ZIP of 5 or 9 digits). ``clean_address`` checks and tidies the
parts and names the field it refuses; ``format_address`` writes them as
one line ("123 Main St, Ste 4, Houston, TX 77001") for a receipt, a
list or a search.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

# USPS 2-letter codes: the 50 states, DC and the inhabited territories.
US_STATES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida",
    "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky",
    "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio",
    "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
    "AS": "American Samoa", "GU": "Guam",
    "MP": "Northern Mariana Islands", "PR": "Puerto Rico",
    "VI": "U.S. Virgin Islands",
}

# The timezone most of each state is in, as an IANA name on
# ``Clock.TIMEZONE_CHOICES``; the territories have none on that list.
# "Detect from address" on Store settings keeps the same table
# (frontend/src/lib/timezoneFromAddress.ts;
# tests/Modules/Auth/test_state_timezone.py compares the two).
_ZONE_STATES: dict[str, str] = {
    "America/New_York": (
        "CT DE FL GA ME MD MA NH NJ NY NC OH PA RI SC VT VA WV DC IN MI KY"
    ),
    "America/Chicago": "AL AR IL IA KS LA MN MS MO NE ND OK SD TN TX WI",
    "America/Denver": "CO ID MT NM UT WY",
    "America/Phoenix": "AZ",
    "America/Los_Angeles": "CA NV OR WA",
    "America/Anchorage": "AK",
    "Pacific/Honolulu": "HI",
}
_STATE_ZONE = {
    state: zone for zone, states in _ZONE_STATES.items()
    for state in states.split()
}


def timezone_for_state(state: str | None) -> str:
    """The timezone a new store starts with (owner, 2026-12-29), "" for
    a state left empty or a territory. A first answer: Store settings →
    General changes it."""
    return _STATE_ZONE.get((state or "").strip().upper(), "")


LINE_MAX = 255
CITY_MAX = 60
_ZIP = re.compile(r"^(\d{5})(?:-?(\d{4}))?$")


class AddressError(ValueError):
    """A part was refused: ``field`` (``city``, ``state`` ...) and the
    sentence."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


@dataclass(frozen=True)
class UsAddress:
    address: str = ""
    address_line2: str = ""
    city: str = ""
    state: str = ""
    zip_code: str = ""


def clean_zip(value: str | None) -> str:
    """``12345`` or ``12345-6789`` (9 digits get their dash); raises
    ``AddressError`` on anything else. Blank stays blank."""
    raw = re.sub(r"\s+", "", value or "")
    if not raw:
        return ""
    m = _ZIP.match(raw)
    if m is None:
        raise AddressError(
            "zip_code", "Enter a 5-digit ZIP code, or ZIP+4 (12345-6789).",
        )
    return m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")


def clean_address(
    *, address: str | None = "", address_line2: str | None = "",
    city: str | None = "", state: str | None = "", zip_code: str | None = "",
) -> UsAddress:
    """Trim every part, upper-case the state and tidy the ZIP; raise
    ``AddressError`` naming the first part that is wrong."""
    line1 = " ".join((address or "").split())
    line2 = " ".join((address_line2 or "").split())
    town = " ".join((city or "").split())
    code = (state or "").strip().upper()
    if len(line1) > LINE_MAX:
        raise AddressError("address", "Address line 1 is too long.")
    if len(line2) > LINE_MAX:
        raise AddressError("address_line2", "Address line 2 is too long.")
    if len(town) > CITY_MAX:
        raise AddressError("city", "The city name is too long.")
    if code and code not in US_STATES:
        raise AddressError("state", "Pick a US state.")
    return UsAddress(
        address=line1, address_line2=line2, city=town, state=code,
        zip_code=clean_zip(zip_code),
    )


def format_address(
    address: str | None = "", address_line2: str | None = "",
    city: str | None = "", state: str | None = "", zip_code: str | None = "",
) -> str:
    """One line, the way an envelope reads left to right:
    ``123 Main St, Ste 4, Houston, TX 77001``. Empty parts drop out."""
    last = " ".join(p for p in (state or "", zip_code or "") if p)
    parts = [address or "", address_line2 or "", city or "", last]
    return ", ".join(p.strip() for p in parts if p and p.strip())


def address_of(obj: Any) -> UsAddress:
    """The five parts held by a row (a ``Store`` or a ``User``)."""
    return UsAddress(
        address=getattr(obj, "address", "") or "",
        address_line2=getattr(obj, "address_line2", "") or "",
        city=getattr(obj, "city", "") or "",
        state=getattr(obj, "state", "") or "",
        zip_code=getattr(obj, "zip_code", "") or "",
    )


def set_address(obj: Any, addr: UsAddress) -> None:
    """Write the five parts onto a row."""
    obj.address = addr.address
    obj.address_line2 = addr.address_line2
    obj.city = addr.city
    obj.state = addr.state
    obj.zip_code = addr.zip_code


ADDRESS_PARTS: tuple[str, ...] = (
    "address", "address_line2", "city", "state", "zip_code",
)


def update_address(obj: Any, **given: str | None) -> bool:
    """Change the parts that were sent (None = leave as is), check the
    result and write it onto the row. Returns True when anything
    changed. Raises ``AddressError`` like ``clean_address``. Nothing
    sent = nothing touched (an old address is never rewritten by a
    save that did not change it)."""
    if all(given.get(k) is None for k in ADDRESS_PARTS):
        return False
    merged = {
        k: (given[k] if given.get(k) is not None else getattr(address_of(obj), k))
        for k in ADDRESS_PARTS
    }
    clean = clean_address(**merged)
    if clean == address_of(obj):
        return False
    set_address(obj, clean)
    return True


class UsAddressFields(BaseModel):
    """The five parts on a request body (all optional; ``clean_address``
    checks them)."""
    address:       str = Field("", max_length=LINE_MAX)
    address_line2: str = Field("", max_length=LINE_MAX)
    city:          str = Field("", max_length=CITY_MAX)
    state:         str = Field("", max_length=2)
    zip_code:      str = Field("", max_length=10)


def address_row(obj: Any) -> dict[str, str]:
    """The five parts of a row as a response dict."""
    a = address_of(obj)
    return {
        "address": a.address, "address_line2": a.address_line2,
        "city": a.city, "state": a.state, "zip_code": a.zip_code,
    }


__all__ = [
    "ADDRESS_PARTS", "AddressError", "CITY_MAX", "LINE_MAX", "US_STATES", "timezone_for_state",
    "UsAddress", "UsAddressFields",
    "address_of", "address_row", "clean_address", "clean_zip",
    "format_address", "set_address", "update_address",
]
