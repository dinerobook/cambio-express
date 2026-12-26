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
"""
from __future__ import annotations

import gzip
import hashlib
import re
from dataclasses import dataclass

from defusedxml import ElementTree as SafeET
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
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
    digest = hashlib.sha256(content).hexdigest()
    existing = (
        db.query(PosBoInBoxFile)
        .filter_by(store_id=store_id, filename=filename, content_sha256=digest)
        .first()
    )
    if existing is not None:
        return BoInBoxResult(file=existing, duplicate=True)
    kind, document = describe(content)
    row = PosBoInBoxFile(
        store_id=store_id, filename=filename, kind=kind, document=document,
        size_bytes=len(content), content_sha256=digest,
        content_gz=gzip.compress(content), received_at=utc_now(),
    )
    db.add(row)
    db.flush()
    return BoInBoxResult(file=row, duplicate=False)


__all__ = [
    "BoInBoxResult", "KINDS", "KIND_FUEL_PRICE", "KIND_ITEM", "KIND_OTHER",
    "KIND_REPORT_REQUEST", "describe", "stage_boinbox_file",
]
