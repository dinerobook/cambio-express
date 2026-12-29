"""Developer — the store's import files, for a superadmin inside it.

Every file the register sent is already kept: ``PosJournalFile``
(``retail_pos_journal_file``) stages each upload with its gzipped
raw XML and, when it could not be read, the reason
(``parse_error``). This module reads those rows and books nothing.
The one write is ``delete_files``: a superadmin deletes the staged
files of a range of booked days (never a day not booked yet, never
the booked data).

"Not imported" means the readers could not read the file (it is
not well-formed XML, not a Passport document, or holds no event
they know), so nothing from it reached any tab. A combined file read
but for some of its events is "partly": what was read counts, and the
file is listed with the ones that need a look. A file that did
read is "imported"; whether its day is booked yet is not this list's
business (a day books itself once the register's day rolls). A PDF
(the day report Passport prints into the same folder) is neither: it
is kept, with nothing in it to read (owner, 2026-12-28).

"Same transaction, different content" (owner, 2026-12-16, P11): a
file that brought a transaction already staged from another file
(same register, transaction number and event start), with other
content. It never counted — the first copy is the one booked — and
each such file links to the first one (``PosJournalEvent.repeat_of``).
A repeat with the same content is shown too ("Sent before"), never as
a problem.
"""
from __future__ import annotations

import codecs
import gzip
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, load_only

from api.Core.Clock import iso_or_none
from api.Core.Pagination import PaginationParams, paginate
from api.Modules.PosImport.Models import PosJournalEvent, PosJournalFile
from api.Modules.PosImport.Services.agent import IS_PDF, PDF_SUFFIX
from api.Modules.PosImport.Services.movement import MOVEMENT_KIND
from api.Modules.PosImport.Services.naxml import file_of_source

KIND_JOURNAL = "journal"
KIND_MOVEMENT = "movement"
# A day report as a PDF: kept, never read, so neither imported nor
# failed.
KIND_PDF = "pdf"
KIND_UNKNOWN = "unknown"
KINDS = ("", KIND_JOURNAL, KIND_MOVEMENT, KIND_PDF, KIND_UNKNOWN)

STATUS_NOT_IMPORTED = "not_imported"
STATUS_IMPORTED = "imported"
# P11: a file that repeats a transaction staged first from another
# file, with other content.
STATUS_DIFFERENT = "different"
STATUSES = ("", STATUS_NOT_IMPORTED, STATUS_IMPORTED, STATUS_DIFFERENT)

# ``DevFileRow.repeat``: what a file is to a transaction staged first
# from another file.
REPEAT_NONE = ""
REPEAT_SAME = "same"
REPEAT_DIFFERENT = "different"

# ``PosJournalFile`` declares ``Column(...)`` attributes, which mypy
# types as ``Column[T]`` rather than ORM attributes (api/CLAUDE.md,
# mypy "Known traps"): these two tables are typed ``Any`` for that.
SORTS: dict[str, Any] = {
    "received": PosJournalFile.received_at,
    "business_date": PosJournalFile.business_date,
    "filename": PosJournalFile.filename,
}

# What a list row needs — never ``content_gz``, the file itself.
_LIST_COLUMNS: tuple[Any, ...] = (
    PosJournalFile.id, PosJournalFile.filename,
    PosJournalFile.business_date, PosJournalFile.event_kind,
    PosJournalFile.parse_error, PosJournalFile.received_at,
)

# The page shows a file up to this size; the raw route always sends
# all of it. Real Passport files are a few KB (the largest of
# 105,171 was 128 KB); an upload may be up to 4 MB.
SHOW_LIMIT_BYTES = 2 * 1024 * 1024

# XML without a declaration is UTF-8 by the XML spec. Passport
# declares ISO-8859-1.
_DEFAULT_ENCODING = "utf-8"
_DECLARED = re.compile(
    rb"""^\s*<\?xml[^>]*?encoding\s*=\s*["']([A-Za-z0-9._-]{1,40})["']""",
)


class DeveloperQueryError(ValueError):
    """A filter the list does not know (the message is user-safe)."""


def _impersonator(db: Session, claims: dict[str, Any]) -> Any:
    """The active login behind an impersonation token, or None."""
    by = claims.get("impersonated_by")
    if by is None:
        return None
    try:
        user_id = int(by)
    except (TypeError, ValueError):
        return None
    from api.Modules.Tenancy.Models import User
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    return user


def superadmin_developer(db: Session, claims: dict[str, Any]) -> Any:
    """The superadmin ``User`` behind an impersonation token, or None.
    Deleting files needs this: a staff login's Developer tab is read
    only (``sa_developer`` has View alone)."""
    user = _impersonator(db, claims)
    if user is None or str(user.role or "") != "superadmin":
        return None
    return user


def is_developer(db: Session, claims: dict[str, Any]) -> bool:
    """True only on an impersonation token whose impersonator is
    still an active superadmin, or an active staff login whose staff
    role has the Developer tab. The store's own people, owners and
    accountants are never developers, whatever they are granted."""
    user = _impersonator(db, claims)
    if user is None:
        return False
    if str(user.role or "") == "superadmin":
        return True
    from api.Modules.Staff.Services import staff_grants
    return ("sa_developer", "read") in staff_grants(db, user)


def store_name(db: Session, store_id: int) -> str:
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    return str(store.name or "") if store is not None else ""


# A file whose import failed, whole or in part.
_NOT_IMPORTED = and_(PosJournalFile.parse_error != "", ~IS_PDF)


def _kind_of(filename: str, event_kind: str) -> str:
    if event_kind == MOVEMENT_KIND:
        return KIND_MOVEMENT
    if event_kind:
        return KIND_JOURNAL
    # ``IS_PDF``, for one row.
    return KIND_PDF if filename.lower().endswith(PDF_SUFFIX) else KIND_UNKNOWN


def file_row(f: PosJournalFile) -> dict[str, Any]:
    event_kind = str(f.event_kind or "")
    kind = _kind_of(str(f.filename), event_kind)
    reason = str(f.parse_error or "") if kind != KIND_PDF else ""
    return {
        "id": int(f.id),
        "filename": str(f.filename),
        "kind": kind,
        "event_kind": event_kind,
        "business_date": (
            f.business_date.isoformat() if f.business_date else None
        ),
        "received_at": iso_or_none(f.received_at),
        "imported": not reason and kind != KIND_PDF,
        # Some of its events were read, and count.
        "partly": bool(reason) and kind == KIND_JOURNAL,
        "reason": reason,
        "repeat": REPEAT_NONE,
        "repeat_of_id": None,
        "repeat_of_file": "",
    }


def _differing_files() -> Any:
    """Ids of files holding a repeat with other content (P11)."""
    return (
        select(PosJournalEvent.file_id)
        .where(PosJournalEvent.repeat_differs.is_(True))
    )


def _file_ids_by_name(
    db: Session, store_id: int, names: set[str],
) -> dict[str, int]:
    if not names:
        return {}
    return {
        str(name): int(fid) for fid, name in (
            db.query(PosJournalFile.id, PosJournalFile.filename)
            .filter(
                PosJournalFile.store_id == store_id,
                PosJournalFile.filename.in_(sorted(names)),
            )
        )
    }


def mark_repeats(
    db: Session, store_id: int, rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Fill ``repeat`` / ``repeat_of_*`` on list rows (``file_row``)
    for the files that repeat a transaction staged first elsewhere —
    one query for the page."""
    ids = [int(r["id"]) for r in rows]
    if not ids:
        return rows
    found: dict[int, tuple[str, bool]] = {}
    for fid, first, differs in (
        db.query(
            PosJournalEvent.file_id, PosJournalEvent.repeat_of,
            PosJournalEvent.repeat_differs,
        )
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.file_id.in_(ids),
            PosJournalEvent.repeat_of != "",
        )
        .order_by(PosJournalEvent.seq)
    ):
        seen = found.get(int(fid))
        # A combined file with several repeats: "different" wins.
        if seen is None or (bool(differs) and not seen[1]):
            found[int(fid)] = (str(first), bool(differs))
    files = _file_ids_by_name(
        db, store_id, {file_of_source(first) for first, _ in found.values()},
    )
    for r in rows:
        hit = found.get(int(r["id"]))
        if hit is None:
            continue
        first, differs = hit
        r["repeat"] = REPEAT_DIFFERENT if differs else REPEAT_SAME
        r["repeat_of_file"] = file_of_source(first)
        r["repeat_of_id"] = files.get(file_of_source(first))
    return rows


def same_transaction_files(
    db: Session, store_id: int, f: PosJournalFile,
) -> list[dict[str, Any]]:
    """Every other file that holds a transaction of ``f`` (P11): the
    first copy when ``f`` repeats one, and every repeat of ``f``'s own
    transactions. Each with whether its content differs."""
    names = [
        str(n) for (n,) in db.query(PosJournalEvent.source_file).filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.file_id == f.id,
        )
    ] or [str(f.filename)]
    related: dict[str, dict[str, Any]] = {}
    for first, differs in (
        db.query(PosJournalEvent.repeat_of, PosJournalEvent.repeat_differs)
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.file_id == f.id,
            PosJournalEvent.repeat_of != "",
        )
    ):
        name = file_of_source(str(first))
        row = related.setdefault(name, {
            "filename": name, "role": "first", "differs": False,
        })
        row["differs"] = bool(row["differs"]) or bool(differs)
    for fid, differs in (
        db.query(PosJournalEvent.file_id, PosJournalEvent.repeat_differs)
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.repeat_of.in_(names),
            PosJournalEvent.file_id != f.id,
        )
    ):
        other = db.get(PosJournalFile, int(fid))
        if other is None:
            continue
        row = related.setdefault(str(other.filename), {
            "filename": str(other.filename), "role": "repeat",
            "differs": False,
        })
        row["differs"] = bool(row["differs"]) or bool(differs)
    ids = _file_ids_by_name(db, store_id, set(related))
    return [
        {**row, "id": ids.get(name)}
        for name, row in sorted(related.items())
    ]


def summary(db: Session, store_id: int) -> dict[str, Any]:
    """Every file the store has, whatever the list's filters."""
    total, not_imported, last = (
        db.query(
            func.count(PosJournalFile.id),
            func.sum(case((_NOT_IMPORTED, 1), else_=0)),
            func.max(PosJournalFile.received_at),
        )
        .filter(PosJournalFile.store_id == store_id)
        .one()
    )
    different = (
        db.query(func.count(func.distinct(PosJournalEvent.file_id)))
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.repeat_differs.is_(True),
        )
        .scalar()
    )
    return {
        "files": int(total or 0),
        "not_imported": int(not_imported or 0),
        "different_content": int(different or 0),
        "last_received_at": iso_or_none(last),
    }


def list_files(
    db: Session, store_id: int, pagination: PaginationParams, *,
    q: str = "", status: str = "", kind: str = "",
    start: date | None = None, end: date | None = None,
    sort: str = "received", direction: str = "desc",
) -> dict[str, Any]:
    """One page of the store's files, newest first by default, in
    the ``api.Core.Pagination`` envelope plus ``summary``."""
    if status not in STATUSES:
        raise DeveloperQueryError(f"Unknown status {status!r}.")
    if kind not in KINDS:
        raise DeveloperQueryError(f"Unknown kind {kind!r}.")
    if sort not in SORTS:
        raise DeveloperQueryError(f"Unknown sort {sort!r}.")
    if direction not in ("asc", "desc"):
        raise DeveloperQueryError(f"Unknown direction {direction!r}.")
    if start and end and start > end:
        raise DeveloperQueryError("The start date is after the end date.")

    query = (
        db.query(PosJournalFile)
        .options(load_only(*_LIST_COLUMNS))
        .filter(PosJournalFile.store_id == store_id)
    )
    needle = q.strip()
    if needle:
        like = f"%{needle}%"
        query = query.filter(or_(
            PosJournalFile.filename.ilike(like),
            and_(PosJournalFile.parse_error.ilike(like), ~IS_PDF),
        ))
    if status == STATUS_NOT_IMPORTED:
        query = query.filter(_NOT_IMPORTED)
    elif status == STATUS_IMPORTED:
        query = query.filter(PosJournalFile.parse_error == "", ~IS_PDF)
    elif status == STATUS_DIFFERENT:
        query = query.filter(PosJournalFile.id.in_(_differing_files()))
    if kind == KIND_MOVEMENT:
        query = query.filter(PosJournalFile.event_kind == MOVEMENT_KIND)
    elif kind == KIND_JOURNAL:
        query = query.filter(
            PosJournalFile.event_kind != "",
            PosJournalFile.event_kind != MOVEMENT_KIND,
        )
    elif kind == KIND_PDF:
        query = query.filter(IS_PDF)
    elif kind == KIND_UNKNOWN:
        query = query.filter(PosJournalFile.event_kind == "", ~IS_PDF)
    if start is not None:
        query = query.filter(PosJournalFile.business_date >= start)
    if end is not None:
        query = query.filter(PosJournalFile.business_date <= end)
    column = SORTS[sort]
    query = query.order_by(
        column.desc() if direction == "desc" else column.asc(),
        PosJournalFile.id.desc(),
    )
    page = paginate(
        query, pagination, adapter=file_row,
        extras={"summary": summary(db, store_id)},
    )
    page["rows"] = mark_repeats(db, store_id, page["rows"])
    return page


def _get(db: Session, store_id: int, file_id: int) -> PosJournalFile | None:
    return (
        db.query(PosJournalFile)
        .filter(
            PosJournalFile.id == file_id,
            PosJournalFile.store_id == store_id,
        )
        .first()
    )


def declared_encoding(raw: bytes) -> str:
    """The encoding the file's XML declaration names, when Python
    knows it; else UTF-8 (the XML default)."""
    match = _DECLARED.match(raw[:200])
    if match:
        name = match.group(1).decode("ascii", errors="ignore")
        try:
            return codecs.lookup(name).name
        except LookupError:
            pass
    return _DEFAULT_ENCODING


def raw_file(
    db: Session, store_id: int, file_id: int,
) -> tuple[str, bytes, str] | None:
    """(file name, the exact bytes Passport wrote, their encoding)
    for one of the store's files, or None."""
    f = _get(db, store_id, file_id)
    if f is None:
        return None
    raw = gzip.decompress(f.content_gz)
    return str(f.filename), raw, declared_encoding(raw)


def file_detail(
    db: Session, store_id: int, file_id: int,
) -> dict[str, Any] | None:
    f = _get(db, store_id, file_id)
    if f is None:
        return None
    row = mark_repeats(db, store_id, [file_row(f)])[0]
    raw = gzip.decompress(f.content_gz)
    return {
        "file": row,
        "same_transaction": same_transaction_files(db, store_id, f),
        # A PDF is no text: it is downloaded.
        **xml_text(raw if row["kind"] != KIND_PDF else b""),
        "size_bytes": len(raw),
    }


def xml_text(raw: bytes) -> dict[str, Any]:
    """A kept file as text for its page, cut at ``SHOW_LIMIT_BYTES``."""
    encoding = declared_encoding(raw)
    shown = raw[:SHOW_LIMIT_BYTES]
    return {
        "size_bytes": len(raw),
        "xml": shown.decode(encoding, errors="replace"),
        "encoding": encoding,
        "truncated": len(raw) > SHOW_LIMIT_BYTES,
        "line_count": raw.count(b"\n") + (0 if raw.endswith(b"\n") else 1),
    }


# ── Deleting files by date range ───────────────────────────
#
# Owner, 2026-12-16: a superadmin signed in as the store can delete
# the store's staged files over a range of days — every kind (journal,
# day reports, failed files), the ``PosJournalFile`` row and its XML.
# Booked data (transactions, closes, the Daily book, Fuel, item
# movement, the movement tables) is never touched. A day that is not
# booked yet can never be in the range: a business date with journal
# files but no stored transactions, and the store's open day (its
# newest business date) and every day after it.


class DeleteRangeError(ValueError):
    """The range cannot be deleted (the message is user-safe)."""


@dataclass
class DeleteLocks:
    """The days a delete range may not touch."""

    # The store's open day: its newest file's business date (the
    # store's own today when it has none). It and every later day
    # are refused.
    open_day: date
    # Business dates before the open day with journal files and no
    # stored transactions: not booked yet.
    unbooked: list[date]


@dataclass
class DeletePlan:
    start: date
    end: date
    journal: int = 0
    reports: int = 0
    failed: int = 0
    # Days of the range that are locked (``DeleteLocks``); the open
    # day stands for itself and every day after it.
    blocked: list[date] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.journal + self.reports + self.failed


def delete_locks(db: Session, store_id: int) -> DeleteLocks:
    from api.Core.Clock import store_local_today
    from api.Modules.PosImport.Services.agent import (
        booked_days, journal_dates,
    )

    newest = (
        db.query(func.max(PosJournalFile.business_date))
        .filter(
            PosJournalFile.store_id == store_id,
            PosJournalFile.business_date.isnot(None),
        )
        .scalar()
    )
    dates = journal_dates(store_id)
    journal_days = [d for (d,) in db.query(dates.c.business_date).distinct()]
    newest = max([d for d in (newest, *journal_days) if d], default=None)
    booked = booked_days(db, store_id, journal_days)
    open_day = newest or store_local_today(db, store_id)
    return DeleteLocks(
        open_day=open_day,
        unbooked=sorted(
            d for d in journal_days if d not in booked and d < open_day
        ),
    )


def _in_range(
    db: Session, store_id: int, start: date, end: date, locks: DeleteLocks,
) -> Any:
    """Files of ``[start, end]``: by business date, or — a file that
    has none — by the store-local day it was received. A combined file
    that also holds tickets of a day not booked yet is left out: it can
    go once that day is booked."""
    from datetime import timedelta

    from api.Core.Clock import local_day_start_utc
    from api.Modules.Tenancy.Models import Store

    store = db.get(Store, store_id)
    zone = str(store.timezone or "") if store is not None else None
    needed = db.query(PosJournalEvent.file_id).filter(
        PosJournalEvent.store_id == store_id,
        or_(
            PosJournalEvent.business_date >= locks.open_day,
            PosJournalEvent.business_date.in_(locks.unbooked),
        ),
    )
    return and_(
        PosJournalFile.store_id == store_id,
        PosJournalFile.id.notin_(needed),
        or_(
            and_(
                PosJournalFile.business_date.isnot(None),
                PosJournalFile.business_date >= start,
                PosJournalFile.business_date <= end,
            ),
            and_(
                PosJournalFile.business_date.is_(None),
                PosJournalFile.received_at >= local_day_start_utc(start, zone),
                PosJournalFile.received_at
                < local_day_start_utc(end + timedelta(days=1), zone),
            ),
        ),
    )


def delete_plan(
    db: Session, store_id: int, start: date, end: date,
) -> DeletePlan:
    """What deleting ``[start, end]`` would remove, by kind, and the
    locked days in it. Reads only."""
    if start > end:
        raise DeleteRangeError("The start date is after the end date.")
    locks = delete_locks(db, store_id)
    plan = DeletePlan(start=start, end=end)
    plan.blocked = [d for d in locks.unbooked if start <= d <= end]
    if end >= locks.open_day:
        plan.blocked.append(max(start, locks.open_day))
    # A file nothing could read (or that holds no event) is "failed",
    # whatever it was meant to be; one read in part is not. A PDF is a
    # day report too.
    report = or_(PosJournalFile.event_kind == MOVEMENT_KIND, IS_PDF)
    failed = and_(~IS_PDF, or_(
        PosJournalFile.event_kind == "",
        and_(
            PosJournalFile.parse_error != "",
            PosJournalFile.event_kind == MOVEMENT_KIND,
        ),
    ))
    journal, reports, broken = db.query(
        func.sum(case((and_(~failed, ~report), 1), else_=0)),
        func.sum(case((and_(~failed, report), 1), else_=0)),
        func.sum(case((failed, 1), else_=0)),
    ).filter(_in_range(db, store_id, start, end, locks)).one()
    plan.journal = int(journal or 0)
    plan.reports = int(reports or 0)
    plan.failed = int(broken or 0)
    return plan


def delete_files(
    db: Session, store_id: int, start: date, end: date,
) -> DeletePlan:
    """Delete every staged file of ``[start, end]`` (rows and XML).
    Refused (``DeleteRangeError``) when the range holds a day that is
    not booked yet or reaches the open day. Booked data is left as
    it is. Caller audits and commits."""
    plan = delete_plan(db, store_id, start, end)
    if plan.blocked:
        raise DeleteRangeError(
            "This range holds days that are not booked yet: "
            + ", ".join(d.isoformat() for d in plan.blocked)
            + ". Pick days before them.",
        )
    doomed = _in_range(
        db, store_id, start, end, delete_locks(db, store_id),
    )
    ids = [int(i) for (i,) in db.query(PosJournalFile.id).filter(doomed)]
    # Their indexed events first (the FK cascades on Postgres; SQLite
    # enforces none).
    for at in range(0, len(ids), 500):
        part = ids[at:at + 500]
        db.query(PosJournalEvent).filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.file_id.in_(part),
        ).delete(synchronize_session=False)
        db.query(PosJournalFile).filter(
            PosJournalFile.store_id == store_id,
            PosJournalFile.id.in_(part),
        ).delete(synchronize_session=False)
    db.flush()
    return plan


def safe_filename(name: str) -> str:
    """The file name for a Content-Disposition header: no quotes,
    slashes or line breaks reach the header."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", name).strip("._") or "file"
    return cleaned[:120]


__all__ = [
    "DeleteLocks", "DeletePlan", "DeleteRangeError", "DeveloperQueryError",
    "KINDS", "SHOW_LIMIT_BYTES", "STATUSES", "declared_encoding",
    "delete_files", "delete_locks", "delete_plan", "file_detail",
    "file_row", "is_developer", "list_files", "mark_repeats", "raw_file",
    "safe_filename", "same_transaction_files",
    "store_name", "summary", "superadmin_developer", "xml_text",
]
