"""Developer — the files of Passport's BOInBox folder, read only.

What a back office wrote for Passport (``PosBoInBoxFile``): the BOInBox
tab of the store's Developer → Files. Nothing here is "imported" or
belongs to a business day, so the list has neither: it goes by the
moment a file was received, on the store's own calendar.
"""
from __future__ import annotations

import gzip
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, defer

from api.Core.Clock import iso_or_none, local_day_start_utc
from api.Core.Pagination import PaginationParams, paginate
from api.Modules.Developer.Services import (
    DeveloperQueryError, declared_encoding, xml_text,
)
from api.Modules.PosImport.Models import PosBoInBoxFile
from api.Modules.PosImport.Services.boinbox import (
    KIND_FUEL_PRICE, KIND_ITEM, KIND_REPORT_REQUEST, KINDS, without_secrets,
)

SORTS = {
    "received": PosBoInBoxFile.received_at,
    "filename": PosBoInBoxFile.filename,
    "size": PosBoInBoxFile.size_bytes,
}


def boinbox_row(f: PosBoInBoxFile) -> dict[str, Any]:
    return {
        "id": f.id,
        "filename": f.filename,
        "kind": f.kind,
        "document": f.document,
        "size_bytes": f.size_bytes,
        "received_at": iso_or_none(f.received_at),
    }


def _summary(db: Session, store_id: int) -> dict[str, Any]:
    """Every BOInBox file the store has, whatever the list's filters."""
    counts: dict[str, int] = {}
    last: datetime | None = None
    for kind, n, newest in (
        db.query(
            PosBoInBoxFile.kind, func.count(PosBoInBoxFile.id),
            func.max(PosBoInBoxFile.received_at),
        )
        .filter(PosBoInBoxFile.store_id == store_id)
        .group_by(PosBoInBoxFile.kind)
    ):
        counts[kind] = int(n)
        last = max(last, newest) if last else newest
    return {
        "files": sum(counts.values()),
        "item": counts.get(KIND_ITEM, 0),
        "fuel_price": counts.get(KIND_FUEL_PRICE, 0),
        "report_request": counts.get(KIND_REPORT_REQUEST, 0),
        "last_received_at": iso_or_none(last),
    }


def list_boinbox_files(
    db: Session, store_id: int, pagination: PaginationParams, *,
    q: str = "", kind: str = "",
    start: date | None = None, end: date | None = None,
    sort: str = "received", direction: str = "desc",
) -> dict[str, Any]:
    """One page of the store's BOInBox files, newest first by default.
    The dates are the store's own calendar days of receiving."""
    from api.Modules.Tenancy.Models import Store

    if kind and kind not in KINDS:
        raise DeveloperQueryError(f"Unknown kind {kind!r}.")
    if sort not in SORTS:
        raise DeveloperQueryError(f"Unknown sort {sort!r}.")
    if direction not in ("asc", "desc"):
        raise DeveloperQueryError(f"Unknown direction {direction!r}.")
    if start and end and start > end:
        raise DeveloperQueryError("The start date is after the end date.")
    store = db.get(Store, store_id)
    zone = str(store.timezone or "") if store is not None else None

    query = (
        db.query(PosBoInBoxFile)
        .options(defer(PosBoInBoxFile.content_gz))
        .filter(PosBoInBoxFile.store_id == store_id)
    )
    needle = q.strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(or_(
            PosBoInBoxFile.filename.ilike(like),
            PosBoInBoxFile.document.ilike(like),
        ))
    if kind:
        query = query.filter(PosBoInBoxFile.kind == kind)
    if start is not None:
        query = query.filter(
            PosBoInBoxFile.received_at >= local_day_start_utc(start, zone),
        )
    if end is not None and end < date.max:
        query = query.filter(
            PosBoInBoxFile.received_at
            < local_day_start_utc(end + timedelta(days=1), zone),
        )
    column: Any = SORTS[sort]
    query = query.order_by(
        column.desc() if direction == "desc" else column.asc(),
        PosBoInBoxFile.id.desc(),
    )
    return paginate(
        query, pagination, adapter=boinbox_row,
        extras={"summary": _summary(db, store_id)},
    )


def _get(db: Session, store_id: int, file_id: int) -> PosBoInBoxFile | None:
    return (
        db.query(PosBoInBoxFile)
        .filter_by(id=file_id, store_id=store_id)
        .first()
    )


def _content(f: PosBoInBoxFile) -> bytes:
    """What is shown: cleaned again, for a file kept before a name was
    known to hold a secret."""
    return without_secrets(gzip.decompress(f.content_gz))


def boinbox_raw(
    db: Session, store_id: int, file_id: int,
) -> tuple[str, bytes, str] | None:
    """(file name, its bytes, their encoding), or None."""
    f = _get(db, store_id, file_id)
    if f is None:
        return None
    raw = _content(f)
    return f.filename, raw, declared_encoding(raw)


def boinbox_detail(
    db: Session, store_id: int, file_id: int,
) -> dict[str, Any] | None:
    f = _get(db, store_id, file_id)
    if f is None:
        return None
    return {"file": boinbox_row(f), **xml_text(_content(f))}


__all__ = ["boinbox_detail", "boinbox_raw", "boinbox_row", "list_boinbox_files"]
