"""PosImport — site-agent credentials + journal staging.

Phase B of the Gilbarco wedge: a thin watcher installed at the
store pushes each new journal file to the API the moment Passport
writes it. The agent is deliberately dumb (HANDOFF.md §2 — parse
stays server-side so fleet agents never need updates for parser
work): it authenticates with a per-store key, sends the raw file,
and the server does everything else.

* Keys: "pak_…" shown once, stored as sha256 (invariant #10
  contract). Revoke + re-issue; ``last_used_at`` doubles as the
  agent heartbeat.
* Staging: one ``PosJournalFile`` row per pushed file, unique on
  (store, filename) so agent retries are idempotent. Raw XML is
  kept gzipped so day commits re-parse originals and parser fixes
  can re-book history.
* Booking: a staged business day books itself once the register's
  day rolls (``auto_commit_rolled_days``) through
  ``commit_business_day`` — the mapping gate, a system audit row, an
  idempotent day replacement. There is no manual upload or "Book
  day" button (owner, 2026-12-16).
* Late files: a journal file for a day already booked (not the open
  day) marks that day for re-booking; ``redate_one_old_day`` books it
  again on a later upload, once no file of that day has arrived for
  ``LATE_FILE_QUIET`` — a burst of late files is one re-book.
* Movement reports (G-7): the same folder also holds Passport's
  period reports. They are staged here too (``IS_JOURNAL`` keeps
  every journal reader away from them) and stored by
  ``movement_ingest``.
"""
from __future__ import annotations

import gzip
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import date, timedelta

from typing import Any

from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session

from api.Core.Clock import utc_now

from api.Modules.DayClose.Models import RegisterClose
from api.Modules.PosImport.Models import (
    PosAgentCredential,
    PosJournalEvent,
    PosJournalFile,
)
from api.Modules.PosImport.Services.ingest import (
    IMPORT_SOURCE,
    CommitDayResult,
    PosImportError,
    UnmappedCodesError,
)
from api.Modules.PosImport.Services.movement import (
    MOVEMENT_KIND,
    MovementParseError,
    parse_movement_report,
)
from api.Modules.PosImport.Services.movement_ingest import (
    ingest_movement_report,
)
from api.Modules.PosImport.Services.naxml import (
    PjrEvent,
    PosJournalParseError,
    file_of_source,
    name_events,
    parse_pjr_events,
)
from api.Modules.PosImport.Services.reporting_date import (
    Period,
    load_periods,
)

KEY_PREFIX = "pak_"
MAX_AGENT_FILE_BYTES = 4 * 1024 * 1024

# A day marked for re-booking by a late file waits until none of its
# files arrived for this long, so a burst of late files (a store
# computer catching up) re-books the day once, on a later upload.
LATE_FILE_QUIET = timedelta(seconds=10)

# Staged files that are register events. Movement reports share the
# staging table (raw kept, idempotent per filename) but are never a
# journal: no day booking, error count or price-book harvest reads them.
IS_JOURNAL = PosJournalFile.event_kind != MOVEMENT_KIND

# The day report Passport also prints into the folder
# (StoreClose….pdf): kept like every file, but nothing in it to read,
# so it is no file that failed (owner, 2026-12-28). Told by its name,
# which also covers the ones taken before this rule; a file of that
# name that could be read is what was read.
PDF_SUFFIX = ".pdf"
IS_PDF = and_(
    PosJournalFile.event_kind == "",
    func.lower(PosJournalFile.filename).endswith(PDF_SUFFIX),
)


def _hash(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


# ── Credentials ────────────────────────────────────────────


def issue_agent_key(
    db: Session, store_id: int, *, label: str = "",
) -> tuple[PosAgentCredential, str]:
    """Mint a new agent key. The raw value is returned exactly
    once — only the hash is stored."""
    raw = KEY_PREFIX + secrets.token_urlsafe(32)
    cred = PosAgentCredential(
        store_id=store_id, key_hash=_hash(raw), label=label.strip(),
    )
    db.add(cred)
    db.flush()
    return cred, raw


def list_agent_keys(
    db: Session, store_id: int,
) -> list[PosAgentCredential]:
    return (
        db.query(PosAgentCredential)
        .filter_by(store_id=store_id)
        .order_by(PosAgentCredential.created_at.desc())
        .all()
    )


def revoke_agent_key(
    db: Session, store_id: int, key_id: int,
) -> PosAgentCredential:
    cred = db.get(PosAgentCredential, key_id)
    if cred is None or cred.store_id != store_id:
        raise PosImportError("Agent key not found")
    if cred.revoked_at is None:
        cred.revoked_at = utc_now()
        db.flush()
    return cred


def authenticate_agent(
    db: Session, raw_key: str,
) -> PosAgentCredential | None:
    """Resolve a presented key to its live credential, stamping the
    heartbeat. None for unknown/revoked (caller returns an opaque
    401 — no enumeration hints)."""
    if not raw_key or not raw_key.startswith(KEY_PREFIX):
        return None
    cred = (
        db.query(PosAgentCredential)
        .filter_by(key_hash=_hash(raw_key))
        .first()
    )
    if cred is None or cred.revoked_at is not None:
        return None
    cred.last_used_at = utc_now()
    db.flush()
    return cred


@dataclass(frozen=True)
class AgentStoreBlock:
    status_code: int
    detail: str
    reason: str


def agent_store_block(db: Session, store_id: int) -> AgentStoreBlock | None:
    """Why this store's agent may not upload, or None when it may.

    An agent key sends no JWT, so neither the subscription gate
    (``SubscriptionGateMiddleware`` finds the store through the
    token) nor the disabled-store check in ``get_principal`` ever
    sees an upload. Both rules are asked here instead, with the
    answers a signed-in write gets: 403 for a store the superadmin
    disabled (``store_access``), 402 with ``write_block_reason``'s
    reason for a frozen store or a lapsed trial / subscription. A
    store row that is gone counts as disabled (fail closed). The
    site agent keeps refused files and sends them once the store is
    open again."""
    from api.Core.Subscription import write_block_reason
    from api.Modules.Auth.Services.store_access import (
        STORE_DISABLED_MESSAGE,
        store_is_active,
    )
    from api.Modules.Tenancy.Models import Store

    store = db.get(Store, store_id)
    if store is None or not store_is_active(store):
        return AgentStoreBlock(403, STORE_DISABLED_MESSAGE, "store_disabled")
    blocked = write_block_reason(store)
    if blocked is not None:
        reason, message = blocked
        return AgentStoreBlock(402, message, reason)
    return None


# ── Staging ────────────────────────────────────────────────


@dataclass
class StageResult:
    file: PosJournalFile
    duplicate: bool
    # Fuel prepay completions for deposits on an EARLIER business day:
    # one that is booked still counts the deposit and needs re-booking
    # (``rebook_for_late_completion``). Whether it is booked is asked
    # once it is this upload's turn: another one may be booking it now.
    rebook_days: list[date] = field(default_factory=list)
    # The day of a business-day close report that changed the periods
    # stated for it: a booked day's transactions need re-dating
    # (``rebook_after_day_report``). Asked in turn too.
    redate_day: date | None = None
    # Business days of the file's events that are already booked and
    # are not the open (newest) day: each is marked for re-booking
    # (``mark_late_day``), done by ``redate_one_old_day``.
    late_days: list[date] = field(default_factory=list)
    # Events of the file that bring a transaction already staged from
    # another file (P11): never counted. ``differing`` of them carry
    # other content than the first copy.
    repeats: int = 0
    differing: int = 0
    # The business days of the file's counted events.
    days: list[date] = field(default_factory=list)


def is_booked(db: Session, store_id: int, day: date) -> bool:
    """True when Passport business day ``day`` has been booked from
    the journal: it has transactions that are not ``unbooked`` (those
    are only listed, ``arrivals.py``)."""
    from api.Modules.PosImport.Models import PosTransaction

    return db.query(PosTransaction.id).filter_by(
        store_id=store_id, business_date=day, unbooked=False,
    ).first() is not None


def journal_dates(store_id: int) -> Any:
    """The business dates of the store's staged register events, as a
    subquery of one ``business_date`` column: every journal file's own
    date, plus the dates of a combined file's later events (a combined
    file can run past a day close). Never NULL."""
    from sqlalchemy import select, union

    return union(
        select(PosJournalFile.business_date.label("business_date")).where(
            PosJournalFile.store_id == store_id,
            PosJournalFile.business_date.isnot(None),
            IS_JOURNAL,
        ),
        select(PosJournalEvent.business_date.label("business_date")).where(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.business_date.isnot(None),
        ),
    ).subquery()


def newest_business_date(db: Session, store_id: int) -> date | None:
    """The store's open register day: the newest business date of its
    staged journal events (None before any)."""
    dates = journal_dates(store_id)
    newest: date | None = db.query(func.max(dates.c.business_date)).scalar()
    return newest


def mark_late_day(db: Session, store_id: int, day: date) -> None:
    """Mark booked business day ``day`` for re-booking: a register file
    of it arrived after it was booked. ``redate_one_old_day`` picks it
    up (the same marker as a day booked before reporting dates)."""
    from api.Modules.PosImport.Models import PosTransaction

    db.query(PosTransaction).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.business_date == day,
        PosTransaction.unbooked.is_(False),
    ).update(
        {PosTransaction.dated_by_period: False},
        synchronize_session=False,
    )


def booked_days(db: Session, store_id: int, days: list[date]) -> set[date]:
    """The days of ``days`` booked from the journal (``is_booked``)."""
    from api.Modules.PosImport.Models import PosTransaction

    if not days:
        return set()
    return {
        d for (d,) in db.query(PosTransaction.business_date)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.business_date.in_(days),
            PosTransaction.unbooked.is_(False),
        )
        .distinct()
        .all()
    }


def unlist_transactions(db: Session, store_id: int, names: list[str]) -> None:
    """Take the ``unbooked`` rows of these events off the list; a booked
    day's rows stay as they were booked."""
    from api.Modules.PosImport.Models import (
        PosTransaction, PosTransactionLine, PosTransactionTender,
    )

    for start in range(0, len(names), _ID_CHUNK):
        ids = [int(i) for (i,) in db.query(PosTransaction.id).filter(
            PosTransaction.store_id == store_id,
            PosTransaction.unbooked.is_(True),
            PosTransaction.source_file.in_(names[start:start + _ID_CHUNK]),
        )]
        if not ids:
            continue
        for column in (
            PosTransactionLine.transaction_id,
            PosTransactionTender.transaction_id, PosTransaction.id,
        ):
            db.query(column.class_).filter(column.in_(ids)).delete(
                synchronize_session=False,
            )


def _stated_periods(db: Session, store_id: int, day: date) -> set[Period]:
    """The closed periods the store's day reports state for BusinessDate
    ``day``. A booked day's dates change only when these do: a new end
    is stated, or the last report with another end is replaced."""
    return {
        p for p in load_periods(db, store_id, day, day)
        if p.business_date == day
    }


def file_events(f: PosJournalFile) -> list[PjrEvent]:
    """Every event of a staged journal file, parsed from its kept XML
    and named (``naxml.name_events``). Raises ``PosJournalParseError``
    or ``OSError`` when it cannot be read."""
    return name_events(
        parse_pjr_events(gzip.decompress(f.content_gz)), str(f.filename),
    )


# SQLite caps bound parameters per statement; a day holds a few
# thousand files at most, so this only ever splits a huge backlog.
_ID_CHUNK = 500


def repeat_names(db: Session, store_id: int, file_ids: list[int]) -> set[str]:
    """The events of these files that repeat a transaction staged from
    another file first (P11): they never count."""
    names: set[str] = set()
    for start in range(0, len(file_ids), _ID_CHUNK):
        names.update(
            str(n) for (n,) in db.query(PosJournalEvent.source_file)
            .filter(
                PosJournalEvent.store_id == store_id,
                PosJournalEvent.file_id.in_(file_ids[start:start + _ID_CHUNK]),
                PosJournalEvent.repeat_of != "",
            )
        )
    return names


def staged_events_with_prepay_keys(
    db: Session, store_id: int, keys: list[str], *,
    skip_files: frozenset[str] = frozenset(),
) -> list[PjrEvent]:
    """Staged events whose ``prepay_key`` is one of ``keys`` (the
    halves of prepaid tickets), parsed and named, from any business
    day. Found by the files' own ``prepay_key`` (one-event files,
    also those staged before events were indexed) and the event index
    (every event of a combined file). Repeats of a transaction staged
    first elsewhere, unreadable files and files named in
    ``skip_files`` are left out."""
    wanted = {k for k in keys if k}
    if not wanted:
        return []
    ordered = sorted(wanted)
    file_ids: set[int] = set()
    for start in range(0, len(ordered), _ID_CHUNK):
        chunk = ordered[start:start + _ID_CHUNK]
        file_ids.update(
            int(i) for (i,) in db.query(PosJournalFile.id).filter(
                PosJournalFile.store_id == store_id,
                PosJournalFile.prepay_key.in_(chunk),
            )
        )
        file_ids.update(
            int(i) for (i,) in db.query(PosJournalEvent.file_id).filter(
                PosJournalEvent.store_id == store_id,
                PosJournalEvent.prepay_key.in_(chunk),
            )
        )
    ids = sorted(file_ids)
    repeats = repeat_names(db, store_id, ids)
    found: list[PjrEvent] = []
    for start in range(0, len(ids), _ID_CHUNK):
        for f in (
            db.query(PosJournalFile)
            .filter(PosJournalFile.id.in_(ids[start:start + _ID_CHUNK]))
            .order_by(PosJournalFile.id)
        ):
            if f.filename in skip_files:
                continue
            try:
                events = file_events(f)
            except (PosJournalParseError, OSError):
                continue
            found.extend(
                e for e in events
                if e.prepay_key in wanted and e.source_file not in repeats
            )
    return found


def _first_copy(
    db: Session, store_id: int, event: PjrEvent, file_id: int,
) -> tuple[str, str] | None:
    """(name, content hash) of the first staged copy of ``event``'s
    transaction in another file, or None when this is the first.

    The event index answers for files staged since it exists. An older
    file has no index row, so its booked transaction is looked up by
    its number and start on the same business day and its file re-read
    for the hash ("" when that file is gone)."""
    from api.Modules.PosImport.Models import PosTransaction

    key = event.identity_key
    if not key:
        return None
    row = (
        db.query(PosJournalEvent.source_file, PosJournalEvent.content_hash)
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.identity_key == key[:80],
            PosJournalEvent.repeat_of == "",
            PosJournalEvent.file_id != file_id,
        )
        .order_by(PosJournalEvent.id)
        .first()
    )
    if row is not None:
        return str(row[0]), str(row[1])
    if event.business_date is None:
        return None
    booked = (
        db.query(PosTransaction.source_file)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.business_date == event.business_date,
            PosTransaction.transaction_no == (event.transaction_id or "")[:30],
            PosTransaction.started_at == event.started_at,
            # Its own earlier booking (the file's copy was replaced).
            PosTransaction.source_file != event.source_file,
        )
        .order_by(PosTransaction.id)
        .first()
    )
    if booked is None:
        return None
    name = str(booked[0])
    staged = (
        db.query(PosJournalFile)
        .filter_by(store_id=store_id, filename=file_of_source(name))
        .first()
    )
    content = ""
    if staged is not None:
        try:
            content = next(
                (e.content_hash for e in file_events(staged)
                 if e.source_file == name),
                "",
            )
        except (PosJournalParseError, OSError):
            content = ""
    return name, content


def _bump_hourly(
    db: Session, store_id: int, event: PjrEvent, cents: int,
) -> None:
    """Add ``cents`` to the live hourly preview, on the date the books
    will show ``event`` on (``reporting_date.live_date``)."""
    from api.Modules.DayClose.Models import HourlySale
    from api.Modules.PosImport.Services.reporting_date import (
        hour_slot, live_date,
    )

    if event.business_date is None or event.event_hour is None:
        return
    day = live_date(db, store_id, event.business_date, event.event_time)
    hour = hour_slot(event, day)
    if hour is None:
        return
    bucket = (
        db.query(HourlySale)
        .filter_by(
            store_id=store_id, report_date=day, hour=hour,
            source=IMPORT_SOURCE,
        )
        .first()
    )
    if bucket is None:
        db.add(HourlySale(
            store_id=store_id, report_date=day, hour=hour,
            amount_cents=cents, source=IMPORT_SOURCE,
        ))
        # The next event of a combined file may land in this bucket.
        db.flush()
    else:
        bucket.amount_cents = int(bucket.amount_cents or 0) + cents


# A journal file holding more than one event (Passport's "Combine
# PJR" option): ``PosJournalFile.event_kind`` names no single event.
COMBINED_KIND = "combined"


def clean_upload_name(filename: str, content: bytes) -> str:
    """An upload's bare file name (no folder). Raises
    ``PosImportError`` when there is none or the file is too large."""
    filename = filename.strip().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if not filename:
        raise PosImportError("Filename is required.")
    if len(content) > MAX_AGENT_FILE_BYTES:
        raise PosImportError("File too large.")
    return filename


def wait_for_staging(db: Session, store_id: int) -> None:
    """One store's register files are staged one after another; call
    right before ``stage_journal_file``, held until the caller's commit.
    A ticket can come in two files at the same moment (its own, and the
    combined or Repoll copy): staged side by side neither sees the
    other, and both are counted. Not ``lock_store``: a file would wait
    for a whole booking. SQLite has one writer anyway."""
    if db.get_bind().dialect.name != "postgresql":
        return
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"pos-stage-{store_id}"},
    )


def stage_journal_file(
    db: Session, store_id: int, *, filename: str, content: bytes,
) -> StageResult:
    """Store one pushed file. Idempotent on (store, filename) — the
    agent can retry safely. Files that fail to parse are staged
    anyway with the error recorded (a future parser fix re-parses
    them at commit time).

    A journal file holds one register event, or many (Passport's
    "Combine PJR" option); every event is indexed on its own
    (``PosJournalEvent``) with its own business date and prepay key,
    and everything below runs per event.

    A prepaid fuel ticket arrives twice (deposit, then the
    completion that restates it — naxml module docstring). The live
    hourly preview counts it once whichever half lands first, and a
    completion whose deposit sits on an earlier day reports that day
    in ``rebook_days``.

    An event of a business day that is already booked and is not the
    store's newest (open) day is late: the day is marked for
    re-booking (``late_days``) and booked again on a later upload, so
    its closes and transactions take the event in. The day comes from
    the event's BusinessDate, never the JournalHeader. A re-sent file
    (same name) is a duplicate and changes nothing, unless the stored
    copy could not be read whole (cut off while Passport was writing
    it) and more of this one can: then it takes its place.

    A combined file with some unreadable events keeps the others, and
    ``parse_error`` says how many were left out. A PDF (``IS_PDF``) is
    only kept: no error, no day, no event.

    The same transaction in another file (same register, transaction
    number and event start — P11) is indexed as a repeat of the first
    copy and never counted: the first stays as booked, and a repeat
    whose content differs is shown on the Developer tab.

    A movement report (G-7) is staged the same way, marked
    ``event_kind="movement"``, and its rows replace that report's
    rows in the movement tables at once — a re-sent report under a
    new filename never doubles them, and an older copy that arrives
    after a newer one is only kept as a file (``sent_later``). It never
    feeds a day total."""
    filename = clean_upload_name(filename, content)

    existing = (
        db.query(PosJournalFile)
        .filter_by(store_id=store_id, filename=filename)
        .first()
    )
    if existing is not None and (
        not existing.parse_error
        or gzip.decompress(existing.content_gz) == content
    ):
        return StageResult(file=existing, duplicate=True)

    business_date: date | None = None
    event_kind = ""
    parse_error = ""
    events: list[PjrEvent] = []
    redate_day: date | None = None
    # G-7: route by document. A movement report (FGM / ISM / MCM /
    # MSM / TLM / TPM) is written to its own tables right away;
    # anything else is a journal file.
    try:
        report = parse_movement_report(content)
    except MovementParseError as exc:
        # Unreadable movement report: staged with the error, under
        # its day when the header could be read.
        event_kind = MOVEMENT_KIND
        business_date = exc.business_date
        parse_error = str(exc)[:255]
    else:
        if report is not None:
            event_kind = MOVEMENT_KIND
            business_date = report.header.business_date
            before = _stated_periods(db, store_id, business_date)
            ingest_movement_report(db, store_id, report, source_file=filename)
            stated = _stated_periods(db, store_id, business_date)
            # None left (an empty copy took the only one): nothing
            # better is known, the day keeps its dates.
            if stated and stated != before:
                redate_day = business_date
        else:
            try:
                unread: list[str] = []
                events = name_events(
                    parse_pjr_events(content, unread), filename,
                )
                if unread:
                    total = len(events) + len(unread)
                    parse_error = (
                        f"{len(unread)} of {total} events not read: "
                        f"{unread[0]}"
                    )[:255]
            except PosJournalParseError as exc:
                parse_error = str(exc)[:255]
            if events:
                dated = [e.business_date for e in events if e.business_date]
                # The file's own day: its earliest event's.
                business_date = min(dated) if dated else None
                event_kind = (
                    events[0].kind if len(events) == 1 else COMBINED_KIND
                )

    if existing is not None and parse_error and len(events) <= db.query(
        PosJournalEvent.id,
    ).filter(PosJournalEvent.file_id == existing.id).count():
        # No better than the copy we have.
        return StageResult(file=existing, duplicate=True)
    if event_kind == "" and filename.lower().endswith(PDF_SUFFIX):
        # Nothing was expected of it (``IS_PDF``).
        parse_error = ""
    row = existing if existing is not None else PosJournalFile(
        store_id=store_id, filename=filename,
    )
    row.business_date = business_date
    row.event_kind = event_kind
    row.parse_error = parse_error
    row.content_gz = gzip.compress(content)
    row.received_at = utc_now()
    row.prepay_key = next(
        (e.prepay_key for e in events if e.prepay_key), "",
    )[:80]
    db.add(row)
    db.flush()
    # What the unreadable copy had brought is already in the preview.
    had = {
        str(name) for (name,) in db.query(PosJournalEvent.source_file)
        .filter(PosJournalEvent.file_id == row.id)
    } if existing is not None else set()
    if had:
        db.query(PosJournalEvent).filter(
            PosJournalEvent.file_id == row.id,
        ).delete(synchronize_session=False)
        # Off the list too: this copy lists its own, which may go by
        # other names (an event more was read before them).
        unlist_transactions(db, store_id, sorted(had))

    from api.Modules.Catalog.Services.register_prices import take_register_prices

    result = StageResult(file=row, duplicate=False, redate_day=redate_day)
    newest = newest_business_date(db, store_id) if events else None
    firsts: dict[str, PjrEvent] = {}
    counted: list[PjrEvent] = []
    for e in events:
        first: tuple[str, str] | None = None
        if e.identity_key in firsts:
            same = firsts[e.identity_key]
            first = (same.source_file, same.content_hash)
        elif e.identity_key:
            first = _first_copy(db, store_id, e, int(row.id))
        db.add(PosJournalEvent(
            store_id=store_id,
            file_id=row.id,
            seq=e.file_seq,
            source_file=e.source_file[:120],
            business_date=e.business_date,
            event_kind=e.kind[:16],
            identity_key=e.identity_key[:80],
            prepay_key=e.prepay_key[:80],
            content_hash=e.content_hash,
            repeat_of=first[0][:120] if first is not None else "",
            repeat_differs=(
                first is not None and first[1] != e.content_hash
            ),
        ))
        if first is not None:
            # Never counted: not in the preview, no day re-booked.
            result.repeats += 1
            if first[1] != e.content_hash:
                result.differing += 1
            continue
        if e.identity_key:
            firsts[e.identity_key] = e
        if e.source_file not in had:
            _stage_event(db, store_id, e, counted, filename, newest, result)
        counted.append(e)
    db.flush()
    # The price book follows the register's shelf prices at once.
    take_register_prices(db, store_id, counted)
    result.days = sorted({e.business_date for e in counted if e.business_date})
    # Marked before the upload is stored: a booking that fails after it
    # is taken up again by a later upload.
    for day in {
        *result.late_days, *result.rebook_days,
        *([redate_day] if redate_day is not None else []),
    }:
        mark_late_day(db, store_id, day)
    return result


def book_after_upload(
    db: Session, store_id: int, result: StageResult,
) -> None:
    """Everything a stored upload makes due. The staging is committed
    first, then one upload at a time per store books (``lock_store``),
    so a ticket that arrives while its day is being booked is always
    seen: by that booking, or by its own upload, which waits here and
    then finds the day booked without it. Caller commits."""
    from api.Core.Database import lock_store

    if result.duplicate:
        return
    lock_store(db, store_id)
    newest = newest_business_date(db, store_id) if result.days else None
    for day in result.days:
        if (
            newest is not None and day < newest
            and is_booked(db, store_id, day)
            and _has_late_files(db, store_id, day)
        ):
            mark_late_day(db, store_id, day)
    # Marked again: a booking that ran since the staging wrote the
    # day's rows anew (a day not booked has none to mark).
    for day in {
        *result.rebook_days,
        *([result.redate_day] if result.redate_day is not None else []),
    }:
        mark_late_day(db, store_id, day)
    # A fresh register file may mean the business day just rolled:
    # book any completed, fully mapped earlier day (G-1). A movement
    # report is never that signal.
    if result.days:
        # A prepay completed (or voided) after its deposit's day was
        # booked: that day still counts the deposit, so book it again.
        for day in result.rebook_days:
            rebook_for_late_completion(db, store_id, day)
        auto_commit_rolled_days(db, store_id)
    if result.redate_day is not None:
        # A booked day's close report: its transactions take their
        # period's date now (one date for a register day).
        rebook_after_day_report(db, store_id, result.redate_day)
    redate_one_old_day(db, store_id)


def fill_daily_book(
    db: Session, store_id: int, result: StageResult,
) -> None:
    """A day close report arrived: the Daily book's empty boxes of its
    day take the register's figures, whether or not anybody opens the
    page (owner, 2026-12-24). The last of the day's reports makes it
    ready. Caller commits."""
    from api.Core.Database import lock_store
    from api.Modules.Audit.Services import record_operator_action
    from api.Modules.StoreBook.Services.register_day import (
        filled_words, register_report_days, take_register_days,
    )

    if result.duplicate or result.file.event_kind != MOVEMENT_KIND:
        return
    lock_store(db, store_id)
    for day in take_register_days(db, store_id, register_report_days(
        db, store_id, filename=str(result.file.filename),
    )):
        record_operator_action(
            db, store_id=store_id, user_id=None, user_name="Register",
            user_role="system", target_type="store_daily_entry",
            target_id=day.isoformat(), action="update",
            summary=filled_words(day),
        )


def book_late_after_mapping(db: Session, store_id: int) -> None:
    """A register number was put on a department: a booked day with
    files left out because the number was unknown is due again."""
    from sqlalchemy import exists

    from api.Modules.PosImport.Models import PosTransaction

    db.flush()
    left_out = [
        d for (d,) in db.query(PosJournalEvent.business_date)
        .filter(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.business_date.isnot(None),
            PosJournalEvent.repeat_of == "",
            ~exists().where(
                PosTransaction.store_id == PosJournalEvent.store_id,
                PosTransaction.source_file == PosJournalEvent.source_file,
                PosTransaction.unbooked.is_(False),
            ),
        )
        .distinct()
    ]
    for day in booked_days(db, store_id, left_out):
        mark_late_day(db, store_id, day)


def _stage_event(
    db: Session, store_id: int, event: PjrEvent, earlier: list[PjrEvent],
    filename: str, newest: date | None, result: StageResult,
) -> None:
    """The live hourly preview, late day and prepay re-booking for one
    newly staged event. ``earlier`` holds the events of the same file
    staged before it (a combined file can hold both halves of a
    prepaid ticket)."""
    business_date = event.business_date
    key = event.prepay_key
    partners: list[PjrEvent] = []
    if event.is_prepay_deposit or event.ends_prepay:
        partners = [
            *staged_events_with_prepay_keys(
                db, store_id, [key], skip_files=frozenset({filename}),
            ),
            *(p for p in earlier if p.prepay_key == key),
        ]
    deposit = next(
        (p for p in partners if p.is_prepay_deposit), None,
    ) if event.ends_prepay else None

    # G-3 live hourly preview: increment the hour bucket as each
    # sale/refund arrives so the dashboard's hourly chart tracks
    # the CURRENT business day in near-real-time, on the same
    # pre-tax basis as the booked gross_sales. Commit rebuilds
    # the day from the staged originals, self-healing any drift
    # (e.g. an upload that raced or a later parser fix). Runs
    # only for brand-new files — the duplicate short-circuit
    # already returned, so retries never double-count.
    if (
        event.counts_toward_sales
        and business_date is not None
        and event.event_hour is not None
        # A deposit whose completion (or void) already arrived (out of
        # order) is superseded — the completion is in the preview.
        and not (
            event.is_prepay_deposit
            and any(p.ends_prepay for p in partners)
        )
    ):
        _bump_hourly(db, store_id, event, event.sales_cents)
    # A completion restates its deposit, and a void one hands all the
    # money back: take the deposit back out of the preview, so the
    # ticket counts once, from here (or not at all).
    if (
        deposit is not None
        and deposit.business_date is not None
        and deposit.event_hour is not None
    ):
        _bump_hourly(db, store_id, deposit, -deposit.sales_cents)

    if (
        business_date is not None
        and newest is not None
        and business_date < newest
        and business_date not in result.late_days
        and is_booked(db, store_id, business_date)
    ):
        result.late_days.append(business_date)

    if (
        deposit is not None
        and deposit.business_date is not None
        and business_date is not None
        and deposit.business_date < business_date
        and deposit.business_date not in result.rebook_days
    ):
        result.rebook_days.append(deposit.business_date)


AUTO_COMMIT_LOOKBACK_DAYS = 3


# (store, day) → the register numbers that day could not be booked for.
# Only a note of this process, so an upload does not read a whole day's
# files again to be refused for the same number: a day not in here is
# simply tried.
_REFUSED: dict[tuple[int, date], frozenset[str]] = {}


def _refused_days(db: Session, store_id: int) -> set[date]:
    """The days still held back by a number nobody has mapped."""
    from api.Modules.PosImport.Models import PosMerchandiseMap
    mine = {day: codes for (sid, day), codes in _REFUSED.items() if sid == store_id}
    if not mine:
        return set()
    mapped = {
        str(code) for (code,) in db.query(PosMerchandiseMap.merchandise_code)
        .filter(PosMerchandiseMap.store_id == store_id)
    }
    return {day for day, codes in mine.items() if codes - mapped}


def _book_staged_day(
    db: Session, store_id: int, day: date,
) -> CommitDayResult | None:
    """Book a day from its staged files; None when it cannot be yet."""
    from api.Modules.PosImport.Services.ingest import commit_business_day
    try:
        result = commit_business_day(
            db, store_id, day,
            events=staged_events_for_day(db, store_id, day), created_by=None,
        )
    except UnmappedCodesError as exc:
        _REFUSED[store_id, day] = frozenset(exc.codes)
        return None
    except PosImportError:
        return None
    _REFUSED.pop((store_id, day), None)
    return result


def auto_commit_rolled_days(db: Session, store_id: int) -> list:
    """Auto-book recently ROLLED business days (G-1 — the
    hands-off ingestion loop). Called after each agent upload; a
    day D is booked only when every gate passes:

      * a staged file with a NEWER business date exists — the
        site's day has rolled (Passport's BusinessDate advances at
        the site day close, so this is the authoritative "day D is
        complete" signal),
      * D is not booked yet: no booked transactions (its closes may
        sit on the next date, its majority date) and no close typed
        by hand on D — manual entries are never doubled up (late
        files for an already-booked day re-book it through
        ``redate_one_old_day``),
      * D is inside a short lookback window — the backlog from a
        fresh agent install is not booked in one go,
      * every merchandise code is mapped (commit_business_day's
        gate) — an unmapped day is skipped silently and retried once
        its numbers are mapped (``_REFUSED``), so mapping completion
        is all an operator needs to do.

    Each booked day writes a system operator-audit row. Caller
    commits. Returns the CommitDayResult list (empty = nothing was
    ready)."""

    from api.Modules.Audit.Services import record_operator_action

    latest = newest_business_date(db, store_id)
    if latest is None:
        return []
    window_start = latest - timedelta(days=AUTO_COMMIT_LOOKBACK_DAYS)
    dates = journal_dates(store_id)
    candidates = [
        d for (d,) in db.query(dates.c.business_date)
        .filter(
            dates.c.business_date < latest,
            dates.c.business_date >= window_start,
        )
        .all()
    ]
    if not candidates:
        return []
    # Booked from the journal (``booked_days`` — its closes may sit on
    # the next date, its majority date), or a close
    # typed by hand on that date, which is never doubled up.
    booked_dates = booked_days(db, store_id, candidates) | {
        d for (d,) in db.query(RegisterClose.report_date)
        .filter(
            RegisterClose.store_id == store_id,
            RegisterClose.report_date.in_(candidates),
            RegisterClose.source != IMPORT_SOURCE,
        )
        .distinct()
        .all()
    }
    results = []
    for day in sorted(
        set(candidates) - booked_dates - _refused_days(db, store_id),
    ):
        result = _book_staged_day(db, store_id, day)
        if result is None:
            # Unmapped codes (or an empty day): it stays staged.
            continue
        record_operator_action(
            db,
            store_id=store_id,
            user_id=None,
            user_name="Gilbarco site agent",
            user_role="system",
            target_type="register_close",
            target_id=day.isoformat(),
            action="commit_pos_import_auto",
            summary=(
                f"auto-booked rolled day {day.isoformat()}: "
                f"{result.closes_written} register close(s)"
            ),
        )
        results.append(result)
    return results


def rebook_for_late_completion(
    db: Session, store_id: int, day: date,
) -> CommitDayResult | None:
    """Re-book ``day`` after a fuel prepay taken on it was completed
    on a LATER business day that arrived once ``day`` was booked.

    Auto-commit books a day as soon as the next day's first file
    lands, and a prepay rung just before the site's day close is
    completed after it — so the booked day still counts a deposit
    the completion now restates. Re-committing from the staged files
    lets ``commit_business_day`` find the completion and drop the
    deposit, keeping the drawer count and any typed note, as every
    re-commit does.

    Refused (None) when the day is not booked from the journal, or
    when its stored transactions hold a file that is not staged:
    such a day was booked from an old manual upload (or its files
    were deleted on the Developer tab), and re-booking it from staged
    files alone would drop those tickets. Caller commits."""
    if not is_booked(db, store_id, day):
        return None
    return _rebook_from_staged(
        db, store_id, day,
        why="a fuel prepay taken that day was completed on a later "
        "business day",
    )


def _rebook_from_staged(
    db: Session, store_id: int, day: date, *, why: str,
) -> CommitDayResult | None:
    """Re-book a booked business day from its staged files, with a
    system audit row. None (nothing changed) when the day holds
    transactions whose files are not staged (an old manual upload, or
    files deleted on the Developer tab) — re-booking from staged files
    alone would drop them — or cannot be booked now."""
    from api.Modules.Audit.Services import record_operator_action
    from api.Modules.PosImport.Models import PosTransaction
    from api.Modules.PosImport.Services.ingest import commit_business_day

    from sqlalchemy import select, union

    # Every name the day's staged events go by: a one-event file's own
    # name, and each indexed event's (a combined file's ``#n``).
    staged_names = union(
        select(PosJournalFile.filename).where(
            PosJournalFile.store_id == store_id,
            PosJournalFile.business_date == day,
        ),
        select(PosJournalEvent.source_file).where(
            PosJournalEvent.store_id == store_id,
            PosJournalEvent.business_date == day,
        ),
    )
    if db.query(PosTransaction.id).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.business_date == day,
        PosTransaction.source_file.notin_(staged_names),
    ).first() is not None:
        return None
    try:
        result = commit_business_day(
            db, store_id, day,
            events=staged_events_for_day(db, store_id, day),
            created_by=None,
        )
    except PosImportError:
        return None
    record_operator_action(
        db,
        store_id=store_id,
        user_id=None,
        user_name="Gilbarco site agent",
        user_role="system",
        target_type="register_close",
        target_id=day.isoformat(),
        action="commit_pos_import_auto",
        summary=f"re-booked {day.isoformat()}: {why}",
    )
    return result


def rebook_after_day_report(
    db: Session, store_id: int, day: date,
) -> CommitDayResult | None:
    """A booked day's close report arrived: book it again so every
    transaction takes its period's date (one date for a register
    day). Caller commits."""
    if not is_booked(db, store_id, day):
        return None
    return _rebook_from_staged(
        db, store_id, day,
        why="its day close report arrived, dating its transactions",
    )


def redate_one_old_day(db: Session, store_id: int) -> date | None:
    """Re-book the newest business day marked for it — booked before
    reporting dates existed, or sent a late register file since it was
    booked (``mark_late_day``) — one day per call, run after each
    agent upload. A day one of whose files arrived less than
    ``LATE_FILE_QUIET`` ago waits for a later upload, so a burst of
    late files is one re-book. A day that cannot be re-booked keeps
    its dates and is marked done. Under a per-store lock on Postgres,
    so parallel uploads never re-book one day twice at once. Caller
    commits. Returns the day handled."""
    from api.Modules.PosImport.Models import PosTransaction

    if db.get_bind().dialect.name == "postgresql":
        got = db.execute(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
            {"key": f"pos-redate-{store_id}"},
        ).scalar()
        if not got:
            return None
    # Days a file arrived for just now; never NULL (NOT IN with a
    # NULL matches nothing).
    arriving = (
        db.query(PosJournalFile.business_date)
        .filter(
            PosJournalFile.store_id == store_id,
            PosJournalFile.business_date.isnot(None),
            PosJournalFile.received_at > utc_now() - LATE_FILE_QUIET,
        )
    )
    day = (
        db.query(PosTransaction.business_date)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.unbooked.is_(False),
            PosTransaction.dated_by_period.is_(False),
            PosTransaction.business_date.notin_(arriving),
        )
        .order_by(PosTransaction.business_date.desc())
        .limit(1)
        .scalar()
    )
    if day is None:
        return _book_one_backlog_day(db, store_id, arriving)
    result = _rebook_from_staged(
        db, store_id, day,
        why=(
            LATE_FILES_WHY if _has_late_files(db, store_id, day)
            else "old day moved to its register day's date"
        ),
    )
    if result is None:
        db.query(PosTransaction).filter(
            PosTransaction.store_id == store_id,
            PosTransaction.business_date == day,
            PosTransaction.unbooked.is_(False),
        ).update(
            {PosTransaction.dated_by_period: True},
            synchronize_session=False,
        )
    return day


LATE_FILES_WHY = "late register files arrived"


def _book_one_backlog_day(
    db: Session, store_id: int, arriving: Any,
) -> date | None:
    """Book the newest rolled business day that was never booked and is
    older than auto-commit's look-back window — a fresh computer's
    backlog, or days an outage kept back — one per upload, so nothing
    the register sent is left unbooked now that the import page and
    its "Book day" button are gone (owner, 2026-12-16). Same gates as
    auto-commit: a newer business day exists, no close typed by hand on
    it; a day with an unmapped department number is skipped and tried
    again after mapping."""
    from datetime import timedelta

    from api.Modules.Audit.Services import record_operator_action
    from api.Modules.PosImport.Models import PosTransaction

    latest = newest_business_date(db, store_id)
    if latest is None:
        return None
    window_start = latest - timedelta(days=AUTO_COMMIT_LOOKBACK_DAYS)
    booked = db.query(PosTransaction.business_date).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.unbooked.is_(False),
    )
    typed = db.query(RegisterClose.report_date).filter(
        RegisterClose.store_id == store_id,
        RegisterClose.source != IMPORT_SOURCE,
    )
    dates = journal_dates(store_id)
    refused = _refused_days(db, store_id)
    candidates = [
        d for (d,) in db.query(dates.c.business_date)
        .filter(
            dates.c.business_date < window_start,
            dates.c.business_date.notin_(booked),
            dates.c.business_date.notin_(typed),
            dates.c.business_date.notin_(arriving),
        )
        .order_by(dates.c.business_date.desc())
        .all()
        if d not in refused
    ]
    # The newest, and when that one cannot be booked yet (a department
    # number not mapped — the bell says so) one of the others, another
    # one at each upload: a stuck day never holds back the rest, and no
    # upload re-reads more than two days.
    if len(candidates) > 2:
        turn = db.query(func.max(PosJournalFile.id)).scalar() or 0
        candidates[1:] = [candidates[1 + turn % (len(candidates) - 1)]]
    for day in candidates:
        result = _book_staged_day(db, store_id, day)
        if result is None:
            continue
        record_operator_action(
            db,
            store_id=store_id,
            user_id=None,
            user_name="Gilbarco site agent",
            user_role="system",
            target_type="register_close",
            target_id=day.isoformat(),
            action="commit_pos_import_auto",
            summary=(
                f"booked older day {day.isoformat()}: "
                f"{result.closes_written} register close(s)"
            ),
        )
        return day
    return None


def _has_late_files(db: Session, store_id: int, day: date) -> bool:
    """True when ``day`` has a staged register event that none of its
    booked transactions came from: it arrived after the day was
    booked. A file from before the event index is asked by its name."""
    from api.Modules.PosImport.Models import PosTransaction

    booked_files = db.query(PosTransaction.source_file).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.business_date == day,
        PosTransaction.unbooked.is_(False),
    )
    # A repeat of a transaction staged first (P11) is never booked.
    repeated = db.query(PosJournalEvent.file_id).filter(
        PosJournalEvent.store_id == store_id,
        PosJournalEvent.business_date == day,
        PosJournalEvent.repeat_of != "",
    )
    if db.query(PosJournalEvent.id).filter(
        PosJournalEvent.store_id == store_id,
        PosJournalEvent.business_date == day,
        PosJournalEvent.repeat_of == "",
        PosJournalEvent.source_file.notin_(booked_files),
    ).first() is not None:
        return True
    return db.query(PosJournalFile.id).filter(
        PosJournalFile.store_id == store_id,
        PosJournalFile.business_date == day,
        PosJournalFile.parse_error == "",
        IS_JOURNAL,
        PosJournalFile.filename.notin_(booked_files),
        PosJournalFile.id.notin_(repeated),
    ).first() is not None


def staged_events_for_day(
    db: Session, store_id: int, day: date,
) -> list[PjrEvent]:
    """Re-parse the staged originals for one business day: every event
    of BusinessDate ``day``, from one-event files and combined ones
    alike (a combined file's events can sit on two days), each named
    after its file (``naxml.name_events``) so the persisted
    transaction (G-5) keys on it and stays idempotent across
    re-commits. Files whose stored parse_error persists are skipped
    (they were never counted toward the day either), and so is an
    event that repeats a transaction staged first from another file
    (P11): the first copy is the one that counts."""
    on_day = db.query(PosJournalEvent.file_id).filter(
        PosJournalEvent.store_id == store_id,
        PosJournalEvent.business_date == day,
    )
    files = (
        db.query(PosJournalFile)
        .filter(
            PosJournalFile.store_id == store_id,
            or_(
                PosJournalFile.business_date == day,
                PosJournalFile.id.in_(on_day),
            ),
            IS_JOURNAL,
        )
        .order_by(PosJournalFile.id)
        .all()
    )
    repeats = repeat_names(db, store_id, [int(f.id) for f in files])
    events: list[PjrEvent] = []
    for f in files:
        try:
            parsed = file_events(f)
        except (PosJournalParseError, OSError):
            continue
        events.extend(
            e for e in parsed
            if e.business_date == day and e.source_file not in repeats
        )
    return events


__all__ = [
    "IS_JOURNAL", "IS_PDF", "KEY_PREFIX", "LATE_FILE_QUIET", "LATE_FILES_WHY",
    "MAX_AGENT_FILE_BYTES", "PDF_SUFFIX", "AgentStoreBlock",
    "StageResult", "agent_store_block",
    "authenticate_agent", "issue_agent_key", "list_agent_keys",
    "booked_days", "is_booked", "mark_late_day", "newest_business_date",
    "fill_daily_book", "rebook_after_day_report", "rebook_for_late_completion",
    "redate_one_old_day", "revoke_agent_key", "COMBINED_KIND",
    "file_events", "journal_dates", "repeat_names",
    "stage_journal_file", "staged_events_for_day",
    "staged_events_with_prepay_keys", "unlist_transactions",
    "wait_for_staging",
]
