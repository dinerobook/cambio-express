"""Catalog — the vendors' purchase invoices.

  GET    /invoices            paginated list with its tab counts
                              (?q=&vendor_id=&tab=)
  GET    /invoices/owed       what is not paid yet, vendor by vendor
  POST   /invoices/pay        one payment for some of a vendor's invoices
  POST   /invoices/unpay      take that back
  GET    /invoices/{id}       one with its lines
  POST   /invoices            add one (``verify``: it counts from now)
  PUT    /invoices/{id}       change it, or verify it
  DELETE /invoices/{id}       delete it

Verifying is a box of its own (``purchases_verify.update``), on top of
the one for adding or changing. It makes the items of the codes nobody
sold yet, also for a person without the price book's box: that is part
of what verifying is. A new retail price for an item the store has is
taken only from a person who may change prices (``catalog.update``).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator, operator_display_name
from api.Core.Clock import iso_or_none, paper_day, parse_iso_day
from api.Core.Database import get_db
from api.Core.Money import to_cents, to_dollars
from api.Core.Pagination import PaginationParams, paginate, pagination_dep
from api.Core.Responses import OkResponse
from api.Core.Sorting import SORT_DIR_PATTERN
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    has_permission, require_permission, resolve_store_scope,
)
from api.Modules.Catalog.Models import (
    PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)
from api.Modules.Catalog.Requests import (
    InvoiceBankRow, InvoiceDetail, InvoiceLineRow, InvoiceListResponse, InvoiceResponse,
    InvoiceRow, InvoiceTabCounts, InvoiceUpdateRequest, InvoiceWriteRequest,
    PaidInvoicesResponse, PayInvoicesRequest, UnpayInvoicesRequest,
    VendorOwedRow, VendorsOwedResponse,
)
from api.Modules.Catalog.Services import bank_rows
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, CountQuestion,
    SameInvoiceQuestion,
)
from api.Modules.Catalog.Services.invoice_lines import (
    live_departments, sold_by_now, to_finish,
)
from api.Modules.Catalog.Services.invoice_payments import (
    Paid, owed_by_vendor, pay_invoices, unpay_invoices,
)
from api.Modules.Catalog.Services.invoices import (
    INVOICE_TABS, Saved, create_invoice, delete_invoice, invoices_query,
    live_invoice, tab_counts, update_invoice,
)
from api.Modules.Catalog.Services.price_checks import asks_another, look_at
from api.Modules.StoreBook.Services.cash_purchases import audit_followed

router = APIRouter(prefix="/catalog", tags=["catalog"])

_TAB_PATTERN = f"^({'|'.join(INVOICE_TABS)})?$"


def _dollars(cents: int | None) -> float | None:
    return None if cents is None else to_dollars(cents)


def _row_fields(
    db: Session, invoice: PurchaseInvoice, departments: set[int],
    sold: dict[str, PriceBookItem],
) -> dict[str, Any]:
    return dict(
        id=invoice.id,
        vendor_id=int(invoice.vendor_id),
        vendor_name=invoice.vendor.name or "",
        invoice_number=invoice.invoice_number or "",
        invoice_date=invoice.invoice_date.isoformat(),
        due_date=iso_or_none(invoice.due_date),
        tax=invoice.tax,
        total=to_dollars(invoice.total_cents),
        paper_total=(
            to_dollars(invoice.total_cents) if invoice.total_typed else None
        ),
        status=invoice.status or "open",
        paid_on=iso_or_none(invoice.paid_on),
        paid_how=invoice.paid_how or "",
        check_number=invoice.check_number or "",
        notes=invoice.notes or "",
        paid_from_register=bool(invoice.paid_from_register),
        line_count=len(invoice.lines),
        new_items=to_finish(db, invoice, departments, sold),
        verified_at=iso_or_none(invoice.verified_at),
        verified_by=invoice.verified_by_name or "",
        was_verified=(
            invoice.verified_at is None and invoice.first_verified_at is not None
        ),
        entered_by=invoice.created_by_name or "",
        updated_at=iso_or_none(invoice.updated_at) or "",
    )


def _line_row(
    line: PurchaseInvoiceLine, sold: dict[str, PriceBookItem],
) -> InvoiceLineRow:
    """A new code that became an item meanwhile (``sold``) is that item's
    line: nothing is asked for it any more."""
    item = line.item or sold.get(str(line.new_code or ""))
    new = item is None
    return InvoiceLineRow(
        id=line.id,
        item_id=item.id if item else None,
        item_name=item.name if item else "",
        item_pos_code=item.pos_code if item else "",
        item_case_size=item.case_size if item else None,
        item_case_cost=_dollars(item.case_cost_cents) if item else None,
        item_case_discount=_dollars(item.case_discount_cents) if item else None,
        item_cost=item.cost if item else None,
        item_price=item.price if item and not item.price_required else None,
        item_margin_goal=item.margin_goal if item else None,
        item_pack_of_item_id=item.pack_of_item_id if item else None,
        item_pack_units=item.pack_units if item else None,
        item_price_group_id=item.price_group_id if item else None,
        item_price_group_name=(
            item.price_group.name if item and item.price_group else ""
        ),
        description=(line.description or "") if new or line.item else "",
        new_code=(line.new_code or "") if new else "",
        new_department_id=line.new_department_id if new else None,
        # One typed for a new item is that item's alone: somebody made it
        # meanwhile, with a price of its own.
        new_price=_dollars(line.new_price_cents) if new or line.item else None,
        buy_unit=line.buy_unit,
        units_per_case=line.units_per_case,
        is_return=bool(line.is_return),
        store_use=bool(line.store_use),
        in_stock=line.shelf_item_id is not None,
        quantity=float(line.quantity or 0),
        unit_cost=line.unit_cost,
        discount=line.discount,
        line_total=line.line_total,
    )


def _in_bank(
    db: Session, invoice: PurchaseInvoice, claims: dict[str, Any],
) -> InvoiceBankRow | None:
    if not has_permission(claims, "bank_sync", "read"):
        return None
    txn = bank_rows.bank_row_of(db, int(invoice.id))
    return InvoiceBankRow(
        day=bank_rows.bank_day(txn).isoformat(), description=txn.description or "",
    ) if txn is not None else None


def _answer(
    db: Session, saved: Saved, claims: dict[str, Any],
) -> InvoiceResponse:
    invoice = saved.invoice
    sold = sold_by_now(db, invoice)
    moved = {*saved.cost_changed, *saved.prices_changed}
    changed = (
        db.query(PriceBookItem).filter(
            PriceBookItem.id.in_(moved), PriceBookItem.is_active.is_(True),
        ).all() if moved else []
    )
    return InvoiceResponse(
        invoice=InvoiceDetail(
            **_row_fields(
                db, invoice, live_departments(db, int(invoice.store_id)), sold,
            ),
            lines=[_line_row(line, sold) for line in invoice.lines],
            in_bank=_in_bank(db, invoice, claims),
        ),
        verified_now=saved.verified_now,
        items_cost_updated=sum(item.id in saved.cost_changed for item in changed),
        # The items of a price group are one price.
        prices_to_check=len({
            (item.price_group_id is None, item.price_group_id or item.id)
            for item in changed if look_at(item)
        }),
        prices_changed=len(saved.prices_changed),
        prices_at_register=sum(
            item.id in saved.prices_changed and asks_another(item)
            for item in changed
        ),
    )


def _saved_answer(
    db: Session, saved: Saved, claims: dict[str, Any],
) -> InvoiceResponse:
    """After the commit, read again in one go."""
    saved.invoice = live_invoice(
        db, int(saved.invoice.store_id), int(saved.invoice.id),
    )
    return _answer(db, saved, claims)


def _refused(exc: Exception) -> HTTPException:
    """A question to the person carries what the page asks with."""
    if isinstance(exc, CatalogNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, CountQuestion):
        return HTTPException(status_code=409, detail={
            "code": "counted_same_day", "message": str(exc),
            "item": exc.item, "more": exc.more, "date": exc.day.isoformat(),
        })
    if isinstance(exc, SameInvoiceQuestion):
        return HTTPException(status_code=409, detail={
            "code": "same_invoice", "message": str(exc),
            "invoice_id": exc.invoice_id, "number": exc.number,
            "date": exc.day.isoformat(), "total": to_dollars(exc.total_cents),
        })
    return HTTPException(status_code=409, detail=str(exc))


_REFUSALS = (CatalogNotFoundError, CatalogConflictError)


def _day_of(raw: str, field: str) -> date:
    return paper_day(parse_iso_day(raw, field=field), field=field)


def _changes(
    body: InvoiceWriteRequest | InvoiceUpdateRequest,
) -> dict[str, Any]:
    """The request with its days as dates, and without the fields where
    absent means "leave it" and null "take it off"."""
    out = body.model_dump(exclude={"seen_at"})
    for name in ("invoice_date", "due_date", "paid_on"):
        if out[name] is not None:
            out[name] = _day_of(out[name], name)
    if out["due_date"] is None and not out.pop("clear_due_date", False):
        out.pop("due_date")
    for name in ("paid_on", "paper_total"):
        if name not in body.model_fields_set:
            out.pop(name)
    return out


def _named(invoice: PurchaseInvoice) -> str:
    return (
        f"invoice {invoice.invoice_number} ({invoice.vendor.name or ''}) "
        f"${to_dollars(invoice.total_cents):,.2f}"
    )


def _priced(saved: Saved) -> str:
    """The retail prices it changed, for the audit log."""
    many = len(saved.prices_changed)
    return f", {many} new price{'' if many == 1 else 's'}" if many else ""


@router.get("/invoices", response_model=InvoiceListResponse)
def list_invoices_route(
    q: str = Query("", max_length=120),
    vendor_id: int | None = Query(None, ge=1),
    tab: str = Query("", pattern=_TAB_PATTERN),
    start: date | None = Query(None, description="First invoice date."),
    end: date | None = Query(None, description="Last invoice date."),
    sort: str = Query("", description="vendor, date, due or total; empty = newest first."),
    dir: str = Query("desc", pattern=SORT_DIR_PATTERN),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "read")
    departments = live_departments(db, sid)
    payload = paginate(
        invoices_query(
            db, sid, vendor_id=vendor_id, tab=tab, q=q, start=start, end=end,
            sort=sort, direction=dir,
        ),
        pagination,
        adapter=lambda invoice: InvoiceRow(
            **_row_fields(db, invoice, departments, sold_by_now(db, invoice)),
        ),
    )
    return InvoiceListResponse(
        **payload, counts=InvoiceTabCounts(**tab_counts(db, sid)),
    )


@router.get("/invoices/owed", response_model=VendorsOwedResponse)
def owed_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorsOwedResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "read")
    owed = owed_by_vendor(db, sid)
    return VendorsOwedResponse(
        rows=[
            VendorOwedRow(
                vendor_id=row.vendor_id, vendor_name=row.vendor_name,
                invoices=row.invoices, total=to_dollars(row.total_cents),
                next_due=iso_or_none(row.next_due),
            ) for row in owed
        ],
        total=to_dollars(sum(row.total_cents for row in owed)),
    )


def _paid_answer(
    db: Session, claims: dict[str, Any], paid: Paid, *,
    action: str, how: str = "",
) -> PaidInvoicesResponse:
    invoices = paid.invoices
    total = to_dollars(sum(int(i.total_cents) for i in invoices))
    numbers = ", ".join(str(i.invoice_number) for i in invoices)
    audit_operator(
        db, claims, action=action,
        target_type="purchase_invoice", target_id=str(invoices[0].id),
        summary=(
            f"{invoices[0].vendor.name or ''}: {numbers}, ${total:,.2f}{how}"
        )[:255],
    )
    audit_followed(db, claims, paid.book_days)
    db.commit()
    return PaidInvoicesResponse(invoices=len(invoices), total=total)


@router.post("/invoices/pay", response_model=PaidInvoicesResponse)
def pay_invoices_route(
    body: PayInvoicesRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PaidInvoicesResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "update")
    try:
        paid = pay_invoices(db, sid, body.invoice_ids, {
            "paid_how": body.paid_how,
            "paid_on": _day_of(body.paid_on, "paid_on"),
            "check_number": body.check_number,
            "paid_from_register": body.paid_from_register,
        }, total_cents=None if body.total is None else to_cents(body.total))
    except _REFUSALS as exc:
        raise _refused(exc)
    number = paid.invoices[0].check_number
    return _paid_answer(
        db, claims, paid, action="pay_purchase_invoices",
        how=f", {body.paid_how}{f' {number}' if number else ''}",
    )


@router.post("/invoices/unpay", response_model=PaidInvoicesResponse)
def unpay_invoices_route(
    body: UnpayInvoicesRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PaidInvoicesResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "update")
    try:
        open_again = unpay_invoices(db, sid, body.invoice_ids)
    except _REFUSALS as exc:
        raise _refused(exc)
    return _paid_answer(
        db, claims, open_again, action="unpay_purchase_invoices",
    )


@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
def get_invoice_route(
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "read")
    try:
        return _answer(db, Saved(live_invoice(db, sid, invoice_id)), claims)
    except _REFUSALS as exc:
        raise _refused(exc)


@router.post("/invoices", response_model=InvoiceResponse, status_code=201)
def create_invoice_route(
    body: InvoiceWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "create")
    if body.verify:
        require_permission(claims, "purchases_verify", "update")
    try:
        saved = create_invoice(
            db, sid, _changes(body), created_by=int(claims["sub"]),
            by_name=operator_display_name(claims),
            may_price=has_permission(claims, "catalog", "update"),
        )
    except _REFUSALS as exc:
        raise _refused(exc)
    audit_operator(
        db, claims, action="create_purchase_invoice",
        target_type="purchase_invoice", target_id=str(saved.invoice.id),
        summary=_named(saved.invoice) + (
            ", verified" if saved.verified_now else ""
        ) + _priced(saved),
    )
    audit_followed(db, claims, saved.book_days)
    db.commit()
    return _saved_answer(db, saved, claims)


@router.put("/invoices/{invoice_id}", response_model=InvoiceResponse)
def update_invoice_route(
    body: InvoiceUpdateRequest,
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "update")
    if body.verify:
        require_permission(claims, "purchases_verify", "update")
    try:
        saved = update_invoice(
            db, sid, invoice_id, _changes(body),
            by_name=operator_display_name(claims), seen_at=body.seen_at,
            may_price=has_permission(claims, "catalog", "update"),
        )
    except _REFUSALS as exc:
        raise _refused(exc)
    audit_operator(
        db, claims, action=(
            "verify_purchase_invoice" if saved.verified_now
            else "update_purchase_invoice"
        ),
        target_type="purchase_invoice", target_id=str(saved.invoice.id),
        summary=_named(saved.invoice) + (
            ", to be verified again" if saved.taken_back else ""
        ) + _priced(saved),
    )
    audit_followed(db, claims, saved.book_days)
    db.commit()
    return _saved_answer(db, saved, claims)


@router.delete(
    "/invoices/{invoice_id}", response_model=None,
    responses={200: {"model": OkResponse}},
)
def delete_invoice_route(
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, bool]:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "delete")
    try:
        gone = delete_invoice(db, sid, invoice_id)
    except _REFUSALS as exc:
        raise _refused(exc)
    audit_operator(
        db, claims, action="delete_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice_id),
        summary=f"invoice {gone.invoice.invoice_number} deleted",
    )
    audit_followed(db, claims, gone.book_days)
    db.commit()
    return {"ok": True}
