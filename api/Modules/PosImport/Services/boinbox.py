"""PosImport — the files of Passport's BOInBox folder, kept to look at.

BOOutBox is what Passport writes for the back office: the register's
files, which make the books (``agent.stage_journal_file``). BOInBox is
the other way round: what a back office (Modisoft today) writes FOR
Passport — item changes, fuel prices, requests for a report. The owner
wants to see those too (2026-12-25: Developer → Files, one tab per
folder), so DineroBook Processor sends them to their own route.

They live in a table of their own, ``PosBoInBoxFile``, and nothing
that books a day, fills a price book or counts a file ever reads it.
Never stage one as a ``PosJournalFile``.

A file is kept as it came whether it can be read or not. ``kind`` and
``document`` only say what it is, from its first element. The same
name with the same content is a duplicate; the same name with other
content is another file, because a back office may use a name again.

One thing is not kept: a password. An EmployeeMaintenance file carries
every cashier's SecurityCode, so what such an element or attribute
holds is blanked before anything is stored, or hashed
(``without_secrets``).
"""
from __future__ import annotations

import gzip
import hashlib
import re
from dataclasses import dataclass

from defusedxml import ElementTree as SafeET
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Core.Database import one_row_made
from api.Modules.PosImport.Models import PosBoInBoxFile
from api.Modules.PosImport.Services.agent import clean_upload_name

KIND_ITEM = "item"
KIND_FUEL_PRICE = "fuel_price"
KIND_REPORT_REQUEST = "report_request"
KIND_OTHER = "other"
KINDS = (KIND_ITEM, KIND_FUEL_PRICE, KIND_REPORT_REQUEST, KIND_OTHER)

# FGMEODBYPOSITIONREQUESTV333, TPMBYTANKREQV333, DATAREREQUESTV320.
_REPORT_REQUEST = re.compile(r"REQ(UEST)?V\d+$")
_WRAPPER = "NAXML-MaintenanceRequest"
_KIND_OF_DOCUMENT = {
    "ItemMaintenance": KIND_ITEM,
    "FuelGradeMaintenance": KIND_FUEL_PRICE,
    "FuelPriceMaintenance": KIND_FUEL_PRICE,
}


# A cashier's or a person's secret, by the name of what holds it.
_SECRET = (
    r"(?:[\w.-]*(?:password|passwd|passcode|security-?code|pin-?code"
    r"|pin-?number)[\w.-]*|pin)"
)
_SECRET_ELEMENT = re.compile(
    rf"(<(?P<tag>(?:[\w.-]+:)?{_SECRET})(?:\s[^<>]*)?(?<!/)>)"
    r".*?(?P<end></(?P=tag)\s*>|\Z)",
    re.IGNORECASE | re.DOTALL,
)
_SECRET_ATTRIBUTE = re.compile(
    rf"(\s(?:[\w.-]+:)?{_SECRET}\s*=\s*)(\"[^\"]*\"|'[^']*')",
    re.IGNORECASE,
)


def without_secrets(content: bytes) -> bytes:
    """The file with every password and security code emptied; the
    rest byte for byte as it came. Works on the text, not the parsed
    XML, so a file nobody can read is cleaned too."""
    # latin-1 gives every byte back as it was; UTF-16 is the one
    # encoding a back office might use that is not ASCII underneath.
    encoding = "latin-1"
    if content[:2] == b"\xff\xfe" or content[1:2] == b"\x00":
        encoding = "utf-16-le"
    elif content[:2] == b"\xfe\xff" or content[:1] == b"\x00":
        encoding = "utf-16-be"
    tail = b""
    if encoding != "latin-1" and len(content) % 2:  # cut off mid-letter
        content, tail = content[:-1], content[-1:]
    text = content.decode(encoding, errors="surrogatepass")
    clean = _SECRET_ELEMENT.sub(r"\1\g<end>", text)
    clean = _SECRET_ATTRIBUTE.sub(r'\1""', clean)
    if clean == text:
        return content + tail
    return clean.encode(encoding, errors="surrogatepass") + tail


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def describe(content: bytes) -> tuple[str, str]:
    """(kind, document name) of a BOInBox file: its first element, or
    the first ``…Maintenance`` inside a NAXML-MaintenanceRequest.
    ("other", "") when it is not XML."""
    try:
        root = SafeET.fromstring(content)
    except Exception:  # noqa: BLE001 — any unreadable file is "other"
        return KIND_OTHER, ""
    name = _local(root.tag)
    if name == _WRAPPER:
        name = next(
            (
                _local(child.tag) for child in root
                if _local(child.tag).endswith("Maintenance")
            ),
            name,
        )
    if _REPORT_REQUEST.search(name.upper()):
        return KIND_REPORT_REQUEST, name[:80]
    return _KIND_OF_DOCUMENT.get(name, KIND_OTHER), name[:80]


@dataclass(frozen=True)
class BoInBoxResult:
    file: PosBoInBoxFile
    duplicate: bool


def stage_boinbox_file(
    db: Session, store_id: int, *, filename: str, content: bytes,
) -> BoInBoxResult:
    """Keep one BOInBox file. Safe to send again. Raises
    ``PosImportError`` for no name or a file over the upload limit.
    Caller commits."""
    filename = clean_upload_name(filename, content)
    content = without_secrets(content)
    digest = hashlib.sha256(content).hexdigest()
    kind, document = describe(content)
    row, made = one_row_made(
        db, PosBoInBoxFile,
        {"store_id": store_id, "filename": filename, "content_sha256": digest},
        kind=kind, document=document, size_bytes=len(content),
        content_gz=gzip.compress(content), received_at=utc_now(),
    )
    return BoInBoxResult(file=row, duplicate=not made)


__all__ = [
    "BoInBoxResult", "KINDS", "KIND_FUEL_PRICE", "KIND_ITEM", "KIND_OTHER",
    "KIND_REPORT_REQUEST", "describe", "stage_boinbox_file",
    "without_secrets",
]
