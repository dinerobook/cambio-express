"""PosImport — transaction browsing (G-6).

Read-only queries over the ``pos_transaction`` family. These rows
are derived from the staged journal files, so this module never
writes: it exists so an operator can answer "what sold on this
ticket?" and "which tickets had an item voided?".

**The page does not depend on the day close or on booking** (owner,
2026-12-28: it is there to see current and old transactions). A
transaction is here the moment its file comes in (``arrivals.py``),
under its own date and time (``happened_between``), and nothing here
asks for ``PosTransaction.unbooked``. The day the books count it on
(``reporting_date``) is only a line on its detail page.

One rule runs through all of it: **a cancelled line is real data.**
It is returned to the caller and flagged, because a voided item is
precisely what a manager is looking for — but it is never summed.
Every money figure here comes from the parent event's own totals,
which the parser already computed with cancelled lines excluded.

The same holds for a fuel prepay deposit its completion superseded
(naxml module docstring): the ticket is listed, flagged, and points
at its completion, but no total here adds it — the completion
restates the whole ticket. A prepay whose completion is a void is
flagged ``prepay_voided`` (the customer got all the money back): its
deposit is superseded and the void counts nothing, so neither adds.

And for every event that is not a sale or refund (``SALES_KINDS``):
a VoidEvent keeps Passport's full ``TransactionTotalGrandAmount``
although nothing was sold, so a void is listed and never summed.
``counts_toward_sales`` is the one filter every money total uses.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import (
    ColumnElement, Date, and_, case, false, func, literal, or_, true,
)
from sqlalchemy.orm import Session, selectinload

from api.Core.Clock import local_to_utc
from api.Core.Money import to_dollars
from api.Modules.PosImport.Models import (
    PosCashier, PosMerchandiseMap, PosTransaction, PosTransactionLine,
)
from api.Modules.PosImport.Services.naxml import NO_SALE_DETAIL, SALES_KINDS

# Guard rails on the list query. A c-store runs a few thousand
# tickets a day, so an unbounded range would page through months of
# rows to render one screen.
MAX_RANGE_DAYS = 92
MAX_PER_PAGE = 200

# The list's ``kind`` filter: the register's own event kinds, plus
# "no_sale" — an OtherEvent whose alert says the drawer opened with
# nothing sold (``detail_type == NO_SALE_DETAIL``).
KIND_NO_SALE = "no_sale"
KINDS = ("sale", "refund", "void", "financial", "other", KIND_NO_SALE)
CASHIER_NAME_MAX = 80


class TransactionQueryError(Exception):
    """User-safe failure (bad range, unknown filter…)."""


def counts_toward_sales() -> ColumnElement[bool]:
    """The ``pos_transaction`` rows a money total may add: the SQL
    twin of ``PjrEvent.counts_toward_sales``. Sales and refunds
    only — a void carries the grand total of a ticket nobody paid
    for, and register opens and financial events are not sales —
    minus prepay deposits a completion superseded and training mode."""
    return and_(
        PosTransaction.kind.in_(SALES_KINDS),
        PosTransaction.superseded.is_(False),
        PosTransaction.training_mode.is_(False),
    )


def register_stamp(value: Any, timezone: str | None) -> str | None:
    """A register time as the API sends every timestamp: naive UTC.

    The journal's times are the register's own wall clock (14:02 for
    a sale at 2:02 PM at the store), stored as written. Read in the
    store's zone and turned into UTC here, the SPA shows them back in
    store time like every other timestamp, rather than five or six
    hours early. A store with no zone set gets the time unchanged."""
    utc = local_to_utc(value, timezone)
    return utc.isoformat() if utc is not None else None


def store_timezone(db: Session, store_id: int) -> str:
    """The store's IANA zone, "" when it has none."""
    from api.Modules.Tenancy.Models import Store

    store = db.get(Store, store_id)
    return str(getattr(store, "timezone", "") or "")


def own_time() -> ColumnElement[Any]:
    """When the transaction happened, by the register's own clock: its
    end (EventEndDate + EventEndTime), else its start (the owner's rule
    for every time a transaction shows or sorts by, 2026-11-20). Never
    ReceiptTime, though it equals the end on every transaction in both
    sample stores. One the register gave no time at all (none in the
    sample stores) stands at the start of the day the books have it on.
    Written as the index is (``ix_retail_pos_transaction_own_time``)."""
    return func.coalesce(
        PosTransaction.ended_at, PosTransaction.started_at,
        PosTransaction.reporting_date,
    )


def happened_between(
    store_id: int, start: date, end: date,
) -> ColumnElement[bool]:
    """The store's transactions a From / To range lists, ``end``
    included: by their OWN date (``own_time``), never the register day's
    (owner, 2026-12-28, "apni tareekh"). A Coke rung at 10:30 PM on Dec
    27, after the register was closed at 10:07 PM, is under Dec 27 here,
    and in the Daily book of Dec 28. The register's clock is the store's
    wall clock, so no timezone comes in. The one place that says it, for
    the list, its search, the Items tab and their CSV."""
    at = own_time()
    return and_(
        PosTransaction.store_id == store_id,
        at >= literal(start, Date),
        at < literal(end + timedelta(days=1), Date),
    )


def lines_near(
    db: Session, store_id: int, start: date, end: date,
) -> ColumnElement[bool]:
    """The item lines of the range's transactions, and some of the days
    beside it: a line has no time of its own, only its day in the books,
    so this keeps a query on the lines' own index and
    ``happened_between`` on the joined transaction says which ones. The
    days are listed, not asked as min() and max(): Postgres answers
    those by walking the store's whole history."""
    days = [
        day for (day,) in db.query(PosTransaction.reporting_date)
        .filter(happened_between(store_id, start, end)).distinct()
        if day is not None
    ]
    if not days:
        return false()
    return and_(
        PosTransactionLine.store_id == store_id,
        PosTransactionLine.reporting_date >= min(days),
        PosTransactionLine.reporting_date <= max(days),
    )


def _shown(row: Any) -> date:
    """The day the books show a transaction (or line) on."""
    return row.reporting_date or row.business_date


def _is_no_sale() -> ColumnElement[bool]:
    return and_(
        PosTransaction.kind == "other",
        PosTransaction.detail_type == NO_SALE_DETAIL,
    )


def _has_voided_item() -> ColumnElement[bool]:
    """A ticket the cashier finished with an item voided on it. A whole
    voided ticket (``kind == "void"``) marks every line cancelled, but
    it belongs to the Voids tab, not "With a voided item": counting it
    in both made the two tabs overlap."""
    return and_(
        PosTransaction.has_voided_line.is_(True),
        PosTransaction.kind != "void",
    )


def _tab_condition(kind: str, voided_only: bool) -> ColumnElement[bool]:
    """The kind tab's filter over the shared scope (``_scope_query``)."""
    conds: list[ColumnElement[bool]] = []
    if kind == KIND_NO_SALE:
        conds.append(_is_no_sale())
    elif kind:
        conds.append(PosTransaction.kind == kind)
    if voided_only:
        conds.append(_has_voided_item())
    return and_(true(), *conds)


def _scope_query(
    db: Session, store_id: int, start: date, end: date, *,
    q: str = "", register_id: str = "",
) -> Any:
    """The range, register and search every view of the list shares —
    everything but the kind tab, so the tabs can count it."""
    query = db.query(PosTransaction).filter(
        happened_between(store_id, start, end),
    )
    if register_id:
        query = query.filter(PosTransaction.register_id == register_id)
    needle = q.strip()
    if needle:
        # Ticket number and cashier are what an operator actually has
        # in hand (off a receipt or a shift report) — the cashier by
        # number or by the name the store gave it; item description
        # is the "what did they buy" case, so it searches the lines.
        # Only the range's lines: a store's whole history is hundreds
        # of thousands of them, and a search across all of it took
        # seconds for the week on screen.
        line_hits = (
            db.query(PosTransactionLine.transaction_id)
            .filter(
                lines_near(db, store_id, start, end),
                func.lower(PosTransactionLine.description)
                .contains(needle.lower()),
            )
        )
        named = (
            db.query(PosCashier.cashier_id)
            .filter(
                PosCashier.store_id == store_id,
                func.lower(PosCashier.name).contains(needle.lower()),
            )
        )
        query = query.filter(or_(
            PosTransaction.transaction_no.contains(needle),
            PosTransaction.cashier_id.contains(needle),
            PosTransaction.cashier_id.in_(named),
            PosTransaction.id.in_(line_hits),
        ))
    return query


def _tally(cond: ColumnElement[bool]) -> Any:
    # A CASE rather than SUM(boolean): summing a bool works on SQLite
    # and Postgres by different rules, and this stays honest on both.
    return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)


def _kind_tallies() -> list[tuple[str, ColumnElement[bool]]]:
    """Each tab of the list (but "all") and the tickets it holds."""
    return [
        ("sale", PosTransaction.kind == "sale"),
        ("refund", PosTransaction.kind == "refund"),
        ("void", PosTransaction.kind == "void"),
        ("voided_items", _has_voided_item()),
        (KIND_NO_SALE, _is_no_sale()),
    ]


def cashier_names(db: Session, store_id: int) -> dict[str, str]:
    """Cashier number → the name the store gave it (named ones only)."""
    return {
        str(c.cashier_id): str(c.name)
        for c in db.query(PosCashier).filter(PosCashier.store_id == store_id)
        if c.name
    }


def list_transactions(
    db: Session, store_id: int, start: date, end: date, *,
    q: str = "", kind: str = "", register_id: str = "",
    voided_only: bool = False, page: int = 1, per_page: int = 50,
) -> dict[str, Any]:
    """One page of tickets, newest first, plus totals for the WHOLE
    filtered set.

    The totals deliberately span every matching row rather than the
    page: a footer that only added up the visible rows would
    disagree with the count beside it and read as a bug.
    """
    if end < start:
        raise TransactionQueryError("end must not be before start.")
    if kind and kind not in KINDS:
        raise TransactionQueryError(f"Unknown kind: {kind}.")
    if (end - start).days > MAX_RANGE_DAYS:
        raise TransactionQueryError(
            f"Range is limited to {MAX_RANGE_DAYS} days.",
        )
    per_page = max(1, min(int(per_page or 50), MAX_PER_PAGE))
    page = max(1, int(page or 1))

    scope = _scope_query(
        db, store_id, start, end, q=q, register_id=register_id,
    )
    tab = _tab_condition(kind, voided_only)
    # Every figure in ONE pass over the range: a search scans the
    # range's item lines, and it used to run once per figure (five
    # times a keystroke). The tab counts, then the open tab's own
    # count and money. `total` counts every listed ticket; the money
    # beside it adds only the ones that count (a void tab shows $0).
    tallies = _kind_tallies()
    figures = scope.with_entities(
        func.count(PosTransaction.id),
        *(_tally(cond) for _, cond in tallies),
        _tally(tab),
        func.coalesce(func.sum(case(
            (and_(tab, counts_toward_sales()), PosTransaction.grand_total_cents),
            else_=0,
        )), 0),
    ).one()
    keys = ("all", *(key for key, _ in tallies))
    counts_by_kind = {k: int(v or 0) for k, v in zip(keys, figures)}
    total = int(figures[len(keys)] or 0)
    total_grand_cents = int(figures[len(keys) + 1] or 0)
    query = scope.filter(tab)
    rows = (
        query
        .order_by(own_time().desc(), PosTransaction.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    names = cashier_names(db, store_id)
    tz = store_timezone(db, store_id)
    # One grouped count for the page rather than N per-row queries.
    counts = dict(
        db.query(
            PosTransactionLine.transaction_id,
            func.count(PosTransactionLine.id),
        )
        .filter(PosTransactionLine.transaction_id.in_([r.id for r in rows]))
        .group_by(PosTransactionLine.transaction_id)
        .all(),
    ) if rows else {}

    return {
        "rows": [
            {
                "id": t.id,
                "business_date": t.business_date.isoformat(),
                "reporting_date": _shown(t).isoformat(),
                "kind": t.kind or "",
                "register_id": t.register_id or "",
                "cashier_id": t.cashier_id or "",
                "cashier_name": names.get(t.cashier_id or "", ""),
                "transaction_no": t.transaction_no or "",
                "receipt_at": register_stamp(t.receipt_at, tz),
                "started_at": register_stamp(t.started_at, tz),
                "ended_at": register_stamp(t.ended_at, tz),
                "detail_type": t.detail_type or "",
                "item_count": int(counts.get(t.id, 0)),
                "gross": to_dollars(t.gross_cents),
                "tax": to_dollars(t.tax_cents),
                "grand_total": to_dollars(t.grand_total_cents),
                "has_voided_line": bool(t.has_voided_line),
                "training_mode": bool(t.training_mode),
                "offline": bool(t.offline),
                "suspended": bool(t.suspended),
                "superseded": bool(t.superseded),
                "prepay_voided": bool(t.prepay_voided),
            }
            for t in rows
        ],
        "total": total,
        "page": page,
        "total_pages": max(1, (total + per_page - 1) // per_page),
        "total_grand": to_dollars(int(total_grand_cents)),
        # The "With a voided item" tab's count (kept for older pages).
        "voided_count": counts_by_kind["voided_items"],
        "kind_counts": counts_by_kind,
    }


def transaction_detail(
    db: Session, store_id: int, transaction_id: int,
) -> dict[str, Any] | None:
    """One ticket with every line and tender.

    Cancelled lines come back with ``status="cancel"`` rather than
    being filtered out — seeing the void IS the point. The money
    fields on the event exclude them already.
    """
    txn = (
        db.query(PosTransaction)
        .options(
            selectinload(PosTransaction.lines),
            selectinload(PosTransaction.tenders),
        )
        .filter(
            PosTransaction.id == transaction_id,
            PosTransaction.store_id == store_id,
        )
        .first()
    )
    if txn is None:
        return None
    # The other half of a prepaid ticket, looked up by what is stable
    # across day rebuilds (a file name, Passport's own keys) rather
    # than a stored id. Either may be absent: not imported yet, or
    # before the export started.
    completion_id = None
    if txn.superseded and txn.superseded_by_file:
        completion_id = (
            db.query(PosTransaction.id)
            .filter_by(store_id=store_id, source_file=txn.superseded_by_file)
            .scalar()
        )
    deposit_id = None
    if txn.linked_reason and txn.linked_started_at is not None:
        deposit_id = (
            db.query(PosTransaction.id)
            .filter(
                PosTransaction.store_id == store_id,
                PosTransaction.transaction_no == txn.linked_transaction_no,
                PosTransaction.started_at == txn.linked_started_at,
                PosTransaction.id != txn.id,
            )
            .order_by(PosTransaction.id)
            .limit(1)
            .scalar()
        )
    tz = store_timezone(db, store_id)
    departments = department_names(db, store_id)
    return {
        "id": txn.id,
        "business_date": txn.business_date.isoformat(),
        "reporting_date": _shown(txn).isoformat(),
        "source_file": txn.source_file or "",
        "kind": txn.kind or "",
        "register_id": txn.register_id or "",
        "cashier_id": txn.cashier_id or "",
        "cashier_name": cashier_names(db, store_id).get(txn.cashier_id or "", ""),
        "detail_type": txn.detail_type or "",
        "till_id": txn.till_id or "",
        "transaction_no": txn.transaction_no or "",
        "event_sequence_id": txn.event_sequence_id or "",
        "started_at": register_stamp(txn.started_at, tz),
        "ended_at": register_stamp(txn.ended_at, tz),
        "receipt_at": register_stamp(txn.receipt_at, tz),
        "outside": bool(txn.outside),
        "training_mode": bool(txn.training_mode),
        "offline": bool(txn.offline),
        "suspended": bool(txn.suspended),
        "gross": to_dollars(txn.gross_cents),
        "net": to_dollars(txn.net_cents),
        "tax": to_dollars(txn.tax_cents),
        "grand_total": to_dollars(txn.grand_total_cents),
        "has_voided_line": bool(txn.has_voided_line),
        "superseded": bool(txn.superseded),
        "superseded_by_id": completion_id,
        "prepay_voided": bool(txn.prepay_voided),
        "loyalty_program": txn.loyalty_program or "",
        "linked_reason": txn.linked_reason or "",
        "linked_transaction_no": txn.linked_transaction_no or "",
        "linked_id": deposit_id,
        "lines": [
            {
                "line_seq": int(line.line_seq or 0),
                "status": line.status or "normal",
                "pos_code": line.pos_code or "",
                "description": line.description or "",
                "entry_method": line.entry_method or "",
                "merchandise_code": line.merchandise_code or "",
                "department_name": departments.get(line.merchandise_code or "", ""),
                "quantity": float(line.quantity or 0.0),
                "amount": to_dollars(line.amount_cents),
                "actual_price": to_dollars(line.actual_price_cents),
                "regular_price": to_dollars(line.regular_price_cents),
                "is_fuel": bool(line.is_fuel),
                "fuel_grade_id": line.fuel_grade_id or "",
                "fuel_position": line.fuel_position or "",
                "gallons": float(line.gallons or 0.0),
                "promotion_id": line.promotion_id or "",
                "promotion_reason": line.promotion_reason or "",
                "promotion": _dollars_or_none(line.promotion_cents),
                "price_override": _dollars_or_none(line.price_override_cents),
                "price_override_reason": line.price_override_reason or "",
            }
            for line in sorted(txn.lines, key=lambda l: int(l.line_seq or 0))
        ],
        "tenders": [
            {
                "code": tender.code or "",
                "sub_code": tender.sub_code or "",
                "amount": to_dollars(tender.amount_cents),
                "is_change": bool(tender.is_change),
                "status": tender.status or "normal",
                "card_brand": tender.card_brand or "",
            }
            for tender in txn.tenders
        ],
    }


def _dollars_or_none(cents: Any) -> float | None:
    return None if cents is None else to_dollars(int(cents))


def department_names(db: Session, store_id: int) -> dict[str, str]:
    """Register department number → the store's department name, for
    every number a department holds."""
    return {
        str(m.merchandise_code): str(m.department.name or "")
        for m in (
            db.query(PosMerchandiseMap)
            .options(selectinload(PosMerchandiseMap.department))
            .filter(PosMerchandiseMap.store_id == store_id)
        )
        if m.department is not None
    }


def list_cashiers(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Every cashier number the register has sent, with the name the
    store gave it ("" until named), how many tickets it rang and the
    last business day it worked — plus any named number with no
    ticket yet. Busiest first."""
    seen = (
        db.query(
            PosTransaction.cashier_id,
            func.count(PosTransaction.id),
            func.max(PosTransaction.business_date),
        )
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.cashier_id != "",
        )
        .group_by(PosTransaction.cashier_id)
        .all()
    )
    names = {
        str(c.cashier_id): str(c.name or "")
        for c in db.query(PosCashier).filter(PosCashier.store_id == store_id)
    }
    rows: dict[str, dict[str, Any]] = {
        str(cid): {
            "cashier_id": str(cid),
            "name": names.get(str(cid), ""),
            "ticket_count": int(count or 0),
            "last_seen": last.isoformat() if last is not None else None,
        }
        for cid, count, last in seen
    }
    for cid, name in names.items():
        rows.setdefault(cid, {
            "cashier_id": cid, "name": name,
            "ticket_count": 0, "last_seen": None,
        })
    return sorted(
        rows.values(),
        key=lambda r: (-int(r["ticket_count"]), str(r["cashier_id"])),
    )


def set_cashier_names(
    db: Session, store_id: int, names: dict[str, str],
) -> int:
    """Name cashier numbers; a blank name forgets one. Returns how many
    rows changed. Caller commits (and audits)."""
    existing = {
        str(c.cashier_id): c
        for c in db.query(PosCashier).filter(PosCashier.store_id == store_id)
    }
    changed = 0
    for raw_id, raw_name in names.items():
        cid = raw_id.strip()[:20]
        name = " ".join(raw_name.split())[:CASHIER_NAME_MAX]
        if not cid:
            continue
        row = existing.get(cid)
        if not name:
            if row is not None:
                db.delete(row)
                changed += 1
            continue
        if row is None:
            db.add(PosCashier(store_id=store_id, cashier_id=cid, name=name))
            changed += 1
        elif row.name != name:
            row.name = name
            changed += 1
    db.flush()
    return changed


__all__ = [
    "CASHIER_NAME_MAX", "KINDS", "KIND_NO_SALE", "MAX_PER_PAGE",
    "MAX_RANGE_DAYS", "TransactionQueryError", "cashier_names",
    "counts_toward_sales", "department_names",
    "list_cashiers", "list_transactions", "register_stamp",
    "set_cashier_names", "store_timezone", "transaction_detail",
]
