"""Catalog module — Controllers (FastAPI router).

Mounts at `/api/v2/catalog/*`:

  GET  /vendors                  list vendors (?with_invoices=1: deleted
                                 ones that still have invoices too)
  POST /vendors                  create vendor (a deleted one of that
                                 name comes back)
  PUT  /vendors/{id}             update vendor
  DELETE /vendors/{id}           delete vendor (its invoices stay)
  GET  /items                    paginated + searchable item list
                                 (?q=&department_id=&vendor_id=
                                  &page=&per_page=)
  POST /items                    create item (a deleted one of that
                                 scan code comes back)
  PUT  /items/{id}               update item
  DELETE /items/{id}             delete item (past figures stay)
  GET  /products/lookup?code=    what a scanned code is: this store's
                                 item and/or the shared product
                                 (fills the item form). Read-only.
  POST /import/modisoft          check (apply=false) or import a
                                 Modisoft price book export (.xlsx)
  GET  /invoices                 paginated invoice list
                                 (?q=&vendor_id=&status=)
  GET  /invoices/{id}            invoice detail with lines
  POST /invoices                 create invoice (+ optional
                                 update_item_costs feedback)
  PUT  /invoices/{id}            update invoice / replace lines
  DELETE /invoices/{id}          delete invoice

Cashiers (employees) hold catalog.read so they can look items up;
catalog management (create/update) needs admin rights, and deleting
the Delete box, which a store holds only once the platform turns it
on (``admin_modules.ADMIN_OFF_BY_DEFAULT``). Every
mutation records an operator-audit row (invariant #7).
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Responses import OkResponse
from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.Uploads import decode_base64
from api.Core.Pagination import PaginationParams, paginate, pagination_dep
from api.Core.Sorting import SORT_DIR_PATTERN
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    has_permission,
    require_permission,
    resolve_store_scope,
)
from api.Modules.Catalog.Models import (
    PriceBookItem,
    Product,
    PurchaseInvoice,
    Vendor,
)
from api.Modules.Catalog.Requests import (
    InvoiceDetail,
    InvoiceLineRow,
    InvoiceListResponse,
    InvoiceResponse,
    InvoiceRow,
    InvoiceUpdateRequest,
    InvoiceWriteRequest,
    ItemListResponse,
    ItemResponse,
    ItemRow,
    ItemUpdateRequest,
    ItemWriteRequest,
    ImportIssueExample,
    ImportIssueRow,
    ModisoftImportRequest,
    ModisoftImportResponse,
    ScanLookupResponse,
    UniversalProductRow,
    VendorListResponse,
    VendorResponse,
    VendorRow,
    VendorUpdateRequest,
    VendorWriteRequest,
)
from api.Modules.Catalog.Services import (
    CatalogConflictError,
    CatalogNotFoundError,
    create_invoice,
    create_item,
    create_vendor,
    delete_invoice,
    delete_item,
    delete_vendor,
    invoices_query,
    items_query,
    list_vendors,
    update_invoice,
    update_item,
    update_vendor,
)
from api.Modules.Catalog.Services.modisoft_import import (
    ImportFileError,
    ImportReport,
    run_import,
)
from api.Modules.Catalog.Services.products import lookup_scan_code

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _require_picker(claims: dict[str, Any]) -> None:
    """The vendor list and the scan lookup serve the Price book and the
    invoice form: a person with only the Purchases box needs both."""
    if not has_permission(claims, "purchases", "read"):
        require_permission(claims, "catalog", "read")


def _vendor_row(v: Vendor, item_count: int) -> VendorRow:
    return VendorRow(
        id=v.id, name=v.name or "",
        contact_name=v.contact_name or "",
        phone=v.phone or "", email=v.email or "",
        account_number=v.account_number or "",
        notes=v.notes or "",
        item_count=item_count,
    )


def _item_row(i: PriceBookItem) -> ItemRow:
    return ItemRow(
        id=i.id,
        pos_code=i.pos_code or "",
        pos_code_format=i.pos_code_format or "upc",
        name=i.name or "",
        department_id=i.department_id,
        department_name=(i.department.name or "") if i.department else "",
        vendor_id=i.vendor_id,
        vendor_name=(i.vendor.name or "") if i.vendor else "",
        price=i.price,
        cost=i.cost,
        is_taxable=bool(i.is_taxable),
        source=i.source or "manual",
        item_number=i.item_number or "",
        size=i.size or "",
        case_size=i.case_size,
        # Read the cents column directly: the DollarView maps NULL
        # to 0.0, but the API contract wants null = "not tracked".
        case_cost=(
            None if i.case_cost_cents is None
            else i.case_cost_cents / 100.0
        ),
        case_discount=(
            None if i.case_discount_cents is None
            else i.case_discount_cents / 100.0
        ),
        is_ebt=bool(i.is_ebt),
        product_id=i.product_id,
    )


def _product_row(p: Product) -> UniversalProductRow:
    return UniversalProductRow(
        id=p.id, gtin=p.gtin, name=p.name or "", brand=p.brand or "",
        size=p.size or "", nacs_code=p.nacs_code or "",
        is_verified=bool(p.is_verified),
    )


def _import_response(r: ImportReport) -> ModisoftImportResponse:
    return ModisoftImportResponse(
        applied=r.applied, rows_read=r.rows_read,
        items_new=r.items_new, items_updated=r.items_updated,
        items_unchanged=r.items_unchanged, items_skipped=r.items_skipped,
        matched_other_spelling=r.matched_other_spelling,
        products_new=r.products_new, products_known=r.products_known,
        store_codes=r.store_codes,
        departments_new=r.departments_new,
        columns_used=r.columns_used, columns_ignored=r.columns_ignored,
        issues=[
            ImportIssueRow(
                code=code, count=issue.count,
                examples=[
                    ImportIssueExample(line=line, scan_code=scan)
                    for line, scan in issue.examples
                ],
            )
            for code, issue in r.issues.items()
        ],
    )


# ── Vendors ────────────────────────────────────────────────


@router.get("/vendors", response_model=VendorListResponse)
def list_vendors_route(
    with_invoices: bool = Query(False),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorListResponse:
    sid = resolve_store_scope(claims)
    _require_picker(claims)
    return VendorListResponse(
        vendors=[
            _vendor_row(v, count)
            for v, count in list_vendors(db, sid, with_invoices=with_invoices)
        ],
    )


@router.post("/vendors", response_model=VendorResponse, status_code=201)
def create_vendor_route(
    body: VendorWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        vendor = create_vendor(db, sid, body.model_dump())
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_vendor",
        target_type="vendor", target_id=str(vendor.id),
        summary=f"vendor {vendor.name}",
    )
    db.commit()
    return VendorResponse(vendor=_vendor_row(vendor, 0))


@router.put("/vendors/{vendor_id}", response_model=VendorResponse)
def update_vendor_route(
    vendor_id: int = Path(..., ge=1),
    body: VendorUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> VendorResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        vendor = update_vendor(db, sid, vendor_id, body.model_dump())
    except CatalogNotFoundError:
        raise HTTPException(status_code=404, detail="Vendor not found")
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    from sqlalchemy import func
    item_count = (
        db.query(func.count(PriceBookItem.id))
          .filter(
              PriceBookItem.vendor_id == vendor.id,
              PriceBookItem.is_active.is_(True),
          )
          .scalar()
    ) or 0
    audit_operator(
        db, claims, action="update_vendor",
        target_type="vendor", target_id=str(vendor.id),
        summary=f"vendor {vendor.name} updated",
    )
    db.commit()
    return VendorResponse(vendor=_vendor_row(vendor, int(item_count)))


@router.delete("/vendors/{vendor_id}", response_model=OkResponse)
def delete_vendor_route(
    vendor_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "delete")
    try:
        vendor = delete_vendor(db, sid, vendor_id)
    except CatalogNotFoundError:
        raise HTTPException(status_code=404, detail="Vendor not found")
    audit_operator(
        db, claims, action="delete_vendor",
        target_type="vendor", target_id=str(vendor.id),
        summary=f"vendor {vendor.name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


# ── Price-book items ───────────────────────────────────────


@router.get("/items", response_model=ItemListResponse)
def list_items_route(
    q: str = Query("", max_length=160),
    department_id: int | None = Query(None, ge=1),
    vendor_id: int | None = Query(None, ge=1),
    sort: str = Query("", description="name, code, price or cost; empty = name A→Z."),
    dir: str = Query("asc", pattern=SORT_DIR_PATTERN),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    query = items_query(
        db, sid, q=q, department_id=department_id,
        vendor_id=vendor_id,
        sort=sort, direction=dir,
    )
    payload = paginate(query, pagination, adapter=_item_row)
    return ItemListResponse(
        rows=payload["rows"],
        total=payload["total"],
        page=payload["page"],
        total_pages=payload["total_pages"],
    )


@router.post("/items", response_model=ItemResponse, status_code=201)
def create_item_route(
    body: ItemWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        item = create_item(db, sid, body.model_dump())
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_price_book_item",
        target_type="price_book_item", target_id=str(item.id),
        summary=f"item {item.pos_code} {item.name} ${item.price:,.2f}",
    )
    db.commit()
    return ItemResponse(item=_item_row(item))


@router.put("/items/{item_id}", response_model=ItemResponse)
def update_item_route(
    item_id: int = Path(..., ge=1),
    body: ItemUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        item = update_item(db, sid, item_id, body.model_dump())
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="update_price_book_item",
        target_type="price_book_item", target_id=str(item.id),
        summary=f"item {item.pos_code} {item.name} updated",
    )
    db.commit()
    return ItemResponse(item=_item_row(item))


@router.delete("/items/{item_id}", response_model=OkResponse)
def delete_item_route(
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "delete")
    try:
        item = delete_item(db, sid, item_id)
    except CatalogNotFoundError:
        raise HTTPException(status_code=404, detail="Item not found")
    audit_operator(
        db, claims, action="delete_price_book_item",
        target_type="price_book_item", target_id=str(item.id),
        summary=f"item {item.pos_code} {item.name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


# ── Universal products + import ────────────────────────────


@router.get("/products/lookup", response_model=ScanLookupResponse)
def lookup_product_route(
    code: str = Query(..., min_length=1, max_length=64),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ScanLookupResponse:
    sid = resolve_store_scope(claims)
    _require_picker(claims)
    found = lookup_scan_code(db, sid, code)
    return ScanLookupResponse(
        code=found.code.raw, kind=found.code.kind, gtin=found.code.gtin,
        note=found.code.note,
        item=_item_row(found.item) if found.item is not None else None,
        product=(
            _product_row(found.product) if found.product is not None else None
        ),
    )


@router.post("/import/modisoft", response_model=ModisoftImportResponse)
def import_modisoft_route(
    body: ModisoftImportRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ModisoftImportResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    data = decode_base64(
        body.content_base64, detail="Could not read the uploaded file.",
    )
    try:
        report = run_import(
            db, sid, data, apply=body.apply,
            update_existing=body.update_existing,
        )
    except ImportFileError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    if not body.apply:
        db.rollback()
        return _import_response(report)
    audit_operator(
        db, claims, action="import_price_book",
        target_type="price_book", target_id=str(sid),
        summary=(
            f"Modisoft price book: {report.items_new} new, "
            f"{report.items_updated} updated, "
            f"{len(report.departments_new)} departments added"
        ),
    )
    db.commit()
    return _import_response(report)


# ── Purchase invoices ──────────────────────────────────────


def _invoice_row(inv: PurchaseInvoice, *, with_lines: bool = False):
    base = dict(
        id=inv.id,
        vendor_id=int(inv.vendor_id),
        vendor_name=(inv.vendor.name or "") if inv.vendor else "",
        invoice_number=inv.invoice_number or "",
        invoice_date=inv.invoice_date.isoformat(),
        due_date=inv.due_date.isoformat() if inv.due_date else None,
        subtotal=inv.subtotal,
        tax=inv.tax,
        other=inv.other,
        total=inv.total_cents / 100.0,
        status=inv.status or "open",
        paid_on=inv.paid_on.isoformat() if inv.paid_on else None,
        notes=inv.notes or "",
        paid_from_register=bool(inv.paid_from_register),
        line_count=len(inv.lines),
    )
    if not with_lines:
        return InvoiceRow(**base)
    return InvoiceDetail(
        **base,
        lines=[
            InvoiceLineRow(
                id=line.id,
                item_id=line.item_id,
                item_name=(line.item.name or "") if line.item else "",
                item_pos_code=(
                    (line.item.pos_code or "") if line.item else ""
                ),
                description=line.description or "",
                quantity=float(line.quantity or 0),
                unit_cost=line.unit_cost,
                line_total=line.line_total,
            )
            for line in inv.lines
        ],
    )


def _invoice_dates_or_422(body) -> dict:
    """Convert the request's YYYY-MM-DD strings to date objects,
    dropping unset fields so the Service's PATCH semantics hold."""
    out = body.model_dump(exclude_unset=False)
    if out.get("invoice_date") is not None:
        out["invoice_date"] = parse_iso_day(
            out["invoice_date"], field="invoice_date",
        )
    if out.get("due_date") is not None:
        out["due_date"] = parse_iso_day(out["due_date"], field="due_date")
    elif not getattr(body, "clear_due_date", False):
        out.pop("due_date", None)
    out.pop("clear_due_date", None)
    if "paid_on" not in body.model_fields_set:
        out.pop("paid_on", None)
    if out.get("paid_on") is not None:
        out["paid_on"] = parse_iso_day(out["paid_on"], field="paid_on")
    if out.get("lines") is not None:
        out["lines"] = [dict(line) for line in out["lines"]]
    return out


@router.get("/invoices", response_model=InvoiceListResponse)
def list_invoices_route(
    q: str = Query("", max_length=60),
    vendor_id: int | None = Query(None, ge=1),
    status: str | None = Query(None, pattern="^(open|paid)$"),
    sort: str = Query("", description="number, date, due, status or total; empty = newest first."),
    dir: str = Query("desc", pattern=SORT_DIR_PATTERN),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "read")
    payload = paginate(
        invoices_query(
            db, sid, vendor_id=vendor_id, status=status, q=q,
            sort=sort, direction=dir,
        ),
        pagination,
        adapter=_invoice_row,
    )
    return InvoiceListResponse(
        rows=payload["rows"],
        total=payload["total"],
        page=payload["page"],
        total_pages=payload["total_pages"],
    )


@router.get("/invoices/{invoice_id}", response_model=InvoiceResponse)
def get_invoice_route(
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "read")
    invoice = (
        db.query(PurchaseInvoice)
          .filter_by(id=invoice_id, store_id=sid)
          .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return InvoiceResponse(
        invoice=_invoice_row(invoice, with_lines=True),
        items_cost_updated=0,
    )


@router.post("/invoices", response_model=InvoiceResponse, status_code=201)
def create_invoice_route(
    body: InvoiceWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "create")
    try:
        invoice, updated = create_invoice(
            db, sid, _invoice_dates_or_422(body),
            created_by=int(claims["sub"]),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice.id),
        summary=(
            f"invoice {invoice.invoice_number} "
            f"({(invoice.vendor.name or '') if invoice.vendor else ''}) "
            f"${invoice.total_cents / 100.0:,.2f}"
        ),
    )
    db.commit()
    return InvoiceResponse(
        invoice=_invoice_row(invoice, with_lines=True),
        items_cost_updated=updated,
    )


@router.put("/invoices/{invoice_id}", response_model=InvoiceResponse)
def update_invoice_route(
    invoice_id: int = Path(..., ge=1),
    body: InvoiceUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> InvoiceResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "update")
    try:
        invoice, updated = update_invoice(
            db, sid, invoice_id, _invoice_dates_or_422(body),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="update_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice.id),
        summary=f"invoice {invoice.invoice_number} updated",
    )
    db.commit()
    return InvoiceResponse(
        invoice=_invoice_row(invoice, with_lines=True),
        items_cost_updated=updated,
    )


@router.delete(
    "/invoices/{invoice_id}", response_model=None,
    responses={200: {"model": OkResponse}},
)
def delete_invoice_route(
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict:
    sid = resolve_store_scope(claims)
    require_permission(claims, "purchases", "delete")
    try:
        invoice = delete_invoice(db, sid, invoice_id)
    except CatalogNotFoundError:
        raise HTTPException(status_code=404, detail="Invoice not found")
    audit_operator(
        db, claims, action="delete_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice_id),
        summary=f"invoice {invoice.invoice_number} deleted",
    )
    db.commit()
    return {"ok": True}
