"""Batches module — Controllers (FastAPI router).

Mounts at ``/api/v2/batches/*``. Lists ACH batches for the
caller's store with precomputed transfers_total + variance, plus
the per-batch create / edit / link-transfers endpoints the SPA
batches page uses.
"""

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.Pagination import PaginationParams
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import require_permission, resolve_store_scope
from api.Modules.Batches.Models import ACHBatch, Transfer
from api.Modules.Batches.Requests import (
    BatchLinkedTransferRow,
    BatchListResponse,
    BatchPull,
    BatchResponse,
    BatchRow,
    BatchTransfersResponse,
    BatchWriteRequest,
)
from api.Modules.Batches.Services import (
    BatchNotFoundError,
    BatchValidationError,
    BatchWriteInput,
    create_batch,
    find_batch,
    list_store_batches,
    page_store_batches,
    summarize_batch,
    update_batch,
)
from api.Modules.Batches.Services.ach_auto import parse_days
from api.Modules.Batches.Services.batches import BatchSummary
from api.Core.Money import to_cents, to_dollars
from typing import Any


router = APIRouter()


def _row(s: BatchSummary) -> BatchRow:
    b = s.batch
    return BatchRow(
        id=b.id,
        ach_date=b.ach_date.isoformat() if b.ach_date else "",
        company=b.company or "",
        batch_ref=b.batch_ref or "",
        ach_amount=float(b.ach_amount or 0),
        status=b.status or "Pending",
        reconciled=bool(b.reconciled),
        transfer_dates=b.transfer_dates or "",
        notes=b.notes or "",
        transfers_total=s.transfers_total,
        variance=s.variance,
        transfer_count=s.transfer_count,
        expected_ach=s.expected_ach,
        card_credit=to_dollars(s.credit.card_cents),
        payout_credit=to_dollars(s.credit.payout_cents),
        card_credit_from=s.credit.credit_from,
        card_credit_next=to_dollars(s.credit.card_next_cents),
        payout_credit_next=to_dollars(s.credit.payout_next_cents),
        card_credit_next_to=s.credit.next_to,
        auto=s.pull is not None,
        ach_state=s.pull.state if s.pull is not None else "",
        pull=BatchPull(
            schedule_id=s.schedule_id,
            scheduled_on=s.pull.scheduled_on.isoformat(),
            days=[d.isoformat() for d in parse_days(s.pull.covered_days)],
        ) if s.pull is not None and s.schedule_id is not None else None,
    )


@router.get("", response_model=BatchListResponse)
def list_route(
    sort: str = Query(
        "",
        description=(
            "Column slug to sort by (ach_date, company, batch_ref, "
            "ach_amount, status). Empty falls back to "
            "ach_date desc."
        ),
    ),
    direction: str = Query(
        "desc", pattern="^(asc|desc)$",
    ),
    page: int | None = Query(
        None, ge=1,
        description="1-based page. Omit for every batch (the legacy shape).",
    ),
    per_page: int = Query(50, ge=1, le=200),
    q: str = Query(
        "", max_length=120,
        description=(
            "Search a page's list: the company, the reference, the "
            "status and the notes."
        ),
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BatchListResponse:
    """List ACH batches in the JWT principal's store. Superadmin
    JWTs (no store_id claim) → 403 — this endpoint is store-
    scoped."""
    require_permission(claims, "batches", "read")
    store_id = resolve_store_scope(claims)
    if page is None:
        rows = list_store_batches(
            db, int(store_id), sort=sort, direction=direction,
        )
        return BatchListResponse(
            rows=[_row(r) for r in rows], total=len(rows),
        )
    summaries, total, total_pages = page_store_batches(
        db, int(store_id), PaginationParams(page=page, per_page=per_page),
        sort=sort, direction=direction, search=q,
    )
    return BatchListResponse(
        rows=[_row(r) for r in summaries],
        total=total, page=page, total_pages=total_pages,
    )


def _audit_batch(db, claims, action, batch, *, summary):
    """Operator-audit helper. Mirrors the legacy
    `record_op_audit('create'/'update', 'batch', ...)` calls that
    the Flask form-POST handlers used to make. With the SPA POSTing
    here directly, the audit row needs to land on this side or it
    silently disappears from the operator audit log.

    Actor identity comes from the JWT claims (no DB roundtrip) via
    `audit_operator`, which also marks a "Sign in as" session.
    """
    from api.Core.Audit import audit_operator
    audit_operator(
        db, claims,
        target_type="batch",
        target_id=str(batch.id),
        target_label=f"{batch.company or ''} {batch.batch_ref or ''}".strip(),
        action=action,
        summary=summary,
    )


def _diff_summary(before: dict[str, Any], after: dict[str, Any]) -> str:
    """Format a `field old→new; field old→new` summary string for
    the operator audit log, matching the legacy /batches/<id>/edit
    handler's output. Only fields that actually changed appear."""
    diffs = []
    if before["ach_amount"] != after["ach_amount"]:
        diffs.append(
            f"amount {before['ach_amount']:,.2f}→{after['ach_amount']:,.2f}"
        )
    if before["status"] != after["status"]:
        diffs.append(f"status {before['status']}→{after['status']}")
    if before["reconciled"] != after["reconciled"]:
        diffs.append(
            f"reconciled {before['reconciled']}→{after['reconciled']}"
        )
    return "; ".join(diffs) if diffs else "no field changes"


def _refuse_second_batch(
    db: Session, store_id: int, payload: BatchWriteInput, *, changing: int | None = None,
) -> None:
    """The company's pull already has a batch: the same money twice,
    unless the person says it is not (``another_pull``)."""
    from api.Modules.Batches.Services import ach_auto

    there = ach_auto.batch_already_there(
        db, store_id, payload.company, payload.ach_date,
        to_cents(payload.ach_amount), leave_out=changing)
    if there is None:
        return
    raise HTTPException(status_code=409, detail={
        "code": "pull_has_batch",
        "message": "This pull already has a batch.",
        "batch_id": int(there.id),
        "batch_ref": there.batch_ref,
        "ach_date": there.ach_date.isoformat(),
        "ach_amount": to_dollars(int(there.ach_amount_cents or 0)),
    })


def _own_words(b: ACHBatch) -> tuple[Any, ...]:
    """What of a batch is the person's to say. Its status is not: the
    bank row says that too."""
    return (b.ach_date, b.company, b.batch_ref, int(b.ach_amount_cents or 0),
            b.transfer_dates or "", b.notes or "")


def _parse_payload(body: BatchWriteRequest) -> BatchWriteInput:
    ach_date = parse_iso_day(body.ach_date, field="ach_date")
    return BatchWriteInput(
        ach_date=ach_date,
        company=body.company,
        batch_ref=body.batch_ref,
        ach_amount=float(body.ach_amount or 0),
        transfer_dates=body.transfer_dates,
        status=body.status or "Pending",
        reconciled=bool(body.reconciled),
        notes=body.notes,
    )


def _row_with_totals(
    db: Session, store_id: int, batch,
) -> BatchRow:
    """One batch with the same live totals as a list row."""
    return _row(summarize_batch(db, store_id, batch))


@router.get("/{batch_id}", response_model=BatchResponse)
def get_batch_route(
    batch_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BatchResponse:
    """Single-batch detail. Cross-tenant lookups → 404."""
    require_permission(claims, "batches", "read")
    sid = resolve_store_scope(claims)
    row = find_batch(db, int(sid), batch_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    return BatchResponse(batch=_row_with_totals(db, int(sid), row))


@router.post("", response_model=BatchResponse, status_code=201)
def create_batch_route(
    body: BatchWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BatchResponse:
    """Create an ACH batch. Admin role + store scope required.

    Writes an `OperatorAuditLog` row (`action='create',
    target_type='batch'`) so the audit trail mirrors what the legacy
    /batches/new Flask handler used to record. Without this, SPA
    creates would silently bypass the audit log."""
    require_permission(claims, "batches", "create")
    sid = resolve_store_scope(claims)
    payload = _parse_payload(body)
    if not body.another_pull:
        _refuse_second_batch(db, int(sid), payload)
    try:
        row = create_batch(db, sid, payload)
    except BatchValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"field": "batch_ref", "message": str(exc)},
        )
    summary = (
        f"ach_amount=${float(row.ach_amount or 0):,.2f} "
        f"date={row.ach_date.isoformat() if row.ach_date else ''} "
        f"status={row.status or ''}"
    )
    _audit_batch(db, claims, "create", row, summary=summary)
    db.commit()
    return BatchResponse(batch=_row_with_totals(db, sid, row))


@router.put("/{batch_id}", response_model=BatchResponse)
def update_batch_route(
    batch_id: int = Path(..., ge=1),
    body: BatchWriteRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BatchResponse:
    """Update an ACH batch. Admin role + store scope required.
    Cross-tenant updates → 404. Writes an `OperatorAuditLog` row
    summarising before→after diffs on the fields the legacy form
    tracked (amount, status, reconciled) so the operator-side audit
    trail stays consistent with the SPA cutover."""
    require_permission(claims, "batches", "update")
    sid = resolve_store_scope(claims)
    payload = _parse_payload(body)
    # Snapshot the fields that the legacy edit handler diffed before
    # we mutate them. The Service mutates in-place, so we have to
    # capture this here in the Controller.
    existing = find_batch(db, sid, batch_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    before = {
        "ach_amount": float(existing.ach_amount or 0),
        "status": existing.status or "",
        "reconciled": bool(existing.reconciled),
    }
    theirs = _own_words(existing)
    moved = (payload.ach_date, payload.company, to_cents(payload.ach_amount)) != (
        existing.ach_date, existing.company, int(existing.ach_amount_cents or 0))
    if moved and not body.another_pull:
        _refuse_second_batch(db, int(sid), payload, changing=int(existing.id))
    try:
        row = update_batch(
            db, batch_id=batch_id, store_id=sid, payload=payload,
        )
    except BatchNotFoundError:
        raise HTTPException(status_code=404, detail="Batch not found")
    except BatchValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"field": "batch_ref", "message": str(exc)},
        )
    if _own_words(row) != theirs:
        from api.Modules.Batches.Services import ach_auto
        ach_auto.batch_was_edited(db, row)
    after = {
        "ach_amount": float(row.ach_amount or 0),
        "status": row.status or "",
        "reconciled": bool(row.reconciled),
    }
    _audit_batch(
        db, claims, "update", row, summary=_diff_summary(before, after),
    )
    db.commit()
    return BatchResponse(batch=_row_with_totals(db, sid, row))


@router.get(
    "/{batch_id}/transfers",
    response_model=BatchTransfersResponse,
)
def batch_transfers_route(
    batch_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BatchTransfersResponse:
    """List the transfers linked to one ACH batch by
    `batch_id == batch_ref`. Mirrors the legacy
    /batches/<id>/transfers Jinja page."""
    require_permission(claims, "batches", "read")
    sid = resolve_store_scope(claims)
    batch = find_batch(db, int(sid), batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found")
    rows = (
        db.query(Transfer)
          .filter_by(store_id=int(sid), batch_id=batch.batch_ref)
          .order_by(Transfer.send_date.asc(), Transfer.id.asc())
          .all()
    )
    return BatchTransfersResponse(
        transfers=[
            BatchLinkedTransferRow(
                id=t.id,
                send_date=t.send_date.isoformat() if t.send_date else "",
                company=t.company or "",
                sender_name=t.sender_name or "",
                recipient_name=t.recipient_name or "",
                country=t.country or "",
                confirm_number=t.confirm_number or "",
                send_amount=float(t.send_amount or 0),
                fee=float(t.fee or 0),
                federal_tax=float(t.federal_tax or 0),
                total_collected=float(t.total_collected),
                status=t.status or "Sent",
            )
            for t in rows
        ],
    )
