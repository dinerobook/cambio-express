"""A bank row that is a customer's returned check (BankSync
INVARIANTS.md "Returned checks").

Mounted under ``/bank``:

  GET  /bank/transactions/{id}/return-checks         → checks it could be
  POST /bank/transactions/{id}/return-checks         → "Yes, this check"
  POST /bank/transactions/{id}/return-checks/reject  → "Not a returned check"
  GET  /bank/return-checks/{rc_id}                   → a check's bank side

They show customers' names, so each needs Returned checks (read) as
well as the bank's own box. A link moves no money and writes no daily
book. Every write leaves an operator-audit row.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.BankSync.Controllers import (
    _adapt_txn, _adapt_txns, _audit_bank_action, _find_owned_txn,
    _hold_row, _let_invoices_go,
)
from api.Modules.BankSync.Models import BankTransaction
from api.Modules.BankSync.Requests import (
    CategorizeResponse, LinkReturnChecksRequest, ReturnCheckBankResponse,
    ReturnCheckCandidateRow, ReturnCheckCandidatesResponse, ReturnCheckRef,
)
from api.Modules.BankSync.Services import engine, return_checks
from api.Modules.Catalog.Services import bank_rows
from api.Modules.ReturnChecks.Models import ReturnCheck


router = APIRouter()


def _scope(claims: dict[str, Any], action: str) -> int:
    require_permission(claims, "bank_sync", action)
    require_permission(claims, "return_checks", "read")
    return int(resolve_store_scope(claims))


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


def check_ref(c: Any) -> ReturnCheckRef:
    return ReturnCheckRef(
        id=int(c.id), customer_name=c.customer_name or "",
        company_name=c.company_name or "", check_number=c.check_number or "",
        returned_on=c.bounced_on, amount=float(c.amount or 0),
        status=c.status or "pending",
    )


def candidate_row(txn: Any, c: return_checks.Candidate) -> ReturnCheckCandidateRow:
    return ReturnCheckCandidateRow(
        checks=[check_ref(x) for x in c.checks],
        returned_on=c.returned_on,
        amount=abs(int(txn.amount_cents or 0)) / 100.0,
    )


@router.get(
    "/transactions/{txn_id}/return-checks",
    response_model=ReturnCheckCandidatesResponse,
)
def candidates_route(
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ReturnCheckCandidatesResponse:
    """The checks linked to this bank row, or the ones it could be: a
    check of the same amount, or a whole batch adding up to it."""
    sid = _scope(claims, "read")
    txn = _find_owned_txn(db, sid, txn_id)
    linked = return_checks.linked_checks(db, [txn_id]).get(txn_id, [])
    if linked:
        return ReturnCheckCandidatesResponse(linked=[check_ref(c) for c in linked])
    index = return_checks.CheckIndex(db, sid, [txn])
    return ReturnCheckCandidatesResponse(
        candidates=[candidate_row(txn, c) for c in index.candidates(txn)])


@router.post(
    "/transactions/{txn_id}/return-checks", response_model=CategorizeResponse,
)
def link_route(
    body: LinkReturnChecksRequest,
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """"Yes, this check": the bank row and these returned checks are
    the same money. A row on a P&L line leaves it, so the money counts
    once, through the check. Sending the link it already has is OK."""
    sid = _scope(claims, "update")
    txn = _find_owned_txn(db, sid, txn_id)
    if txn.dismissed_at is not None:
        raise _conflict(
            "transaction_dismissed",
            "This transaction was dismissed as already handled. Restore it first.")
    want = sorted(set(body.check_ids))
    checks = (
        db.query(ReturnCheck)
          .filter(ReturnCheck.store_id == sid, ReturnCheck.id.in_(want))
          .order_by(ReturnCheck.id).all()
    )
    if len(checks) != len(want):
        raise HTTPException(status_code=404, detail="Return check not found")
    has = [int(c.id) for c in return_checks.linked_checks(db, [txn_id]).get(txn_id, [])]
    if has != want:
        try:
            invoices = _hold_row(db, claims, txn)
            return_checks.check_link(db, txn, checks)
        except return_checks.LinkError as exc:
            raise _conflict(exc.code, str(exc))
        was = str(txn.category_slug or "")
        return_checks.link(db, txn, checks)
        gone = _let_invoices_go(db, claims, txn, invoices)
        _audit_bank_action(
            db, claims=claims, action="link_returned_check",
            target_type="bank_transaction", target_id=str(txn.id),
            target_label=(txn.description or "")[:160],
            summary=(
                f"checks={','.join(str(i) for i in want)}"
                + (gone or (f" was={was}" if was else "")))[:500],
        )
        db.commit()
        db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


@router.post(
    "/transactions/{txn_id}/return-checks/reject", response_model=CategorizeResponse,
)
def reject_route(
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """"Not a returned check": remembered, so the row is not asked
    again. A bank rule that waited for this answer tags it now."""
    sid = _scope(claims, "update")
    txn = _find_owned_txn(db, sid, txn_id)
    bank_rows.hold(db, sid, txn)
    if return_checks.linked_checks(db, [txn_id]):
        raise _conflict(
            "already_linked", "This transaction is a returned check. Clear its category first.")
    if txn.category_slug == return_checks.SLUG:
        txn.category_slug = ""
        txn.matched_rule_id = None
    txn.not_returned_check = True
    db.flush()
    if not txn.category_slug:
        engine.release_rows(db, sid, [txn_id])
    _audit_bank_action(
        db, claims=claims, action="not_returned_check",
        target_type="bank_transaction", target_id=str(txn.id),
        target_label=(txn.description or "")[:160],
        summary=f"category={txn.category_slug or '-'}",
    )
    db.commit()
    db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


@router.get("/return-checks/{rc_id}", response_model=ReturnCheckBankResponse)
def check_bank_route(
    rc_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ReturnCheckBankResponse:
    """A returned check's bank side: the row that took it back, or the
    rows that could be it."""
    sid = _scope(claims, "read")
    check = db.query(ReturnCheck).filter_by(id=rc_id, store_id=sid).one_or_none()
    if check is None:
        raise HTTPException(status_code=404, detail="Return check not found")
    linked = (
        db.query(BankTransaction)
          .filter_by(id=int(check.bank_transaction_id), store_id=sid).one_or_none()
        if check.bank_transaction_id else None
    )
    if linked is not None and (linked.status or "") != "void":
        return ReturnCheckBankResponse(linked=_adapt_txn(db, linked, claims))
    rows = return_checks.bank_rows_for(db, check)
    return ReturnCheckBankResponse(candidates=_adapt_txns(db, sid, rows[:5], claims))


__all__ = ["candidate_row", "check_ref", "router"]
