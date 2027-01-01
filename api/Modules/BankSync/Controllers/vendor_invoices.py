"""A bank row that paid a vendor's purchase invoice (Catalog
``bank_rows.py``; its SCENARIOS.md "The bank row that paid it").

Mounted under ``/bank``:

  GET  /bank/transactions/{id}/vendor-invoices              → joined, or what fits
  GET  /bank/transactions/{id}/vendor-invoices/of/{vendor}  → one vendor's, to tick
  POST /bank/transactions/{id}/vendor-invoices              → "Yes, this invoice"
  POST /bank/transactions/{id}/vendor-invoices/reject       → "No"

Undo is ``/bank/transactions/{id}/uncategorize``, as for every answer.
Each needs Purchases as well as the bank's own box: they show a vendor's
invoices, and a yes marks them paid. Every write leaves an operator-audit
row.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from api.Core.Database import get_db
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.BankSync.Controllers import (
    _adapt_txn, _audit_asked, _audit_bank_action, _find_owned_txn, _invoice_ref,
    _payment_row,
)
from api.Modules.BankSync.Models import BankTransaction
from api.Modules.BankSync.Requests import (
    CategorizeResponse, JoinVendorInvoicesRequest,
    VendorInvoicesToPickResponse, VendorPaymentsResponse,
)
from api.Modules.Catalog.Services import bank_rows
from api.Modules.Catalog.Services.errors import CatalogNotFoundError


router = APIRouter()


def _row(
    db: Session, claims: dict[str, Any], txn_id: int, action: str,
) -> BankTransaction:
    require_permission(claims, "bank_sync", action)
    require_permission(claims, "purchases", action)
    sid = int(resolve_store_scope(claims))
    txn = _find_owned_txn(db, sid, txn_id)
    if not bank_rows.on(db, sid):       # an employee's role keeps its boxes
        raise HTTPException(status_code=403, detail={
            "code": "purchases_off",
            "message": "Purchases is not switched on for this store.",
        })
    return txn


def _conflict(exc: bank_rows.JoinError) -> HTTPException:
    return HTTPException(
        status_code=409, detail={"code": exc.code, "message": str(exc)})


@router.get(
    "/transactions/{txn_id}/vendor-invoices",
    response_model=VendorPaymentsResponse,
)
def payments_route(
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorPaymentsResponse:
    """The invoices this bank row is joined to, or the ones it may have
    paid: the same amount, near the bank's day."""
    txn = _row(db, claims, txn_id, "read")
    joined = bank_rows.joined(db, [txn_id]).get(txn_id)
    if joined is not None:
        return VendorPaymentsResponse(joined=_payment_row(joined, txn))
    return VendorPaymentsResponse(choices=[
        _payment_row(p, txn) for p in
        bank_rows.Papers(db, int(txn.store_id), [txn]).fits(txn)
    ])


@router.get(
    "/transactions/{txn_id}/vendor-invoices/of/{vendor_id}",
    response_model=VendorInvoicesToPickResponse,
)
def vendors_invoices_route(
    txn_id: int = Path(..., ge=1),
    vendor_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorInvoicesToPickResponse:
    """One vendor's invoices that no bank row has: not paid yet, or paid
    by check or bank around the bank's day."""
    txn = _row(db, claims, txn_id, "read")
    nearest, total = bank_rows.vendors_papers(
        db, int(txn.store_id), txn, vendor_id)
    return VendorInvoicesToPickResponse(
        invoices=[_invoice_ref(bill) for bill in nearest], total=total)


@router.post(
    "/transactions/{txn_id}/vendor-invoices", response_model=CategorizeResponse,
)
def join_route(
    body: JoinVendorInvoicesRequest,
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """"Yes, this invoice": the bank row paid these. One not paid yet is
    paid now, on the bank's day and with its check number. A row on an
    expense leaves it, so the money counts once, through the invoice.
    Sending the same again is OK."""
    txn = _row(db, claims, txn_id, "update")
    was = str(txn.category_slug or "")
    try:
        invoices, went_on = bank_rows.join(db, txn, body.invoice_ids)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except bank_rows.JoinError as exc:
        raise _conflict(exc)
    for row in went_on:
        _audit_bank_action(
            db, claims=claims, action="bank_rule_goes_on",
            target_type="bank_transaction", target_id=str(row.id),
            target_label=(row.description or "")[:160],
            summary=f"category={row.category_slug}",
        )
    if invoices:
        _audit_bank_action(
            db, claims=claims, action="join_vendor_invoice",
            target_type="bank_transaction", target_id=str(txn.id),
            target_label=(txn.description or "")[:160],
            summary=(
                f"invoices={','.join(str(i.id) for i in invoices)}"
                + (f" was={was}" if was else ""))[:500],
        )
    db.commit()
    db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


@router.post(
    "/transactions/{txn_id}/vendor-invoices/reject",
    response_model=CategorizeResponse,
)
def reject_route(
    txn_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategorizeResponse:
    """"No": none of the invoices that fit. Remembered, so the row is not
    asked about them again. A bank rule that waited for this answer tags
    it now, and a row it tagged before that may be them asks instead."""
    txn = _row(db, claims, txn_id, "update")
    try:
        ids, asked = bank_rows.refuse(db, txn)
    except bank_rows.JoinError as exc:
        raise _conflict(exc)
    _audit_asked(db, claims, asked)
    _audit_bank_action(
        db, claims=claims, action="not_vendor_invoice",
        target_type="bank_transaction", target_id=str(txn.id),
        target_label=(txn.description or "")[:160],
        summary=(
            f"invoices={','.join(str(i) for i in ids) or '-'} "
            f"category={txn.category_slug or '-'}")[:500],
    )
    db.commit()
    db.refresh(txn)
    return CategorizeResponse(transaction=_adapt_txn(db, txn, claims))


__all__ = ["router"]
