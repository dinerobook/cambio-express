"""Check cashing — our copy of the Treasury's sanctions list.

The Specially Designated Nationals (SDN) list is published by OFAC as
plain files, free and without a key. One copy serves every store. It
looks after itself: while a store with the check on is at work, the
first request after ``CHECK_EVERY`` starts a refresh behind the answer
(``refresh_if_due``), so nobody waits for it and no scheduled job is
needed. A failed refresh keeps the copy we have and tries again.

Rules: this module's ``INVARIANTS.md`` ("OFAC").
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
from datetime import datetime, timedelta

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import and_, delete, insert, or_, update
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now
from api.Core.Database import SessionLocal, one_row
from api.Core.Jobs import enqueue
from api.Modules.CheckCashing.Models import OfacEntry, OfacList

logger = logging.getLogger(__name__)

# The Treasury's Sanctions List Service. File layout:
# https://ofac.treasury.gov/media/29976/download (DAT_SPEC).
SOURCE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/"
# The list, its other names, and the remarks too long for the first.
FILES = ("SDN.CSV", "ALT.CSV", "SDN_COMMENTS.CSV")
TIMEOUT = 60.0
MAX_BYTES = 60 * 1024 * 1024

CHECK_EVERY = timedelta(hours=6)
RETRY_AFTER = timedelta(minutes=15)
# Older than this the cashier is told the list may be out of date.
STALE_AFTER = timedelta(days=3)
# The list holds many thousands; far fewer is a broken download.
MIN_ENTRIES = 5_000

# Ships and planes do not cash checks.
SKIPPED_KINDS = ("vessel", "aircraft")


class OfacListError(ValueError):
    pass


def _clean(value: str) -> str:
    value = value.strip()
    return "" if value == "-0-" else value


def _rows(data: bytes, width: int) -> list[list[str]]:
    """The rows of one of the files: no header, ``-0-`` for empty, and
    sometimes an end-of-file mark on a line of its own."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    reader = csv.reader(io.StringIO(text, newline=""))
    return [
        [_clean(v) for v in row] for row in reader
        if len(row) >= width and row[0].strip().isdigit()
    ]


def parse(sdn: bytes, alt: bytes, comments: bytes) -> list[dict[str, object]]:
    """The people and organizations of the list, as table rows."""
    aliases: dict[int, list[str]] = {}
    for row in _rows(alt, 4):
        if row[3]:
            aliases.setdefault(int(row[0]), []).append(row[3])
    more = {int(row[0]): row[1] for row in _rows(comments, 2)}
    entries: dict[int, dict[str, object]] = {}
    for row in _rows(sdn, 12):
        uid, name = int(row[0]), row[1]
        kind = row[2].lower()
        if not name or kind in SKIPPED_KINDS:
            continue
        entries[uid] = {
            "uid": uid,
            "kind": "individual" if kind == "individual" else "entity",
            "name": name[:400],
            "aliases": "\n".join(aliases.get(uid, [])),
            "programs": row[3][:255],
            "remarks": f"{row[11]}{more.get(uid, '')}",
        }
    return list(entries.values())


def current(db: Session) -> OfacList | None:
    """The copy we hold, or None before the first one is in."""
    row = db.get(OfacList, 1)
    return row if row is not None and row.digest else None


def is_stale(row: OfacList, now: datetime) -> bool:
    return row.checked_at is None or now - row.checked_at > STALE_AFTER


def store_list(db: Session, sdn: bytes, alt: bytes, comments: bytes) -> OfacList:
    """Put a downloaded list in place, whole or not at all. The same
    files again only move the date."""
    digest = hashlib.sha256(b"\0".join((sdn, alt, comments))).hexdigest()
    row = one_row(db, OfacList, {"id": 1})
    now = utc_now()
    if row.digest != digest:
        entries = parse(sdn, alt, comments)
        if len(entries) < max(MIN_ENTRIES, int(row.entry_count or 0) // 2):
            raise OfacListError(f"The list came with only {len(entries)} names.")
        if not any(e["aliases"] for e in entries):
            raise OfacListError("The list came without its other names.")
        db.execute(delete(OfacEntry))
        db.execute(insert(OfacEntry), entries)
        row.digest = digest
        row.entry_count = len(entries)
        row.loaded_at = now
    row.checked_at = now
    row.last_error = ""
    db.flush()
    return row


def download() -> tuple[bytes, bytes, bytes]:
    files: list[bytes] = []
    with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
        for name in FILES:
            resp = client.get(SOURCE + name)
            resp.raise_for_status()
            if len(resp.content) > MAX_BYTES:
                raise OfacListError(f"{name} is too big.")
            files.append(resp.content)
    return files[0], files[1], files[2]


def refresh() -> bool:
    """Download the list and put it in place (a job, its own session).
    Never raises: the copy we have stays, and the reason is kept."""
    db = SessionLocal()
    try:
        try:
            store_list(db, *download())
            db.commit()
            return True
        except Exception as exc:
            db.rollback()
            logger.exception("OFAC list refresh failed")
            db.execute(
                update(OfacList).where(OfacList.id == 1)
                .values(last_error=f"{type(exc).__name__}: {exc}"[:255]),
            )
            db.commit()
            return False
    finally:
        db.close()


def claim(db: Session) -> bool:
    """Whether the caller should refresh now: the list is due and
    nobody else started. Commits."""
    now = utc_now()
    row = one_row(db, OfacList, {"id": 1})
    if row.checked_at is not None and now - row.checked_at < CHECK_EVERY:
        db.commit()
        return False
    won = db.execute(
        update(OfacList).where(and_(
            OfacList.id == 1,
            or_(OfacList.started_at.is_(None),
                OfacList.started_at < now - RETRY_AFTER),
        )).values(started_at=now).execution_options(synchronize_session=False),
    ).rowcount == 1
    db.commit()
    return won


def refresh_if_due(db: Session, background: BackgroundTasks) -> None:
    """Call it early in a POST of a store that has the check on: the
    download runs after the answer has left."""
    if claim(db):
        background.add_task(enqueue, refresh)
