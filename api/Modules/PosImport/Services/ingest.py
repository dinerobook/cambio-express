"""PosImport — ingest: payload loading, preview, commit.

The upload contract mirrors ReportImport's Intermex flow: the
client sends raw bytes (one PJR XML, or a ZIP of many) base64'd
in a JSON body; preview parses in memory and returns the day
aggregates + mapping status; commit RE-PARSES server-side (the
client never sends money numbers) and books ONE business day into
the DayClose module via ``upsert_register_close`` with
``source="gilbarco"``.

Commit is a hard gate on the merchandise-code mapping: any code
present in the day's data that has no ``PosMerchandiseMap`` row
blocks the commit with the offending codes listed — the operator
maps codes to their own Department catalog first (HANDOFF.md §2
product principle: the site's numeric codes MEAN whatever the
operator says they mean).

Re-importing the same day replaces the previously imported
closes (the DayClose upsert key), so re-running after a fix is
safe and idempotent.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy.orm import Session

from api.Modules.DayClose.Models import Department, RegisterClose
from api.Modules.DayClose.Services import upsert_register_close
from api.Modules.PosImport.Models import PosMerchandiseMap
from api.Modules.PosImport.Services.naxml import (
    OUTSIDE_REGISTER_KEY,
    OUTSIDE_REGISTER_LABEL,
    PjrEvent,
    PosJournalParseError,
    RegisterDayAggregate,
    aggregate_events,
    parse_pjr,
    supersede_prepaid_deposits,
)

# Decoded-payload ceiling. A full month of journals from a busy
# site is ~135MB raw; a single day is a few MB. Zips compress
# ~10x. Anything past this is almost certainly a mistake.
MAX_PAYLOAD_BYTES = 256 * 1024 * 1024
MAX_ZIP_MEMBERS = 40_000

IMPORT_SOURCE = "gilbarco"


class PosImportError(Exception):
    """User-safe ingest failure (bad payload, unmapped codes…)."""


@dataclass
class LoadedPayload:
    events: list[PjrEvent] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)  # "name: why"
    file_count: int = 0
    # sha256 of every parsed file's bytes — lets a commit recognise a
    # staged copy of a file the upload carries under another name.
    content_hashes: set[str] = field(default_factory=set)


def load_pjr_payload(data: bytes) -> LoadedPayload:
    """Decode an upload — a single PJR XML document or a ZIP of
    them — into parsed events. Individual bad files are reported,
    not fatal; a payload with zero parseable events is. Every event
    carries a ``source_file`` (the persisted transaction's
    idempotence key — without one ``rebuild_transactions`` skips it)."""
    if len(data) > MAX_PAYLOAD_BYTES:
        raise PosImportError("Upload too large.")
    loaded = LoadedPayload()
    if data[:2] == b"PK":
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise PosImportError("Corrupt ZIP archive.")
        names = [
            n for n in archive.namelist()
            if n.lower().endswith(".xml") and not n.endswith("/")
        ]
        if len(names) > MAX_ZIP_MEMBERS:
            raise PosImportError("ZIP contains too many files.")
        for name in names:
            loaded.file_count += 1
            # The member's basename — the same name the site agent
            # stages the file under (``stage_journal_file``), so a
            # manual upload and the agent agree on which file is
            # which (``with_staged_events``).
            base = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
            try:
                with archive.open(name) as f:
                    raw = f.read(4 * 1024 * 1024)
                event = parse_pjr(raw)
            except PosJournalParseError as exc:
                loaded.parse_errors.append(f"{base}: {exc}")
                continue
            event.source_file = base
            loaded.events.append(event)
            loaded.content_hashes.add(hashlib.sha256(raw).hexdigest())
    else:
        loaded.file_count = 1
        try:
            event = parse_pjr(data)
        except PosJournalParseError as exc:
            loaded.parse_errors.append(f"upload: {exc}")
        else:
            # No filename travels with a single-file upload; a
            # content hash keys the persisted transaction instead.
            digest = hashlib.sha256(data).hexdigest()
            event.source_file = f"upload-{digest[:16]}.xml"
            loaded.events.append(event)
            loaded.content_hashes.add(digest)
    if not loaded.events:
        raise PosImportError(
            "No parseable POS journal files in the upload."
            + (f" First error: {loaded.parse_errors[0]}"
               if loaded.parse_errors else ""),
        )
    return loaded


# ── Mapping ────────────────────────────────────────────────


def list_mappings(db: Session, store_id: int) -> list[PosMerchandiseMap]:
    return (
        db.query(PosMerchandiseMap)
        .filter_by(store_id=store_id)
        .order_by(PosMerchandiseMap.merchandise_code)
        .all()
    )


def set_mappings(
    db: Session, store_id: int, mappings: dict[str, int],
) -> list[PosMerchandiseMap]:
    """Upsert merchandise-code → department mappings. Departments
    must belong to the store; unknown ids fail the whole write."""
    if mappings:
        dept_ids = set(mappings.values())
        owned = {
            d.id for d in db.query(Department)
            .filter(
                Department.store_id == store_id,
                Department.id.in_(dept_ids),
            )
            .all()
        }
        if dept_ids - owned:
            raise PosImportError("Department not found")
    existing = {m.merchandise_code: m for m in list_mappings(db, store_id)}
    for code, dept_id in mappings.items():
        code = code.strip()
        if not code:
            continue
        row = existing.get(code)
        if row is None:
            db.add(PosMerchandiseMap(
                store_id=store_id, merchandise_code=code,
                department_id=dept_id,
            ))
        else:
            row.department_id = dept_id
    db.flush()
    return list_mappings(db, store_id)


def mapping_status(
    db: Session, store_id: int, days: list[RegisterDayAggregate],
) -> tuple[dict[str, int], list[str]]:
    """(code → department_id) for every code seen in the data,
    plus the sorted list of codes with no mapping yet."""
    seen: set[str] = set()
    for agg in days:
        seen.update(agg.departments.keys())
    mapped = {
        m.merchandise_code: int(m.department_id)
        for m in list_mappings(db, store_id)
        if m.merchandise_code in seen
    }
    unmapped = sorted(seen - set(mapped), key=lambda c: (len(c), c))
    return mapped, unmapped


# ── Commit ─────────────────────────────────────────────────


def _event_identity(e: PjrEvent) -> tuple[str, str, str, str] | None:
    """The POS event a journal file records, independent of its file
    name — only when the file carries Passport's EventSequenceID
    (the site's own monotonically increasing event counter); without
    it two files are never assumed to be the same event."""
    if not e.event_sequence_id:
        return None
    return (e.kind, e.register_id, e.event_sequence_id, e.transaction_id)


def with_staged_events(
    db: Session, store_id: int, day: date, loaded: LoadedPayload,
) -> list[PjrEvent]:
    """The upload's events plus the day's staged agent files the
    upload does not already contain.

    A commit rebuilds the day's hourly buckets, item movement and
    transactions from the events it is given, replacing what was
    stored. Committing an upload on its own therefore threw away
    every staged file it did not repeat — a partial upload silently
    truncated the day. A staged file is left out when the upload
    holds the same file: same name, same bytes, or the same POS
    event (sequence id), so nothing is counted twice. Unparseable
    staged files are skipped, as ``staged_events_for_day`` does. A
    store without the site agent has no staged files and gets the
    upload unchanged."""
    import gzip

    from api.Modules.PosImport.Models import PosJournalFile

    files = (
        db.query(PosJournalFile)
        .filter_by(store_id=store_id, business_date=day)
        .order_by(PosJournalFile.id)
        .all()
    )
    events = list(loaded.events)
    if not files:
        return events
    names = {e.source_file for e in events if e.source_file}
    identities = {
        ident for ident in (_event_identity(e) for e in events)
        if ident is not None
    }
    for f in files:
        if f.filename in names:
            continue
        try:
            raw = gzip.decompress(f.content_gz)
            event = parse_pjr(raw)
        except (PosJournalParseError, OSError):
            continue
        if hashlib.sha256(raw).hexdigest() in loaded.content_hashes:
            continue
        ident = _event_identity(event)
        if ident is not None and ident in identities:
            continue
        event.source_file = f.filename
        events.append(event)
    return events


# SQLite caps bound parameters per statement; a day holds a few
# hundred prepays at most, so this only ever splits a huge backlog.
_KEY_CHUNK = 500


def staged_prepay_completions(
    db: Session, store_id: int, day: date, events: list[PjrEvent],
) -> list[PjrEvent]:
    """Staged completions, from any business day, for the prepay
    deposits (and chained completions) ``events`` holds on ``day``
    and does not already pair.

    A prepay rung just before the site's day close is pumped after
    it, so Passport books the completion to the NEXT business day
    and it is not among the day's own files. The staged files'
    ``prepay_key`` finds it with one indexed lookup instead of a
    parse of every later file. Files ``events`` already holds (by
    name) and unparseable files are skipped. The result only marks
    what it restates (``supersede_prepaid_deposits``); it is never
    summed."""
    import gzip

    from api.Modules.PosImport.Models import PosJournalFile

    supersede_prepaid_deposits(events)
    # A completion's staged prepay_key is the identity of the event
    # it restates: a deposit, or an earlier completion in a chain.
    keys = sorted({
        e.identity_key for e in events
        if e.business_date == day and e.can_be_superseded
        and not e.superseded
    })
    if not keys:
        return []
    held = {e.source_file for e in events if e.source_file}
    found: list[PjrEvent] = []
    for start in range(0, len(keys), _KEY_CHUNK):
        rows = (
            db.query(PosJournalFile)
            .filter(
                PosJournalFile.store_id == store_id,
                PosJournalFile.prepay_key.in_(keys[start:start + _KEY_CHUNK]),
            )
            .order_by(PosJournalFile.id)
            .all()
        )
        for f in rows:
            if f.filename in held:
                continue
            try:
                event = parse_pjr(gzip.decompress(f.content_gz))
            except (PosJournalParseError, OSError):
                continue
            if not event.completes_prepay:
                continue  # the deposit's own staged copy
            event.source_file = f.filename
            found.append(event)
    return found


def register_label_for(register_key: str) -> str:
    if register_key == OUTSIDE_REGISTER_KEY:
        return OUTSIDE_REGISTER_LABEL
    return f"Register {register_key}" if register_key else "Register"


def rebuild_hourly_sales(
    db: Session, store_id: int, day: date, events: list[PjrEvent],
) -> int:
    """Replace the day's HourlySale rows from its events (G-3).
    Runs at every (re)commit so booked history is always the sum
    of the staged originals — the live per-upload increments in
    ``agent.stage_journal_file`` are a running preview this
    rebuild self-heals. Events without a clock hour are skipped
    (they still count toward day totals, just not the chart).
    Buckets hold the pre-tax sale (``sales_cents``), the same basis
    as the booked gross_sales; a superseded prepay deposit is
    skipped (callers mark it first — ``commit_business_day``).

    ``hour`` is the slot on the day's chart (``reporting_date.
    hour_slot``): hours from the shown date's midnight, so a register
    day that began before midnight has its first hour at -1 and its
    late hours past 23 — two different nights' 11 PM never mix."""
    from api.Modules.DayClose.Models import HourlySale
    from api.Modules.PosImport.Services.reporting_date import hour_slot

    sums: dict[int, int] = {}
    for e in events:
        if not e.counts_toward_sales or e.business_date != day:
            continue
        slot = hour_slot(e, day)
        if slot is None:
            continue
        sums[slot] = sums.get(slot, 0) + e.sales_cents
    (
        db.query(HourlySale)
        .filter_by(
            store_id=store_id, report_date=day, source=IMPORT_SOURCE,
        )
        .delete()
    )
    for hour, cents in sorted(sums.items()):
        db.add(HourlySale(
            store_id=store_id, report_date=day, hour=hour,
            amount_cents=cents, source=IMPORT_SOURCE,
        ))
    db.flush()
    return len(sums)


def rebuild_item_day_sales(
    db: Session, store_id: int, day: date, events: list[PjrEvent],
) -> int:
    """Replace the day's per-item movement rows from its events
    (G-2). Same delete-and-rebuild posture as the hourly buckets:
    every (re)commit makes the stored movement the exact sum of
    the staged originals. Refund quantities/amounts are negative
    end-to-end so they net out, and fuel/code-less lines are
    excluded (fuel is grade volume; a code-less line can't be
    tracked as an item).

    Cancelled lines are skipped HERE. They used to be dropped at
    parse time; G-5 keeps them so the transaction viewer can show a
    voided item, which means every consumer that sums money now
    owns the filter. Selling a $5.49 item and voiding it mid-sale
    must move zero units. A superseded prepay deposit is skipped
    too: its completion restates the same items."""
    from api.Modules.PosImport.Models import PosItemDaySale
    from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL

    qty: dict[str, float] = {}
    cents: dict[str, int] = {}
    desc: dict[str, str] = {}
    merch: dict[str, str] = {}
    for e in events:
        if not e.counts_toward_sales or e.business_date != day:
            continue
        for line in e.items:
            if line.status != LINE_STATUS_NORMAL:
                continue
            if line.is_fuel or not line.pos_code:
                continue
            code = line.pos_code
            qty[code] = qty.get(code, 0.0) + float(line.quantity or 0)
            cents[code] = cents.get(code, 0) + int(line.amount_cents or 0)
            if line.description:
                desc[code] = line.description
            if line.merchandise_code:
                merch[code] = line.merchandise_code
    (
        db.query(PosItemDaySale)
        .filter_by(store_id=store_id, business_date=day)
        .delete()
    )
    for code in sorted(cents):
        db.add(PosItemDaySale(
            store_id=store_id,
            business_date=day,
            pos_code=code,
            description=desc.get(code, "")[:160],
            merchandise_code=merch.get(code, "")[:20],
            quantity=round(qty.get(code, 0.0), 3),
            amount_cents=cents[code],
        ))
    db.flush()
    return len(cents)


def rebuild_transactions(
    db: Session, store_id: int, day: date, events: list[PjrEvent],
) -> int:
    """Replace the day's persisted transactions from its events
    (G-5). Same delete-and-rebuild posture as the hourly buckets and
    item movement: after every (re)commit the stored transactions
    are exactly what the staged originals say.

    Unlike the aggregates, this keeps EVERYTHING — refunds, voids,
    register opens, financial events, and the individual lines the
    register cancelled mid-sale. Nothing here is summed into a
    total, so nothing needs filtering out; the callers that DO sum
    (aggregate_events, rebuild_item_day_sales) own that filter. A
    prepay deposit its completion superseded is stored with
    ``superseded`` set, which is what every total over these rows
    filters on.

    Events with no ``source_file`` are skipped: without it there is
    no idempotence key, and a re-commit would duplicate them.
    """
    from api.Modules.PosImport.Models import (
        PosTransaction, PosTransactionLine, PosTransactionTender,
    )
    from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL

    # Children go first — the FK is ON DELETE CASCADE in Postgres,
    # but SQLite doesn't enforce it by default, so be explicit.
    existing = [
        row.id for row in
        db.query(PosTransaction.id)
        .filter_by(store_id=store_id, business_date=day)
        .all()
    ]
    if existing:
        for model in (PosTransactionLine, PosTransactionTender):
            (
                db.query(model)
                .filter(model.transaction_id.in_(existing))
                .delete(synchronize_session=False)
            )
        (
            db.query(PosTransaction)
            .filter(PosTransaction.id.in_(existing))
            .delete(synchronize_session=False)
        )
        db.flush()

    written = 0
    for e in events:
        if e.business_date != day or not e.source_file:
            continue
        # The day the books show it on (reporting_date module); an
        # undated event keeps its BusinessDate, as before.
        shown = e.reporting_date or day
        txn = PosTransaction(
            store_id=store_id,
            business_date=day,
            reporting_date=shown,
            dated_by_period=e.reporting_date is not None,
            source_file=e.source_file[:120],
            kind=e.kind,
            register_id=(e.register_id or "")[:20],
            cashier_id=(e.cashier_id or "")[:20],
            till_id=(e.till_id or "")[:20],
            transaction_no=(e.transaction_id or "")[:30],
            event_sequence_id=(e.event_sequence_id or "")[:20],
            started_at=e.started_at,
            ended_at=e.ended_at,
            receipt_at=e.receipt_at,
            event_hour=e.event_hour,
            outside=e.outside,
            training_mode=e.training_mode,
            offline=e.offline,
            suspended=e.suspended,
            gross_cents=e.gross_cents,
            net_cents=e.net_cents,
            tax_cents=e.tax_cents,
            grand_total_cents=e.grand_total_cents,
            has_voided_line=any(
                i.status != LINE_STATUS_NORMAL for i in e.items
            ),
            linked_reason=(e.link_reason or "")[:30],
            linked_register_id=(e.linked_register_id or "")[:20],
            linked_transaction_no=(e.linked_transaction_id or "")[:30],
            linked_started_at=e.linked_started_at,
            superseded=e.superseded,
            superseded_by_file=(e.superseded_by_file or "")[:120],
            detail_type=(e.detail_type or "")[:40],
        )
        db.add(txn)
        db.flush()  # need txn.id for the children

        for line in e.items:
            db.add(PosTransactionLine(
                transaction_id=txn.id,
                store_id=store_id,
                business_date=day,
                reporting_date=shown,
                line_seq=line.line_seq,
                status=line.status,
                pos_code=(line.pos_code or "")[:30],
                pos_code_format=(line.pos_code_format or "")[:20],
                description=(line.description or "")[:160],
                entry_method=(line.entry_method or "")[:20],
                merchandise_code=(line.merchandise_code or "")[:20],
                selling_units=(line.selling_units or "")[:20],
                tax_level_id=(line.tax_level_id or "")[:20],
                quantity=float(line.quantity or 0),
                amount_cents=int(line.amount_cents or 0),
                actual_price_cents=int(line.actual_price_cents or 0),
                regular_price_cents=int(line.regular_price_cents or 0),
                is_fuel=line.is_fuel,
                fuel_grade_id=(line.fuel_grade_id or "")[:10],
                fuel_position=(line.fuel_position or "")[:10],
                gallons=float(line.gallons or 0),
            ))
        for tender in e.tenders:
            db.add(PosTransactionTender(
                transaction_id=txn.id,
                store_id=store_id,
                business_date=day,
                reporting_date=shown,
                status=tender.status,
                code=(tender.code or "")[:30],
                sub_code=(tender.sub_code or "")[:30],
                amount_cents=int(tender.amount_cents or 0),
                is_change=tender.is_change,
            ))
        written += 1

    db.flush()
    return written


_IMPORT_NOTE_PREFIX = "Imported from Gilbarco journal — "
_IMPORT_NOTE_RE = re.compile(
    re.escape(_IMPORT_NOTE_PREFIX) + r"\d+ sales(, \d+ refunds)?",
)


def _is_import_note(notes: str | None) -> bool:
    """True when ``notes`` is blank or exactly what an import wrote
    (safe to refresh); anything else was typed by a person."""
    text = (notes or "").strip()
    return not text or _IMPORT_NOTE_RE.fullmatch(text) is not None


@dataclass
class CommitDayResult:
    day: date
    closes_written: int
    registers: list[str]


def commit_business_day(
    db: Session, store_id: int, day: date, *,
    events: list[PjrEvent], created_by: int | None,
) -> CommitDayResult:
    """Book one Passport business day. Leaves commit to the
    Controller (invariant #7 pattern).

    Every prepay deposit with a completion — in ``events`` or staged
    on a later business day — is marked superseded first, so the
    closes, hourly buckets, item movement and stored transactions
    below all count the ticket once, from its completion.

    One date for a register day (owner, 2026-12-16): each event gets
    its reporting date (``reporting_date.date_events``), the day's
    transactions are rebuilt with it, and every reporting date the
    day touches now — or touched before this booking — is booked
    again from all the events shown on it (``_book_reporting_date``),
    so a day that moves from 5 Dec to 6 Dec leaves nothing behind on
    5 Dec."""
    from api.Modules.PosImport.Models import PosTransaction
    from api.Modules.PosImport.Services.reporting_date import date_events

    supersede_prepaid_deposits(
        events, staged_prepay_completions(db, store_id, day, events),
    )
    days = [
        a for a in aggregate_events(events) if a.business_date == day
    ]
    if not days:
        raise PosImportError(
            f"The upload has no activity for {day.isoformat()}.",
        )
    _, unmapped = mapping_status(db, store_id, days)
    if unmapped:
        raise PosImportError(
            "Unmapped merchandise codes: " + ", ".join(unmapped)
            + ". Map every code to one of your departments first.",
        )

    shown_before = {
        d for (d,) in db.query(PosTransaction.reporting_date)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.business_date == day,
            PosTransaction.reporting_date.isnot(None),
        )
        .distinct()
        .all()
    }
    # A register's hand-typed drawer count or note follows the
    # register to the day its close now sits on.
    kept = _typed_on_closes(db, store_id, shown_before | {day})
    shown_now = date_events(db, store_id, day, events)

    registers: list[str] = []
    closes = 0
    # All or nothing: a date that cannot be booked (a neighbour day
    # booked from a manual upload, a code unmapped since) leaves the
    # earlier booking exactly as it was.
    with db.begin_nested():
        rebuild_transactions(db, store_id, day, events)
        for shown in sorted(shown_before | shown_now | {day}):
            labels = _book_reporting_date(
                db, store_id, shown, day=day, events=events,
                created_by=created_by, kept=kept,
            )
            closes += len(labels)
            registers.extend(lb for lb in labels if lb not in registers)
    return CommitDayResult(
        day=day, closes_written=closes, registers=registers,
    )


def _typed_on_closes(
    db: Session, store_id: int, dates: set[date],
) -> dict[str, tuple[float | None, str]]:
    """Per register: the drawer count and a typed (non-import) note on
    its imported closes on ``dates`` — what a re-booking must keep."""
    kept: dict[str, tuple[float | None, str]] = {}
    rows = (
        db.query(RegisterClose)
        .filter(
            RegisterClose.store_id == store_id,
            RegisterClose.report_date.in_(sorted(dates)),
            RegisterClose.source == IMPORT_SOURCE,
            RegisterClose.shift_label == "",
        )
        .all()
    )
    for row in rows:
        counted = (
            float(row.cash_counted) if row.cash_counted is not None else None
        )
        note = "" if _is_import_note(row.notes) else str(row.notes)
        if counted is None and not note:
            continue
        kept.setdefault(str(row.register_label), (counted, note))
    return kept


def _events_shown_on(
    db: Session, store_id: int, shown: date, *,
    day: date, events: list[PjrEvent],
) -> list[PjrEvent]:
    """Every event the books show on ``shown``: this booking's own
    (``day``) plus those of other business days whose stored
    transactions carry that date, re-read from their staged files."""
    from api.Modules.PosImport.Models import PosTransaction
    from api.Modules.PosImport.Services.agent import staged_events_for_day

    pool = [
        e for e in events
        if e.business_date == day and (e.reporting_date or day) == shown
    ]
    others: dict[date, set[str]] = {}
    for bd, name in (
        db.query(PosTransaction.business_date, PosTransaction.source_file)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.reporting_date == shown,
            PosTransaction.business_date != day,
        )
        .all()
    ):
        others.setdefault(bd, set()).add(name)
    for bd in sorted(others):
        staged = staged_events_for_day(db, store_id, bd)
        names = others[bd]
        if names - {e.source_file for e in staged}:
            raise PosImportError(
                f"{bd.isoformat()} shares {shown.isoformat()} and was "
                "booked from a manual upload; book it again first.",
            )
        supersede_prepaid_deposits(
            staged, staged_prepay_completions(db, store_id, bd, staged),
        )
        pool.extend(e for e in staged if e.source_file in names)
    # The aggregates group by business_date: give every event the
    # date it is shown on (copies — the caller's events keep theirs).
    return [replace(e, business_date=shown) for e in pool]


def _book_reporting_date(
    db: Session, store_id: int, shown: date, *,
    day: date, events: list[PjrEvent], created_by: int | None,
    kept: dict[str, tuple[float | None, str]],
) -> list[str]:
    """Rebuild everything the books show on ``shown`` — the register
    closes, hourly buckets and item movement — from every event shown
    on it. Returns the registers written. A date left with no events
    loses its imported rows."""
    pool = _events_shown_on(db, store_id, shown, day=day, events=events)
    aggs = [a for a in aggregate_events(pool) if a.business_date == shown]
    mapped, unmapped = mapping_status(db, store_id, aggs)
    if unmapped:
        raise PosImportError(
            "Unmapped merchandise codes: " + ", ".join(unmapped)
            + ". Map every code to one of your departments first.",
        )

    registers: list[str] = []
    for agg in aggs:
        dept_cents: dict[int, int] = {}
        for code, cents in agg.departments.items():
            # Two codes may map to one department — sum them.
            dept_id = mapped[code]
            dept_cents[dept_id] = dept_cents.get(dept_id, 0) + cents
        # A department that nets BELOW zero keeps its line. A paid-out
        # department (lottery / lotto cashed) is minus every day, and
        # the close's gross sales already has it taken off: dropping
        # the line left the departments adding up to more than the
        # close, by exactly what was paid out (on two real stores,
        # 251 of 433 register-days). Only an exact zero is no line.
        dept_sales = {
            dept_id: cents / 100.0
            for dept_id, cents in dept_cents.items() if cents
        }
        label = register_label_for(agg.register_id)
        note = (
            f"{_IMPORT_NOTE_PREFIX}{agg.sale_count} sales"
            + (f", {agg.refund_count} refunds" if agg.refund_count else "")
        )
        # The journal knows the register's totals, not what the
        # cashier counted or wrote: a re-commit keeps the drawer
        # count and any note a person typed on the close — also when
        # the register's day moved to this date.
        existing = (
            db.query(RegisterClose)
            .filter_by(
                store_id=store_id, report_date=shown,
                register_label=label, shift_label="",
            )
            .first()
        )
        cash_counted = (
            float(existing.cash_counted)
            if existing is not None and existing.cash_counted is not None
            else None
        )
        if existing is not None and not _is_import_note(existing.notes):
            note = str(existing.notes)
        carried_count, carried_note = kept.get(label, (None, ""))
        if cash_counted is None:
            cash_counted = carried_count
        if carried_note and _is_import_note(note):
            note = carried_note
        upsert_register_close(
            db, store_id, shown,
            register_label=label,
            shift_label="",
            gross_sales=agg.net_sales_cents / 100.0,
            sales_tax=agg.tax_cents / 100.0,
            cash_total=agg.cash_cents / 100.0,
            card_total=agg.card_cents / 100.0,
            other_total=agg.other_tender_cents / 100.0,
            cash_counted=cash_counted,
            notes=note[:500],
            department_sales=dept_sales,
            created_by=created_by,
            source=IMPORT_SOURCE,
        )
        registers.append(label)

    # An imported close an earlier booking left on this date, for a
    # register with no events here any more (its day moved), goes.
    for row in (
        db.query(RegisterClose)
        .filter(
            RegisterClose.store_id == store_id,
            RegisterClose.report_date == shown,
            RegisterClose.source == IMPORT_SOURCE,
            RegisterClose.shift_label == "",
        )
        .all()
    ):
        if row.register_label not in registers:
            db.delete(row)
    db.flush()
    rebuild_hourly_sales(db, store_id, shown, pool)
    rebuild_item_day_sales(db, store_id, shown, pool)
    return registers


__all__ = [
    "CommitDayResult", "IMPORT_SOURCE", "LoadedPayload",
    "MAX_PAYLOAD_BYTES", "PosImportError", "commit_business_day",
    "list_mappings", "load_pjr_payload", "mapping_status",
    "rebuild_hourly_sales", "rebuild_item_day_sales",
    "rebuild_transactions",
    "register_label_for", "set_mappings", "staged_prepay_completions",
    "with_staged_events",
]
