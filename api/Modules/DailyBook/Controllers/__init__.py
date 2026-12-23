"""DailyBook module — Controllers (FastAPI router).

Mounts at ``/api/v2/daily/*``. Owns the JSON surface for the
daily cash-ledger and its line-items — the React SPA at
``/app/daily/*`` consumes these endpoints.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.StoreScope import authorize_store_id
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.DailyBook.Models import DailyLineItem
from api.Modules.DailyBook.Repositories import find_report_by_date, list_line_items
from api.Modules.DailyBook.Requests import (
    DailyReportResponse,
    DailyReportRow,
    DailyReportUpdateRequest,
    LineItemCreateRequest,
    LineItemListResponse,
    LineItemRow,
    LineItemUpdateRequest,
    MTBreakdownResponse,
    MTBreakdownRowResponse,
    MTBreakdownWriteRequest,
    MTServiceRow,
    OpenSettlementListResponse,
    OpenSettlementRow,
    PeriodSummaryResponse,
    SettlementReturnRow,
    TransferCompanyTotalsResponse,
    TransfersSummaryResponse,
)
from api.Modules.DailyBook.Services import (
    DailyReportLockedError,
    DailyReportSummary,
    LINE_ITEM_KINDS,
    LineItemValidationError,
    MTBreakdown,
    MTRowError,
    MTWriteRow,
    SETTLEMENT_PAIRS,
    ServiceRow,
    add_line_item,
    delete_line_item,
    field_for_kind,
    is_daily_report_locked,
    locked_report_dates,
    is_known_kind,
    list_open_settlements,
    lock_report,
    parse_amount,
    parse_at_time,
    read_mt_breakdown,
    recompute_line_items_total,
    replace_mt_breakdown,
    settled_cents,
    summarize_period,
    summarize_report,
    summarize_transfers_for_day,
    unlock_report,
    update_daily_report,
    update_line_item,
)
from typing import Any


router = APIRouter()


def _to_row(s: DailyReportSummary) -> DailyReportRow:
    return DailyReportRow(
        id=s.id, store_id=s.store_id, report_date=s.report_date,
        taxable_sales=s.taxable_sales,
        non_taxable=s.non_taxable, sales_tax=s.sales_tax,
        bill_payment_charge=s.bill_payment_charge,
        phone_recargas=s.phone_recargas, boost_mobile=s.boost_mobile,
        money_transfer=s.money_transfer, money_order=s.money_order,
        money_order_fees=s.money_order_fees,
        check_cashing_fees=s.check_cashing_fees,
        return_check_hold_fees=s.return_check_hold_fees,
        forward_balance=s.forward_balance,
        forward_balance_carry=s.forward_balance_carry,
        forward_balance_overridden=s.forward_balance_overridden,
        forward_balance_auto=s.forward_balance_auto,
        from_bank=s.from_bank,
        rebates_commissions=s.rebates_commissions,
        return_check_paid_back=s.return_check_paid_back,
        other_cash_in=s.other_cash_in,
        cash_deposit=s.cash_deposit, safe_balance=s.safe_balance,
        payroll_expense=s.payroll_expense,
        payroll_check=s.payroll_check,
        cash_purchases=s.cash_purchases, cash_expense=s.cash_expense,
        check_purchases=s.check_purchases, check_expense=s.check_expense,
        outside_cash_drops=s.outside_cash_drops,
        checks_deposit=s.checks_deposit,
        other_cash_out=s.other_cash_out,
        checks_held=s.checks_held,
        held_checks_deposited=s.held_checks_deposited,
        over_short=s.over_short,
        over_short_counted=s.over_short_counted, counted_with=s.counted_with,
        over_short_brought=s.over_short_brought,
        locked=s.locked, notes=s.notes, locked_at=s.locked_at,
        total_receipts=s.total_receipts,
        total_disbursements=s.total_disbursements, net=s.net,
    )


@router.get(
    "/{store_id}/period", response_model=PeriodSummaryResponse,
)
def period_route(
    store_id: int = Path(..., ge=1),
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PeriodSummaryResponse:
    require_permission(claims, "daily_book", "read")
    authorize_store_id(db, claims, store_id)
    d_from = parse_iso_day(from_, field="from")
    d_to = parse_iso_day(to, field="to")
    if d_from > d_to:
        d_from, d_to = d_to, d_from
    page = summarize_period(db, [store_id], d_from, d_to)
    return PeriodSummaryResponse(
        rows=[_to_row(r) for r in page.rows],
        total_receipts=page.total_receipts,
        total_disbursements=page.total_disbursements,
        net=page.net,
        days_logged=page.days_logged,
    )


@router.get(
    "/{store_id}/{report_date}",
    response_model=DailyReportResponse,
)
def daily_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DailyReportResponse:
    require_permission(claims, "daily_book", "read")
    authorize_store_id(db, claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    summary = summarize_report(db, store_id, d)
    if summary is None:
        raise HTTPException(
            status_code=404,
            detail="No daily report logged for this date",
        )
    return DailyReportResponse(report=_to_row(summary))


@router.put(
    "/{store_id}/{report_date}",
    response_model=DailyReportResponse,
)
def update_daily_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    body: DailyReportUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DailyReportResponse:
    """Save the editable totals for one daily report.

    JWT-authed. The principal's `store_id` claim must match the
    URL `store_id` — cross-store writes return 403 to keep
    tenancy boundaries opaque (the endpoint isn't an enumeration
    oracle for other stores' report dates).

    Locked reports return 403 with a clear "unlock first"
    message — same UX as the legacy template's locked-banner.

    Auto-creates the row when the date is new.

    Line-item-derived fields (drops, check deposits, MT
    company breakdowns) are NOT writable here — they're driven
    by their own tables and migrate in follow-up PRs.
    """
    require_permission(claims, "daily_book", "update")
    d = parse_iso_day(report_date, field="report_date")

    _require_store_match(claims, store_id)

    # Drop the `notes` field; everything else is the float subset
    # that update_daily_report writes via setattr — only fields
    # the caller actually included land on the row.
    payload = body.model_dump(exclude_unset=True)
    notes = payload.pop("notes", "")
    # `forward_balance_override` is pulled out BEFORE the None-drop
    # below: null is meaningful here (release the pin, go back to the
    # carry) and would otherwise be silently discarded (M-1).
    has_override = "forward_balance_override" in payload
    override_value = payload.pop("forward_balance_override", None)
    fields = {k: float(v) for k, v in payload.items() if v is not None}
    if has_override:
        fields["forward_balance_override"] = (
            None if override_value is None else float(override_value)
        )

    try:
        update_daily_report(
            db,
            store_id=int(store_id),
            report_date=d,
            fields=fields,
            notes=notes,
        )
    except DailyReportLockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    if fields or notes:
        # Summary lists the keys the operator touched (not the
        # values — over_short and total_disbursements are sensitive
        # so we audit the intent, not the numbers).  `notes`
        # appears as a separate flag because it doesn't ride
        # `fields`.
        changed = list(fields.keys())
        if notes:
            changed.append("notes")
        _audit_daily_action(
            db, claims, "update_daily_report",
            target_type="daily_report",
            target_id=f"{store_id}:{d.isoformat()}",
            target_label=f"Daily {d.isoformat()}",
            summary=f"changed: {', '.join(sorted(changed))}",
        )
    db.commit()

    summary = summarize_report(db, int(store_id), d)
    if summary is None:
        # Should never happen — update_daily_report ensured the
        # row exists. Defensive: surface as 500 rather than
        # confusing the client with a phantom 404.
        raise HTTPException(
            status_code=500,
            detail="Daily report disappeared after save",
        )
    return DailyReportResponse(report=_to_row(summary))


def _audit_daily_lock_action(db, claims, action, report):
    """Operator-audit helper for daily-report lock / unlock actions.
    Mirrors the legacy `record_op_audit('lock'/'unlock',
    'daily_report', ...)` calls that the Flask form-POST handlers
    used to make. With those handlers gone (PR #403), the audit row
    needs to land on this side or it silently disappears from the
    operator audit log."""
    _audit_daily_action(
        db, claims, action,
        target_type="daily_report",
        target_id=str(report.id),
        target_label=(
            f"Daily {report.report_date.isoformat()}"
            if getattr(report, "report_date", None) else ""
        ),
        summary="",
    )


def _audit_daily_action(
    db, claims, action: str,
    *,
    target_type: str,
    target_id: str,
    target_label: str,
    summary: str,
) -> None:
    """Generic operator-audit emitter for daily-book mutations.

    CLAUDE.md invariant #7 — every mutating endpoint records an
    audit row.  This helper covers the field edit (`update_daily`),
    the cash-ledger line-item CRUD, and the per-company MT
    breakdown replace, all of which were silently mutating state
    before this helper landed (the lock/unlock pair was the only
    pre-existing audit emitter on the daily-book surface).

    Goes through ``audit_operator`` so a superadmin acting as the
    store ("Sign in as") is named on the row."""
    audit_operator(
        db, claims,
        target_type=target_type,
        target_id=target_id,
        target_label=target_label,
        action=action,
        summary=summary,
    )


@router.post(
    "/{store_id}/{report_date}/lock",
    response_model=DailyReportResponse,
)
def lock_daily_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DailyReportResponse:
    """Mark a daily report as locked. Auto-creates the row when
    missing so a cashier can lock an empty day on purpose.
    Idempotent — already-locked reports keep their original
    locked_at/locked_by. Cross-store / superadmin → 403.

    Writes an OperatorAuditLog row (`action='lock',
    target_type='daily_report'`) on a state transition (was-not-
    locked → locked). Already-locked re-lock attempts are no-ops
    and don't append a second audit row, matching the legacy
    contract.

    Needs Edit on the daily book AND the ``day_lock`` switch, so a
    store admin can let employees edit a day without letting them
    lock or unlock it."""
    require_permission(claims, "daily_book", "update")
    require_permission(claims, "day_lock", "update")
    d = parse_iso_day(report_date, field="report_date")
    _require_store_match(claims, store_id)
    # Snapshot the prior lock state — the audit row only fires on
    # a state transition (matches the legacy /daily/<ds>/lock
    # `was_locked` guard).
    existing = find_report_by_date(db, int(store_id), d)
    was_locked = bool(existing and existing.locked_at)
    user_id = int(claims["sub"])
    rpt = lock_report(db, int(store_id), d, locked_by_user_id=user_id)
    just_locked = not was_locked
    if just_locked:
        _audit_daily_lock_action(db, claims, "lock", rpt)
    db.commit()

    # Owner digest — fired only on a was-not-locked → locked
    # state transition so re-clicking the lock button doesn't spam
    # the inbox. Delivery failures are caught + logged inside the
    # Service; we never roll back the lock on email errors.
    #
    # Deferred to the job queue (D5) so the SMTP fan-out (N
    # recipients × ~500ms each) doesn't block the lock route's
    # response. In sync mode (the default), ``enqueue`` is a
    # direct call — same behavior as before. In queued mode the
    # worker picks up the job and the route returns immediately.
    if just_locked:
        try:
            from api.Core.Jobs import enqueue
            from api.Modules.Notifications.Services.locked_day_digest import (
                send_locked_day_digest,
            )
            enqueue(send_locked_day_digest, rpt.id)
        except Exception:
            import logging
            logging.getLogger(__name__).exception(
                "locked-day digest fan-out failed for report_id=%s",
                rpt.id,
            )

    summary = summarize_report(db, int(store_id), d)
    if summary is None:
        raise HTTPException(status_code=500, detail="Lock failed")
    return DailyReportResponse(report=_to_row(summary))


@router.post(
    "/{store_id}/{report_date}/unlock",
    response_model=DailyReportResponse,
)
def unlock_daily_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DailyReportResponse:
    """Clear the lock on a daily report. Cross-store /
    superadmin → 403. Returns 404 if the date never had a report
    at all (nothing to unlock).

    Writes an OperatorAuditLog row (`action='unlock'`) on a state
    transition (was-locked → not-locked). Already-unlocked report
    is a no-op + no second audit row. Same two permissions as
    lock."""
    require_permission(claims, "daily_book", "update")
    require_permission(claims, "day_lock", "update")
    d = parse_iso_day(report_date, field="report_date")
    _require_store_match(claims, store_id)
    existing = find_report_by_date(db, int(store_id), d)
    was_locked = bool(existing and existing.locked_at)
    result = unlock_report(db, int(store_id), d)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="No daily report logged for this date",
        )
    if was_locked:
        _audit_daily_lock_action(db, claims, "unlock", result)
    db.commit()
    summary = summarize_report(db, int(store_id), d)
    if summary is None:
        raise HTTPException(status_code=500, detail="Unlock failed")
    return DailyReportResponse(report=_to_row(summary))


# ── Line items ─────────────────────────────────────────────


def _line_item_row(
    item: DailyLineItem, *, settled_cents_: int = 0,
) -> LineItemRow:
    return LineItemRow(
        id=item.id,
        kind=item.kind,
        at_time=item.at_time.strftime("%H:%M") if item.at_time else "",
        amount=float(item.amount or 0),
        note=item.note or "",
        return_check_id=item.return_check_id,
        expects_settlement=bool(item.expects_settlement),
        settle_by=item.settle_by,
        settled=settled_cents_ / 100.0,
        settles_item_id=item.settles_item_id,
    )


def _line_item_row_with_settled(
    db: Session, item: DailyLineItem,
) -> LineItemRow:
    item_id = int(item.id)
    done = settled_cents(db, int(item.store_id), [item_id]).get(item_id, 0)
    return _line_item_row(item, settled_cents_=done)


def _match_bank_to_line(
    db: Session, line: DailyLineItem, claims: dict[str, Any],
) -> None:
    """Store with bank matching on: link a waiting bank transaction
    that is surely this entry (BankSync INVARIANTS.md "Matching"), or
    send back to Reconcile the one a bank rule already put on the
    Monthly P&L ("A rule asks first")."""
    from api.Modules.BankSync.Services import reconcile
    if not reconcile.matching_enabled(db, int(line.store_id)):
        return
    if reconcile.match_new_line(db, line) is not None:
        return
    asked = reconcile.ask_again(db, line)
    if asked is not None:
        _audit_daily_action(
            db, claims, "bank_row_asks_again",
            target_type="bank_transaction", target_id=str(asked.id),
            target_label=(asked.description or "")[:160],
            summary=f"typed entry={line.id} may be the same money",
        )


def _bank_rows_waiting(
    db: Session, store_id: int, kind: str, cents: int,
) -> set[int]:
    """The bank rows a typed check of this amount holds back (BankSync
    INVARIANTS.md "A rule asks first"). Ask BEFORE the check goes."""
    from api.Modules.BankSync.Services import engine, reconcile
    if kind not in reconcile._pl_line_kinds():
        return set()
    return engine.rows_held(db, store_id, -cents)


def _let_bank_rows_go(
    db: Session, store_id: int, held: set[int], claims: dict[str, Any],
) -> None:
    """The check is gone, or is another amount now: the row it held
    back goes where its rule says at once, so the payment is not
    missing from the P&L until the next sync."""
    from api.Modules.BankSync.Services import engine
    for row in engine.release_rows(db, store_id, held):
        _audit_daily_action(
            db, claims, "bank_rule_goes_on",
            target_type="bank_transaction", target_id=str(row.id),
            target_label=(row.description or "")[:160],
            summary=f"category={row.category_slug}",
        )


def _refuse_locked_day(db: Session, store_id: int, d: date) -> None:
    """The lock is the kill-switch for EVERY line-item write
    (INVARIANTS.md "Lock rules") — create and delete included."""
    if is_daily_report_locked(db, store_id, d):
        raise HTTPException(
            status_code=403,
            detail="Daily report is locked — unlock it before editing.",
        )


def _require_store_match(claims: dict[str, Any], store_id: int) -> None:
    """Reject when the JWT's store_id claim doesn't match the URL.
    Cross-store + superadmin both → 403 with the same opaque
    message — never leak which case tripped."""
    claim_store = claims.get("store_id")
    if claim_store is None or int(claim_store) != int(store_id):
        raise HTTPException(
            status_code=403,
            detail=(
                "JWT does not authorize edits to this store's "
                "daily book."
            ),
        )


@router.get(
    "/{store_id}/{report_date}/line-items",
    response_model=LineItemListResponse,
)
def line_items_list_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    kind: str = Query(
        "",
        description=(
            "Optional kind filter (cash_purchase, drop, etc.). "
            "Empty returns every kind for the day."
        ),
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LineItemListResponse:
    """Read-side endpoint for the daily book's line-item table.
    Auth + tenancy gate is the same as the rest of the daily-
    book write-side endpoints."""
    require_permission(claims, "daily_book", "read")
    _require_store_match(claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    if kind and not is_known_kind(kind):
        raise HTTPException(
            status_code=422, detail=f"Unknown kind: {kind!r}",
        )
    rows = list_line_items(
        db, int(store_id), d,
        kinds=[kind] if kind else None,
    )
    # How much came back, for every entry that could have been lent
    # or borrowed — a closed one still shows what it got back.
    done = settled_cents(
        db, int(store_id),
        [int(r.id) for r in rows if str(r.kind) in SETTLEMENT_PAIRS],
    )
    items = [
        _line_item_row(r, settled_cents_=done.get(int(r.id), 0))
        for r in rows
    ]
    # Which entries the bank has confirmed (BankSync INVARIANTS.md
    # "Matching"); only for a store with matching switched on.
    from api.Modules.BankSync.Services import reconcile
    if reconcile.matching_enabled(db, int(store_id)):
        marks = reconcile.line_bank_marks(
            db, int(store_id), [int(r.id) for r in rows],
        )
        for item in items:
            mark = marks.get(int(item.id))
            if mark:
                item.in_bank, item.bank_date = mark
    return LineItemListResponse(items=items)


@router.post(
    "/{store_id}/{report_date}/line-items",
    response_model=LineItemRow,
    status_code=201,
)
def line_items_create_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    body: LineItemCreateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LineItemRow:
    """Insert one line item under (store_id, report_date, kind).
    Server validates kind, time format, and positive amount via
    the same parsers the legacy form uses (`parse_at_time`,
    `parse_amount`) so error messages match for cutover parity.

    After the insert, the matching DailyReport field is
    re-derived from the kind's running total so the daily P&L
    stays consistent without an explicit re-save.
    """
    require_permission(claims, "daily_book", "create")
    _require_store_match(claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    user_id = int(claims["sub"])

    if not is_known_kind(body.kind):
        raise HTTPException(
            status_code=422,
            detail=f"Unknown line-item kind: {body.kind!r}",
        )
    # Return-check paybacks come exclusively from the Return Checks
    # page (POST /return-checks/<id>/payment, which calls the
    # Service directly). Blocking the manual API path here keeps the
    # daily book in sync with that single source of truth and matches
    # the read-only UI the cashier sees in the SPA.
    if body.kind == "return_payback":
        raise HTTPException(
            status_code=403,
            detail=(
                "Log return-check paybacks via Books → Return Checks "
                "(Add Payment). The daily-book line auto-populates."
            ),
        )
    _refuse_locked_day(db, int(store_id), d)
    try:
        at = parse_at_time(body.at_time) if body.at_time.strip() else None
        amt = parse_amount(str(body.amount))
        row = add_line_item(
            db,
            store_id=int(store_id),
            report_date=d,
            kind=body.kind,
            at_time=at,
            amount=amt,
            note=body.note,
            created_by=user_id,
            allowed_kinds=LINE_ITEM_KINDS.keys(),
            expects_settlement=body.expects_settlement,
            settle_by=body.settle_by,
            settles_item_id=body.settles_item_id,
        )
        # Re-derive the DailyReport's matching field so the daily
        # P&L stays in sync without a separate save round-trip.
        target_field = field_for_kind(body.kind)
        if target_field:
            recompute_line_items_total(
                db, int(store_id), d,
                kind=body.kind, daily_report_field=target_field,
            )
    except LineItemValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    # A bank transaction that was waiting for this entry is matched
    # to it now (moves no money).
    _match_bank_to_line(db, row, claims)
    # Each cash-ledger entry the cashier logs (cash in, cash out,
    # drop, bank deposit, …) is financially material — "who logged
    # this $500 drop at 2pm?" should be answerable from the audit
    # feed, not just the line-item row's `created_by` field.
    _audit_daily_action(
        db, claims, "create_line_item",
        target_type="daily_line_item",
        target_id=str(row.id),
        target_label=f"{body.kind} on {d.isoformat()}",
        summary=(
            f"kind={body.kind} amount=${float(amt):,.2f} "
            f"at={at.isoformat() if at else ''}"
            + (" expects_settlement" if row.expects_settlement else "")
            + (
                f" settles=#{body.settles_item_id}"
                if body.settles_item_id is not None else ""
            )
        ),
    )
    db.commit()
    return _line_item_row(row)


@router.patch(
    "/{store_id}/line-items/{item_id}",
    response_model=LineItemRow,
)
def line_items_update_route(
    store_id: int = Path(..., ge=1),
    item_id: int = Path(..., ge=1),
    body: LineItemUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> LineItemRow:
    """Patch one line item in place.  Same scope + lock + return-
    check-link rules as create / delete:
      - Cross-store edits return 403.
      - Locked daily reports return 403 with "unlock first".
      - Rows linked to a ReturnCheck return 409 ("edit it from
        Books → Return Checks").

    The DailyReport's roll-up total is recomputed after a
    successful patch so the parent field stays accurate.  Every
    patch writes an operator-audit row.
    """
    require_permission(claims, "daily_book", "update")
    _require_store_match(claims, store_id)
    item = (
        db.query(DailyLineItem)
          .filter_by(id=item_id, store_id=int(store_id))
          .first()
    )
    if item is None:
        # Same opaque 404 for missing IDs and cross-tenant probes.
        raise HTTPException(status_code=404, detail="Line item not found")

    fields = body.model_dump(exclude_unset=True)
    # A locked day is view only (owner's rule, 2026-10-13): every
    # edit is refused, closing a lent / borrowed entry or moving its
    # settle-by date included. Match the update_daily_report path's
    # 403 + "unlock first" UX. INVARIANTS.md "Lock rules".
    _refuse_locked_day(db, int(store_id), item.report_date)
    # Closing an entry or moving its date touches only the open list,
    # never a number on the day, so it skips the roll-up below.
    tracking_only = (
        bool(fields)
        and set(fields) <= {"expects_settlement", "settle_by"}
        and fields.get("expects_settlement", False) is False
    )
    parsed_time = None
    # Time is OPTIONAL. The SPA's inline-edit always sends `at_time`
    # (even when the row has no time), so a blank value must mean
    # "leave the time as-is" — NOT an error. Only a non-blank value is
    # parsed. Mirrors the create route's `if body.at_time.strip()`
    # guard; without this, editing a timeless row 422'd with "Enter a
    # valid time (HH:MM)."
    if "at_time" in fields and (fields["at_time"] or "").strip():
        try:
            parsed_time = parse_at_time(fields["at_time"])
        except LineItemValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    amount = fields.get("amount")
    if amount is not None and amount <= 0:
        raise HTTPException(
            status_code=422,
            detail="Amount must be greater than zero.",
        )

    original_amount = float(item.amount or 0)
    original_cents = int(item.amount_cents or 0)
    held = (
        _bank_rows_waiting(db, int(store_id), str(item.kind), original_cents)
        if amount is not None else set()
    )
    original_marked = bool(item.expects_settlement)
    settle_kwargs: dict[str, Any] = {}
    if "expects_settlement" in fields:
        settle_kwargs["expects_settlement"] = fields["expects_settlement"]
    if "settle_by" in fields:
        settle_kwargs["settle_by"] = fields["settle_by"]
    try:
        update_line_item(
            db, item,
            at_time=parsed_time,
            amount=amount,
            note=fields.get("note"),
            **settle_kwargs,
        )
    except LineItemValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    # Recompute parent roll-up so the DailyReport stays in sync.
    # A tracking-only change moves no money, so there is nothing to
    # roll up.
    target_field = field_for_kind(item.kind)
    if target_field and not tracking_only:
        recompute_line_items_total(
            db, int(store_id), item.report_date,
            kind=item.kind, daily_report_field=target_field,
        )
    # A new amount no longer says what the bank said: the match goes
    # and the entry is looked up afresh.
    if float(item.amount or 0) != original_amount:
        from api.Modules.BankSync.Services import reconcile
        reconcile.drop_matches_for_line(db, int(item.id))
        _match_bank_to_line(db, item, claims)
        _let_bank_rows_go(db, int(store_id), held, claims)

    # Audit row — same shape as delete (kind + amount delta).
    new_amount = float(item.amount or 0)
    _audit_daily_action(
        db, claims, "update_line_item",
        target_type="daily_line_item",
        target_id=str(item_id),
        target_label=f"{item.kind} on {item.report_date.isoformat()}",
        summary=(
            f"kind={item.kind} amount=${original_amount:,.2f}"
            f"→${new_amount:,.2f}"
            + (
                f" expects_settlement={original_marked}"
                f"→{bool(item.expects_settlement)}"
                if original_marked != bool(item.expects_settlement) else ""
            )
        ),
    )
    db.commit()

    return _line_item_row_with_settled(db, item)


@router.delete(
    "/{store_id}/line-items/{item_id}",
    status_code=204,
)
def line_items_delete_route(
    store_id: int = Path(..., ge=1),
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    """Delete one line item. The Service rejects deletes for rows
    linked to a ReturnCheck (see DailyLineItem.return_check_id) —
    those mirror Return-Checks-side state and must be removed
    from there. We also re-derive the DailyReport field after
    the delete so the daily P&L stays accurate."""
    require_permission(claims, "daily_book", "delete")
    _require_store_match(claims, store_id)
    item = (
        db.query(DailyLineItem)
          .filter_by(id=item_id, store_id=int(store_id))
          .first()
    )
    if item is None:
        # Same opaque 404 for missing IDs and cross-tenant probes.
        raise HTTPException(status_code=404, detail="Line item not found")

    report_date = item.report_date
    _refuse_locked_day(db, int(store_id), report_date)
    kind = item.kind
    deleted_amount = float(getattr(item, "amount", 0) or 0)
    deleted_cents = int(item.amount_cents or 0)
    held = _bank_rows_waiting(db, int(store_id), str(kind), deleted_cents)
    try:
        delete_line_item(db, item)
    except LineItemValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    # The bank transaction it was matched to goes back to "not on
    # the books" so it is not forgotten.
    from api.Modules.BankSync.Services import reconcile
    reconcile.drop_matches_for_line(db, int(item_id))
    _let_bank_rows_go(db, int(store_id), held, claims)
    target_field = field_for_kind(kind)
    if target_field:
        recompute_line_items_total(
            db, int(store_id), report_date,
            kind=kind, daily_report_field=target_field,
        )
    # Deletions are the cash-ledger entries most worth auditing —
    # "where did that $500 drop go?" should land on a deletion
    # row, not silence.
    _audit_daily_action(
        db, claims, "delete_line_item",
        target_type="daily_line_item",
        target_id=str(item_id),
        target_label=f"{kind} on {report_date.isoformat()}",
        summary=f"kind={kind} amount=${deleted_amount:,.2f}",
    )
    db.commit()


@router.get(
    "/{store_id}/settlements/open",
    response_model=OpenSettlementListResponse,
)
def open_settlements_route(
    store_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OpenSettlementListResponse:
    """Every Other cash out lent out, Other cash in borrowed and
    Checks held entry that still has money outstanding, across all
    days — the daily book's "Owed to us" / "We owe" / "Checks on
    hand" tiles. See Services/settlements.py."""
    require_permission(claims, "daily_book", "read")
    _require_store_match(claims, store_id)
    open_items = list_open_settlements(db, int(store_id))
    locked = locked_report_dates(
        db, int(store_id), [o.item.report_date for o in open_items],
    )
    return OpenSettlementListResponse(items=[
        OpenSettlementRow(
            id=o.item.id,
            kind=o.item.kind,
            report_date=o.item.report_date,
            amount=float(o.item.amount or 0),
            note=o.item.note or "",
            settle_by=o.item.settle_by,
            settled=o.settled_cents / 100.0,
            outstanding=o.outstanding_cents / 100.0,
            returns=[
                SettlementReturnRow(
                    id=r.id, report_date=r.report_date,
                    amount=float(r.amount or 0),
                )
                for r in o.settlements
            ],
            day_locked=o.item.report_date in locked,
        )
        for o in open_items
    ])


# ── Money-transfer auto-fill ──────────────────────────────────


@router.get(
    "/{store_id}/{report_date}/transfers-summary",
    response_model=TransfersSummaryResponse,
)
def transfers_summary_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TransfersSummaryResponse:
    """Auto-fill summary for the Daily Book's Money Transfers tab.

    Aggregates active (non-cancelled) `transfer` rows for the day
    by company. Cashiers see this as a read-only "Auto" table on
    the Money Transfers panel; the grand total is what the daily
    book's `money_transfer` receipt line should reflect when the
    operator hasn't manually overridden it.

    Cross-store + superadmin → 403 with the same opaque message as
    the rest of the daily-book write surface.
    """
    require_permission(claims, "daily_book", "read")
    _require_store_match(claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    summary = summarize_transfers_for_day(db, int(store_id), d)
    return TransfersSummaryResponse(
        companies=summary.companies,
        by_company=[
            TransferCompanyTotalsResponse(
                company=row.company,
                count=row.count,
                amount=row.amount,
                fees=row.fees,
                federal_tax=row.federal_tax,
                commission=row.commission,
                debit_card=row.debit_card,
                payouts=row.payouts,
                payout_count=row.payout_count,
                total=row.total,
            )
            for row in summary.by_company
        ],
        grand_total=summary.grand_total,
    )


# ── Editable per-company MT breakdown ────────────────────────


def _mt_breakdown_response(breakdown: MTBreakdown) -> MTBreakdownResponse:
    return MTBreakdownResponse(
        rows=[
            MTBreakdownRowResponse(
                company=row.company,
                saved_amount=row.saved_amount,
                saved_fees=row.saved_fees,
                saved_federal_tax=row.saved_federal_tax,
                saved_commission=row.saved_commission,
                saved_total=row.saved_total,
                auto_amount=row.auto_amount,
                auto_fees=row.auto_fees,
                auto_federal_tax=row.auto_federal_tax,
                auto_commission=row.auto_commission,
                auto_count=row.auto_count,
                auto_total=row.auto_total,
                saved_debit_card=row.saved_debit_card,
                saved_payouts=row.saved_payouts,
                auto_debit_card=row.auto_debit_card,
                auto_payouts=row.auto_payouts,
                auto_payout_count=row.auto_payout_count,
            )
            for row in breakdown.rows
        ],
        services=[
            MTServiceRow(company=svc.company, service=svc.service,  # type: ignore[arg-type]
                         amount=svc.amount, fees=svc.fees, count=svc.count)
            for svc in breakdown.services
        ],
        saved_total=breakdown.saved_total,
        auto_total=breakdown.auto_total,
        money_order_companies=breakdown.money_order_companies,
        service_companies=breakdown.service_companies,
    )


@router.get(
    "/{store_id}/{report_date}/mt-breakdown",
    response_model=MTBreakdownResponse,
)
def mt_breakdown_get_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MTBreakdownResponse:
    """Read the per-company Money Transfer breakdown for a day.

    Each row carries both `saved_*` values (from
    `MoneyTransferSummary` — the operator's last entry, if any)
    and `auto_*` values (from the employee transfer log). The
    React editor pre-fills inputs from saved-when-present and
    auto-otherwise, so a fresh day picks up the log automatically
    and overridden days keep the operator's edits.
    """
    require_permission(claims, "daily_book", "read")
    _require_store_match(claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    breakdown = read_mt_breakdown(db, int(store_id), d)
    return _mt_breakdown_response(breakdown)


@router.put(
    "/{store_id}/{report_date}/mt-breakdown",
    response_model=MTBreakdownResponse,
)
def mt_breakdown_put_route(
    store_id: int = Path(..., ge=1),
    report_date: str = Path(...),
    body: MTBreakdownWriteRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MTBreakdownResponse:
    """Bulk-replace the per-company breakdown for one day.

    Every row in `body.rows` becomes a `MoneyTransferSummary`
    insert (zero-only rows are skipped to keep the table from
    bloating with empty companies). After the replace, the daily
    report's `money_transfer` field is updated to the new grand
    total so the receipts tab + total_receipts stay consistent in
    one transaction.

    Locked-day returns 403 — same UX as the rest of the daily-book
    write surface.
    """
    require_permission(claims, "daily_book", "update")
    _require_store_match(claims, store_id)
    d = parse_iso_day(report_date, field="report_date")
    try:
        replace_mt_breakdown(
            db,
            store_id=int(store_id),
            report_date=d,
            rows=[
                MTWriteRow(
                    company=r.company,
                    amount=r.amount,
                    fees=r.fees,
                    federal_tax=r.federal_tax,
                    commission=r.commission,
                    debit_card=r.debit_card,
                    payouts=r.payouts,
                )
                for r in body.rows
            ],
            services=None if body.services is None else [
                ServiceRow(company=svc.company, service=svc.service,
                           amount=svc.amount, fees=svc.fees, count=svc.count)
                for svc in body.services
            ],
        )
    except DailyReportLockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except MTRowError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    # Money-transfer breakdown is the receipts attribution table —
    # changing it changes the daily P&L's company allocation.
    # Summary lists the companies whose rows were submitted (zero-
    # amount rows are filtered by the Service so they don't bloat
    # the audit row either).
    company_list = sorted({
        (r.company or "").strip() for r in body.rows
        if (r.amount or 0) or (r.fees or 0)
           or (r.federal_tax or 0) or (r.commission or 0)
           or (r.debit_card or 0) or (r.payouts or 0)
    })
    summary = (
        f"companies={','.join(company_list)}" if company_list else "cleared"
    )
    if body.services is not None:
        service_list = sorted({
            f"{(svc.company or '').strip()}:{svc.service}"
            for svc in body.services if (svc.amount or 0) or (svc.fees or 0)
        })
        summary += (
            f"; services={','.join(service_list)}" if service_list
            else "; services cleared"
        )
    _audit_daily_action(
        db, claims, "replace_mt_breakdown",
        target_type="mt_breakdown",
        target_id=f"{store_id}:{d.isoformat()}",
        target_label=f"MT breakdown {d.isoformat()}",
        summary=summary,
    )
    db.commit()

    # Re-read so the response carries the fresh saved + auto view.
    breakdown = read_mt_breakdown(db, int(store_id), d)
    return _mt_breakdown_response(breakdown)
