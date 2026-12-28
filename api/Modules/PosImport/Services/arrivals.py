"""PosImport — a transaction is listed the moment it comes in.

Owner, 2026-11-20: "insert on arrival: don't wait for the day to close
or be booked"; built 2026-12-28, when the first real store had sent its
sales all day and Retail → Transactions was empty, and he said it
again: the page has nothing to do with the day close. A register day
books only after it has closed AND every department number of it is set
up, so a new store saw nothing for a day, or for as long as one number
was missing.

Every staged event now gets its ``PosTransaction`` row (items and
payments with it) right after its upload, marked ``unbooked``. The mark
is for the books alone:

* They never read an unbooked row: no close, no item movement, no
  stock, no Daily book figure, and it does not make its day "booked"
  (``agent.is_booked``). They read what they read before.
* A list never asks for it and never shows it (Transactions, its Items
  tab, the Dashboard's register tile).
* Booking the day writes the day's rows anew without the mark, under
  the ids they had (``ingest.rebuild_transactions``), so nothing is
  listed twice and a link to a transaction still opens it.

A row here is what booking would write (``write_transactions``), but
for two things only a whole day can say, both put right as more comes
in: which prepay deposit a completion replaced (``_pair_prepays``), and
the date it is shown on (``_redate``). Every case and its test is in
``SCENARIOS.md``.
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, true
from sqlalchemy.orm import Session

from api.Modules.PosImport.Models import (
    PosJournalEvent, PosJournalFile, PosTransaction, PosTransactionLine,
    PosTransactionTender,
)
from api.Modules.PosImport.Services.agent import (
    StageResult, file_events, newest_business_date,
)
from api.Modules.PosImport.Services.ingest import write_transactions
from api.Modules.PosImport.Services.naxml import (
    LINE_STATUS_NORMAL, UNLINKED_RESTATE_WINDOW, PjrEvent,
    PosJournalParseError,
    supersede_prepaid_deposits,
)
from api.Modules.PosImport.Services.reporting_date import (
    Period, date_for, load_periods, provisional_date,
)

_log = logging.getLogger(__name__)

# What came in before this rule, or while the server was going down, is
# listed by the store's next uploads: at most this many files in one,
# and no file more once they hold this many transactions (a combined
# file holds hundreds), so no upload waits long, the newest first...
CATCH_UP_FILES = 100
CATCH_UP_TRANSACTIONS = 600
# ...and no further back than this: older days are booked or given up.
CATCH_UP_DAYS = 31

# {store: (the files under this id are still to be looked at, 0 when
# none is; when that was noted)}. A note of this process only, and "none
# is" holds for so many seconds: a file another process could not list,
# or one that failed here, is found by the store's uploads after that.
_STILL_BEHIND: dict[int, tuple[int, float]] = {}
_LOOK_AGAIN_AFTER = 300.0

# SQLite caps bound parameters per statement.
_CHUNK = 500


def list_arrivals(db: Session, store_id: int, result: StageResult) -> int:
    """List what this upload brought, and what an earlier one left
    unlisted; returns how many. After ``book_after_upload``, under the
    same per-store lock: a store's rows are written by one upload at a
    time. A file that cannot be listed is logged and stops nothing,
    neither the upload nor the files beside it. Caller commits."""
    from api.Core.Database import lock_store

    if result.duplicate and _behind(store_id) == 0:
        return 0
    lock_store(db, store_id)
    if result.redate_day is not None:
        _redate(db, store_id, result.redate_day)
    listed = 0
    periods: dict[date, list[Period]] = {}
    for file_id, names in _unlisted_files(
        db, store_id, int(result.file.id),
    ).items():
        try:
            with db.begin_nested():
                listed += _list_file(db, store_id, file_id, names, periods)
        except Exception:
            _log.exception(
                "register file %s of store %s not listed", file_id, store_id,
            )
    return listed


def _behind(store_id: int) -> int | None:
    """What is noted for the store, None when it is to be asked."""
    under, noted = _STILL_BEHIND.get(store_id, (None, 0.0))
    if under == 0 and time.monotonic() - noted > _LOOK_AGAIN_AFTER:
        return None
    return under


def ask_again(store_id: int) -> None:
    """The listing failed as a whole (the database was away): the next
    upload looks for what was left behind."""
    _STILL_BEHIND.pop(store_id, None)


def _unlisted_files(
    db: Session, store_id: int, file_id: int,
) -> dict[int, set[str]]:
    """{file: the names of its events that have no row}, oldest first:
    this upload's file, and the ones left behind."""
    unlisted = db.query(
        PosJournalEvent.file_id, PosJournalEvent.source_file,
    ).filter(
        PosJournalEvent.store_id == store_id,
        PosJournalEvent.business_date.isnot(None),
        # The same transaction from another file (P11) is listed once.
        PosJournalEvent.repeat_of == "",
        ~exists().where(and_(
            PosTransaction.store_id == PosJournalEvent.store_id,
            PosTransaction.source_file == PosJournalEvent.source_file,
        )),
    )
    ids = [file_id, *_left_behind(db, store_id, unlisted)]
    found: dict[int, set[str]] = defaultdict(set)
    for fid, name in unlisted.filter(
        PosJournalEvent.file_id.in_(ids),
    ).order_by(PosJournalEvent.file_id):
        found[int(fid)].add(str(name))
    return found


def _left_behind(db: Session, store_id: int, unlisted: Any) -> list[int]:
    """The next files to catch up on, going back from the newest."""
    under = _behind(store_id)
    if under == 0:
        return []
    newest = newest_business_date(db, store_id)
    if newest is None:
        return []
    behind = unlisted.with_entities(
        PosJournalEvent.file_id, func.count(),
    ).filter(
        PosJournalEvent.business_date >= newest - timedelta(days=CATCH_UP_DAYS),
    )
    if under is not None:
        behind = behind.filter(PosJournalEvent.file_id < under)
    files = behind.group_by(PosJournalEvent.file_id).order_by(
        PosJournalEvent.file_id.desc(),
    ).limit(CATCH_UP_FILES).all()
    ids: list[int] = []
    held = 0
    for file_id, transactions in files:
        if held >= CATCH_UP_TRANSACTIONS:
            break
        ids.append(int(file_id))
        held += int(transactions)
    more = len(ids) < len(files) or len(files) == CATCH_UP_FILES
    _STILL_BEHIND[store_id] = (ids[-1] if more else 0, time.monotonic())
    return ids


def _list_file(
    db: Session, store_id: int, file_id: int, names: set[str],
    periods: dict[date, list[Period]],
) -> int:
    stored = db.get(PosJournalFile, file_id)
    if stored is None:
        return 0
    events = [e for e in file_events(stored) if e.source_file in names]
    _pair_prepays(db, store_id, events)
    by_day: dict[date, list[PjrEvent]] = defaultdict(list)
    for e in events:
        if e.business_date is not None:
            by_day[e.business_date].append(e)
    for day, own in by_day.items():
        if day not in periods:
            periods[day] = load_periods(db, store_id, day, day)
        for e in own:
            e.reporting_date = _shown_on(day, e.event_time, periods[day])
        write_transactions(db, store_id, day, own, unbooked=True)
    return len(events)


# ── The date it is shown on ────────────────────────────────


def _shown_on(
    day: date, at: datetime | None, periods: list[Period],
) -> date:
    """The date the books are going to show it on, as far as anybody
    can say now (``reporting_date``, rules 1 to 3)."""
    return date_for(
        day, at, periods, provisional_date(day, periods, [at] if at else []),
    )


def _redate(db: Session, store_id: int, day: date) -> None:
    """A day close report said when register day ``day`` ended: the
    sales listed for it, and for the days after it (whose own end is
    guessed from this one), move to the date that follows from it."""
    rows = db.query(
        PosTransaction.id, PosTransaction.business_date,
        PosTransaction.reporting_date, PosTransaction.started_at,
        PosTransaction.ended_at,
    ).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.unbooked.is_(True),
        PosTransaction.business_date >= day,
    ).all()
    periods = {
        d: load_periods(db, store_id, d, d)
        for d in {row.business_date for row in rows}
    }
    moved: dict[date, list[int]] = defaultdict(list)
    for row in rows:
        shown = _shown_on(
            row.business_date, row.ended_at or row.started_at,
            periods[row.business_date],
        )
        if shown != row.reporting_date:
            moved[shown].append(int(row.id))
    for shown, ids in moved.items():
        for start in range(0, len(ids), _CHUNK):
            some = ids[start:start + _CHUNK]
            for model, column in (
                (PosTransactionLine, PosTransactionLine.transaction_id),
                (PosTransactionTender, PosTransactionTender.transaction_id),
                (PosTransaction, PosTransaction.id),
            ):
                db.query(model).filter(column.in_(some)).update(
                    {"reporting_date": shown}, synchronize_session=False,
                )


# ── Fuel prepays ───────────────────────────────────────────


def _pair_prepays(
    db: Session, store_id: int, events: list[PjrEvent],
) -> None:
    """A fuel prepay comes as two transactions, the deposit and the sale
    that restates it, in either order: count it once. The rule is
    booking's own (``supersede_prepaid_deposits``), asked over the
    transactions that can have to do with ``events`` (``_related``).
    Marks ``events``, and the rows listed before them. A deposit on a
    booked day is not touched: that day is booked again
    (``rebook_for_late_completion``)."""
    prepaid = [e for e in events if e.prepay_key or e.cancels_prepay]
    if not prepaid:
        return
    others = _related(db, store_id, prepaid, {e.source_file for e in events})
    named = {e.source_file for e in others}
    here = named | {e.source_file for e in events}
    rows = {
        str(r.source_file): r for r in db.query(PosTransaction).filter(
            PosTransaction.store_id == store_id,
            PosTransaction.source_file.in_(sorted(named)),
        )
    } if named else {}
    done = set()
    for other in others:
        row = rows.get(other.source_file)
        # Marked by one that is here too: asked again with what is known
        # now. By another one, or by its day's booking: it stays as it is.
        if row is not None and row.superseded and not (
            row.unbooked and row.superseded_by_file in here
        ):
            other.superseded = True
            other.superseded_by_file = str(row.superseded_by_file or "")
            other.prepay_voided = bool(row.prepay_voided)
            done.add(other.superseded_by_file)
    for e in (*others, *events):
        # It replaced that one, so no other for want of a link.
        e.replaced_unlinked = e.source_file in done
    supersede_prepaid_deposits([*others, *events])
    for other in others:
        row = rows.get(other.source_file)
        if row is None or not row.unbooked:
            continue
        row.superseded = other.superseded
        row.superseded_by_file = (other.superseded_by_file or "")[:120]
        row.prepay_voided = other.prepay_voided or other.voids_prepay
    db.flush()


def _related(
    db: Session, store_id: int, prepaid: list[PjrEvent], own: set[str],
) -> list[PjrEvent]:
    """The staged transactions a prepay's pairing has to look at, but
    for the file's own: the ones that share a key with it whatever
    their day (its other half, and the one it restates in a chain), and
    the listed ones of its register day within the hour a restating
    transaction takes, for the two kinds that carry no usable link
    (``_restating``)."""
    keys = sorted({
        key for e in prepaid for key in (e.prepay_key, e.identity_key) if key
    })
    index = db.query(
        PosJournalEvent.file_id, PosJournalEvent.source_file,
    ).filter(
        PosJournalEvent.store_id == store_id, PosJournalEvent.repeat_of == "",
    )
    asked = [index.filter(or_(
        PosJournalEvent.prepay_key.in_(keys),
        PosJournalEvent.identity_key.in_(keys),
    ))] if keys else []
    asked += [
        index.join(PosTransaction, and_(
            PosTransaction.store_id == PosJournalEvent.store_id,
            PosTransaction.source_file == PosJournalEvent.source_file,
        )).filter(
            PosTransaction.store_id == store_id,
            PosTransaction.business_date == e.business_date,
            PosTransaction.started_at >= e.started_at - UNLINKED_RESTATE_WINDOW,
            PosTransaction.started_at <= e.started_at + UNLINKED_RESTATE_WINDOW,
            _restating(e),
        )
        for e in prepaid if e.started_at is not None
    ]
    names: dict[int, set[str]] = defaultdict(set)
    for query in asked:
        for file_id, name in query:
            if name not in own:
                names[int(file_id)].add(str(name))
    found: list[PjrEvent] = []
    for stored in db.query(PosJournalFile).filter(
        PosJournalFile.id.in_(sorted(names)),
    ).order_by(PosJournalFile.id):
        try:
            found.extend(
                e for e in file_events(stored)
                if e.source_file in names[int(stored.id)]
            )
        except (PosJournalParseError, OSError):
            continue
    return found


def _restating(e: PjrEvent) -> Any:
    """Another half of a prepay carries a key. The sale that cancels
    one names nothing: for a deposit that comes after it, it is known by
    the same money handed over (``naxml._restates``)."""
    keyed = PosJournalEvent.prepay_key != ""
    paid = next((
        t for t in e.tenders
        if t.status == LINE_STATUS_NORMAL and not t.is_change
    ), None)
    if not (e.is_prepay_deposit and e.suspended):
        return keyed
    if paid is None:
        return true()
    return or_(keyed, exists().where(and_(
        PosTransactionTender.transaction_id == PosTransaction.id,
        PosTransactionTender.code == (paid.code or "")[:30],
        PosTransactionTender.amount_cents == paid.amount_cents,
        PosTransactionTender.is_change.is_(False),
    )))


__all__ = ["CATCH_UP_DAYS", "CATCH_UP_FILES", "ask_again", "list_arrivals"]
