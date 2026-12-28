"""The code that opens Advanced settings in DineroBook Manager.

Owner, 2026-12-27: the Manager's window shows only "Connect to
DineroBook" and the Windows service; everything else (where the
register is read, what is sent and deleted, the log) opens with one
code that only the superadmin has, the same for every computer. The
superadmin sees it on Account → Devices and reads it to whoever sits
at the store computer; the Manager asks the server whether it is right
(``POST /posimport/agent/advanced-code``), so the code is never inside
the program or on that computer.

Nothing secret is stored: the code is worked out from the server's own
key and a random mark in ``platform_setting``, so the superadmin can
read it again on any day and a copy of the database does not give it
away. "Make a new code" writes a new mark and the old code stops
working at once. With no mark yet there is a code all the same: reading
it never writes (invariant 17).

8 characters of a 27-letter alphabet is about 38 bits; the route's rate
limit (50 an hour for an address) keeps guessing out of reach.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from sqlalchemy.orm import Session

from api.Core.Config import settings
from api.Modules.PosImport.Services.pairing import (
    PAIRING_ALPHABET, format_pairing_code, normalize_pairing_code,
)
from api.Modules.Superadmin.Models import get_setting, set_setting

ADVANCED_CODE_LENGTH = 8
_MARK = "manager_advanced_code_mark"


def _raw(db: Session) -> str:
    digest = hmac.new(
        settings.secret_key.encode(),
        b"manager-advanced-code:" + get_setting(db, _MARK).encode(),
        hashlib.sha256,
    ).digest()
    number, code = int.from_bytes(digest, "big"), ""
    for _ in range(ADVANCED_CODE_LENGTH):
        number, at = divmod(number, len(PAIRING_ALPHABET))
        code += PAIRING_ALPHABET[at]
    return code


def advanced_code(db: Session) -> str:
    """The code as it is read out: "K7M4-Q2XP"."""
    return format_pairing_code(_raw(db))


def renew_advanced_code(db: Session) -> str:
    """Another code; the one before stops working. Caller commits."""
    set_setting(db, _MARK, secrets.token_hex(16), commit=False)
    return advanced_code(db)


def opens_advanced(db: Session, typed: str) -> bool:
    """Is this the code? Lower case, spaces and dashes do not matter."""
    return hmac.compare_digest(normalize_pairing_code(typed), _raw(db))


__all__ = [
    "ADVANCED_CODE_LENGTH", "advanced_code", "opens_advanced",
    "renew_advanced_code",
]
