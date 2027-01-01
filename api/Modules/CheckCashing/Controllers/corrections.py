"""Check cashing — correct and delete (FastAPI router).

Mounts at ``/api/v2/check-cashing/*``:

  PUT    /checks/{id}                       correct a check
  DELETE /checks/{id}                       delete it for good
  PUT    /bad-checks/{id}                   correct a bad check
  DELETE /bad-checks/{id}                   it did not come back after all
  POST   /bad-checks/{id}/undo-write-off    the customer owes it again
  DELETE /bad-checks/{id}/payments/{pid}    remove a mistyped payment
  PUT    /ctrs/{id}/filing                  a BSA ID or date typed wrong
  DELETE /customers/{id}                    a customer without checks
  DELETE /companies/{id}                    a company without checks

Checks, bad checks and their payments need ``check_cashing_checks``
update / delete; customers and companies ``check_cashing.delete``; a
filed CTR stays with the manager. The Admin holds them all by default;
a role gets them box by box. Same gate as every check cashing route.
Every change writes an audit row, which outlives what was deleted.
Rules: ``INVARIANTS.md`` ("Correct and delete").
"""
from typing import Any

from fastapi import APIRouter, Depends, Path
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import store_local_today
from api.Core.Database import get_db
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.CheckCashing.Controllers import (
    CHECKS, _conflict, _not_found, _scope, require_check_device,
)
from api.Modules.CheckCashing.Controllers.bad_checks import _detail, _label, _who
from api.Modules.CheckCashing.Controllers.checks import _cents, _dollars, _rows
from api.Modules.CheckCashing.Controllers.ctr import (
    _detail as _ctr_detail, _manager_scope,
)
from api.Modules.CheckCashing.Models import CashedCheck
from api.Modules.CheckCashing.Requests import (
    BadCheckDetailResponse,
    CashedCheckResponse,
    CheckCtrFileBody,
    CheckCtrResponse,
    EditCheckBody,
    ReportBadCheckBody,
)
from api.Modules.CheckCashing.Services import (
    CheckCashingConflictError, CheckCashingNotFoundError, mask, umbrella,
)
from api.Modules.CheckCashing.Services import bad_checks, corrections, ctr
from api.Modules.CheckCashing.Services.cashing import get_check

router = APIRouter(
    prefix="/check-cashing", tags=["check-cashing"],
    dependencies=[Depends(require_check_device)],
)


def _check_label(row: CashedCheck) -> str:
    return f"{row.company.name} #{row.check_number}".strip(" #")


@router.put("/checks/{check_id}", response_model=CashedCheckResponse)
def update_check_route(
    check_id: int = Path(..., ge=1),
    body: EditCheckBody = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CashedCheckResponse:
    sid = _scope(db, claims, "update", CHECKS)
    try:
        row, changed = corrections.update_check(
            db, sid, umbrella(db, sid), check_id,
            corrections.CheckEdit(
                customer_id=body.customer_id, company_id=body.company_id,
                check_number=body.check_number, check_date=body.check_date,
                amount_cents=_cents(body.amount), fee_cents=_cents(body.fee),
            ),
            today=store_local_today(db, sid),
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    if changed:
        audit_operator(
            db, claims, action="update_check", target_type="cashed_check",
            target_id=str(row.id), target_label=_check_label(row),
            summary=f"{row.customer.full_name}: {', '.join(changed)}",
        )
        db.commit()
    return CashedCheckResponse(check=_rows(db, claims, sid, [row])[0])


@router.delete("/checks/{check_id}", response_model=OkResponse)
def delete_check_route(
    check_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = _scope(db, claims, "delete", CHECKS)
    try:
        row = get_check(db, [sid], check_id)
        # Read before it goes: the audit row is all that is left.
        label = _check_label(row)
        summary = (
            f"{row.customer.full_name}: ${_dollars(row.amount_cents):,.2f}, "
            f"fee ${_dollars(row.fee_cents):,.2f}, {row.status} "
            f"{row.store_day.isoformat()}, deleted for good"
        )
        corrections.delete_check(
            db, sid, check_id, today=store_local_today(db, sid),
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="delete_check", target_type="cashed_check",
        target_id=str(check_id), target_label=label, summary=summary,
    )
    db.commit()
    return OkResponse(ok=True)


# ── Bad checks ─────────────────────────────────────────────


@router.put("/bad-checks/{bad_check_id}", response_model=BadCheckDetailResponse)
def update_bad_check_route(
    bad_check_id: int = Path(..., ge=1),
    body: ReportBadCheckBody = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BadCheckDetailResponse:
    sid = _scope(db, claims, "update", CHECKS)
    try:
        row = bad_checks.correct(
            db, sid, bad_check_id, reason=body.reason,
            returned_on=body.returned_on, fee_cents=_cents(body.fee),
            note=body.note, today=store_local_today(db, sid),
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="update_bad_check", target_type="bad_check",
        target_id=str(row.id), target_label=_label(row),
        summary=(
            f"{_who(row)}: {row.reason}, returned {row.returned_on.isoformat()}, "
            f"fee ${_dollars(row.fee_cents):,.2f}"
        ),
    )
    db.commit()
    return _detail(db, claims, sid, row)


@router.post(
    "/bad-checks/{bad_check_id}/undo-write-off",
    response_model=BadCheckDetailResponse,
)
def undo_write_off_route(
    bad_check_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BadCheckDetailResponse:
    sid = _scope(db, claims, "update", CHECKS)
    try:
        row = bad_checks.undo_write_off(db, sid, bad_check_id)
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="undo_bad_check_write_off", target_type="bad_check",
        target_id=str(row.id), target_label=_label(row),
        summary=f"{_who(row)}: ${_dollars(bad_checks.balance(row)):,.2f} owed again",
    )
    db.commit()
    return _detail(db, claims, sid, row)


@router.delete(
    "/bad-checks/{bad_check_id}/payments/{payment_id}",
    response_model=BadCheckDetailResponse,
)
def delete_bad_check_payment_route(
    bad_check_id: int = Path(..., ge=1),
    payment_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> BadCheckDetailResponse:
    sid = _scope(db, claims, "delete", CHECKS)
    try:
        row, cents = bad_checks.delete_payment(
            db, sid, umbrella(db, sid), bad_check_id, payment_id,
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="delete_bad_check_payment", target_type="bad_check",
        target_id=str(row.id), target_label=_label(row),
        summary=(
            f"{_who(row)}: payment of ${_dollars(cents):,.2f} removed, "
            f"${_dollars(bad_checks.balance(row)):,.2f} left"
        ),
    )
    db.commit()
    return _detail(db, claims, sid, row)


@router.delete("/bad-checks/{bad_check_id}", response_model=OkResponse)
def delete_bad_check_route(
    bad_check_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """The check itself stays, cashed."""
    sid = _scope(db, claims, "delete", CHECKS)
    try:
        row = bad_checks.get_bad_check(db, [sid], bad_check_id)
        label = _label(row)
        summary = (
            f"{_who(row)}: {row.reason}, returned {row.returned_on.isoformat()}, "
            f"${_dollars(row.owed_cents):,.2f} owed, deleted for good"
        )
        bad_checks.delete(db, sid, bad_check_id)
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="delete_bad_check", target_type="bad_check",
        target_id=str(bad_check_id), target_label=label, summary=summary,
    )
    db.commit()
    return OkResponse(ok=True)


# ── A filed CTR ────────────────────────────────────────────


@router.put("/ctrs/{ctr_id}/filing", response_model=CheckCtrResponse)
def correct_ctr_filing_route(
    ctr_id: int = Path(..., ge=1),
    body: CheckCtrFileBody = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CheckCtrResponse:
    sid = _manager_scope(db, claims)
    stores = umbrella(db, sid)
    today = store_local_today(db, sid)
    try:
        old = ctr.get(db, stores, ctr_id)
        before = f"BSA ID {old.bsa_id}, filed {old.filed_on}"
        row = ctr.correct_filing(
            db, stores, ctr_id, bsa_id=body.bsa_id, filed_on=body.filed_on,
            today=today,
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="correct_check_ctr", target_type="check_ctr",
        target_id=str(row.id),
        target_label=row.customer.full_name if row.customer else "",
        summary=(
            f"{row.store_day.isoformat()}: {before} → BSA ID {row.bsa_id}, "
            f"filed {row.filed_on}"
        ),
    )
    db.commit()
    return CheckCtrResponse(ctr=_ctr_detail(db, row, today))


# ── Customers and companies ────────────────────────────────


@router.delete("/customers/{customer_id}", response_model=OkResponse)
def delete_customer_route(
    customer_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = _scope(db, claims, "delete")
    try:
        row = corrections.delete_customer(
            db, umbrella(db, sid), customer_id, today=store_local_today(db, sid),
        )
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    audit_operator(
        db, claims, action="delete_check_customer", target_type="check_customer",
        target_id=str(customer_id), target_label=row.full_name,
        summary="deleted for good",
    )
    db.commit()
    return OkResponse(ok=True)


@router.delete("/companies/{company_id}", response_model=OkResponse)
def delete_company_route(
    company_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = _scope(db, claims, "delete")
    try:
        row = corrections.delete_company(db, umbrella(db, sid), company_id)
    except CheckCashingNotFoundError as exc:
        raise _not_found(exc)
    except CheckCashingConflictError as exc:
        raise _conflict(exc)
    numbers = (
        f"routing {row.routing_number}, account {mask(row.account_number)}, "
        if row.routing_number else ""
    )
    audit_operator(
        db, claims, action="delete_check_company", target_type="check_company",
        target_id=str(company_id), target_label=row.name,
        summary=f"{numbers}deleted for good",
    )
    db.commit()
    return OkResponse(ok=True)
