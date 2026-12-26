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
                                  &category_id=&price_group_id=
                                  &page=&per_page=)
  GET  /items/{id}               one item, for its page
  GET  /items/{id}/changes       its price history, newest first
  POST /items                    create item (a deleted one of that
                                 scan code comes back)
  PUT  /items/{id}               update item
  DELETE /items/{id}             delete item (past figures stay)
  GET / POST / PUT / DELETE      a store's own item categories
       /categories
  POST /categories/{id}/items    put items in it, take items out
                                 ({add, remove})
  GET / POST / PUT / DELETE      items that share one price; a price
       /price-groups             on the PUT is every item's
  POST /price-groups/{id}/items  the same for a group; an item that
                                 joins takes its price ({price} when
                                 the group has none yet)
  GET  /products/lookup?code=    what a scanned code is: this store's
                                 item and/or the shared product
                                 (fills the item form). Read-only.
  GET  /items/{id}/purchases     every time it was bought
  POST /items/{id}/price         a price decided on Prices to check
                                 ({price}; null = the one it has stays)
  GET  /items/{id}/stock         how many are left
  POST /items/{id}/count         how many are on the shelf now
  DELETE /items/{id}/count       stop following its stock
  GET  /price-checks             costs that went up, and prices to
                                 change at the register
  GET  /stock                    every counted item
                                 (?q=&department_id=&low=1)
  POST /import/modisoft          check (apply=false) or import a
                                 Modisoft price book export (.xlsx)
  GET  /invoices                 paginated invoice list
                                 (?q=&vendor_id=&status=)
  GET  /invoices/{id}            invoice detail with lines
  POST /invoices                 create invoice; its items cost what
                                 it says from its date on
  PUT  /invoices/{id}            update invoice / replace lines
  DELETE /invoices/{id}          delete invoice

The stock and Prices to check routes are in ``stock.py``.

Cashiers (employees) hold catalog.read so they can look items up;
catalog management (create/update) needs admin rights, and deleting
the Delete box, which a store holds only once the platform turns it
on (``admin_modules.ADMIN_OFF_BY_DEFAULT``). Every
mutation records an operator-audit row (invariant #7).
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator, operator_display_name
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
    ItemCategory,
    PriceBookItem,
    PriceBookItemChange,
    PriceGroup,
    Product,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    Vendor,
)
from api.Modules.Catalog.Requests import (
    CategoryListResponse,
    CategoryResponse,
    CategoryRow,
    GroupItemsRequest,
    InvoiceDetail,
    InvoiceLineRow,
    InvoiceListResponse,
    InvoiceResponse,
    InvoiceRow,
    InvoiceUpdateRequest,
    InvoiceWriteRequest,
    ItemChangeListResponse,
    ItemChangeRow,
    ItemListResponse,
    ItemPurchaseListResponse,
    ItemPurchaseRow,
    ItemResponse,
    ItemRow,
    ItemUpdateRequest,
    ItemWriteRequest,
    ImportIssueExample,
    ImportIssueRow,
    ListItemsRequest,
    ModisoftImportRequest,
    ModisoftImportResponse,
    NameRequest,
    PriceGroupListResponse,
    PriceGroupResponse,
    PriceGroupRow,
    PriceGroupUpdateRequest,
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
    live_item,
    live_invoice, update_invoice,
    update_item,
    update_vendor,
)
from api.Core.Money import to_cents
from api.Modules.Catalog.Services.barcodes import shown_code
from api.Modules.Catalog.Services.errors import (
    CountQuestion, GroupPriceQuestion,
)
from api.Modules.Catalog.Services.invoices import Saved
from api.Modules.Catalog.Services.item_costs import purchases_query
from api.Modules.Catalog.Services.item_lists import (
    add_row,
    change_group_items,
    change_items,
    delete_row,
    find_row,
    group_price,
    item_count,
    list_rows,
    price_group,
    rename_row,
)
from api.Modules.Catalog.Services.modisoft_import import (
    ImportFileError,
    ImportReport,
    run_import,
)
from api.Modules.Catalog.Services.price_checks import look_at
from api.Modules.Catalog.Services.prices import By, changes_query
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


def _dollars(cents: int | None) -> float | None:
    return None if cents is None else cents / 100.0


def _item_row(i: PriceBookItem) -> ItemRow:
    return ItemRow(
        id=i.id,
        pos_code=i.pos_code or "",
        name=i.name or "",
        receipt_name=i.receipt_name or "",
        department_id=i.department_id,
        department_name=(i.department.name or "") if i.department else "",
        category_id=i.category_id,
        category_name=i.category.name if i.category else "",
        price_group_id=i.price_group_id,
        price_group_name=i.price_group.name if i.price_group else "",
        vendor_id=i.vendor_id,
        vendor_name=(i.vendor.name or "") if i.vendor else "",
        item_number=i.item_number or "",
        size=i.size or "",
        unit_of_measure=i.unit_of_measure or "each",
        price=i.price,
        price_required=bool(i.price_required),
        return_price=_dollars(i.return_price_cents),
        cost=i.cost,
        case_size=i.case_size,
        # The cents columns directly: the DollarView maps NULL to 0.0,
        # but null means "not tracked" here.
        case_cost=_dollars(i.case_cost_cents),
        case_discount=_dollars(i.case_discount_cents),
        case_rebate=_dollars(i.case_rebate_cents),
        margin_goal=i.margin_goal,
        is_taxable=i.is_taxable,
        is_ebt=i.is_ebt,
        is_discountable=i.is_discountable,
        min_age=i.min_age,
        nacs_code=i.nacs_code,
        taxed=(
            i.is_taxable if i.is_taxable is not None
            else bool(i.department.is_taxable) if i.department else None
        ),
        quantity_allowed=bool(i.quantity_allowed),
        quantity_required=bool(i.quantity_required),
        linked_item_id=i.linked_item_id,
        linked_item_code=i.linked_item.pos_code if i.linked_item else "",
        linked_item_name=i.linked_item.name if i.linked_item else "",
        is_for_sale=bool(i.is_for_sale),
        stock_min=i.stock_min,
        pack_of_item_id=i.pack_of_item_id,
        pack_of_code=i.pack_of.pos_code if i.pack_of else "",
        pack_of_name=i.pack_of.name if i.pack_of else "",
        pack_units=i.pack_units,
        register_price=(
            _dollars(i.register_price_cents)
            if i.register_price_at is not None and not i.price_required
            and i.register_price_cents != i.price_cents else None
        ),
        price_to_check=look_at(i),
        source=i.source or "manual",
        product_id=i.product_id,
    )


def product_row(p: Product) -> UniversalProductRow:
    return UniversalProductRow(
        id=p.id, code=shown_code(p.gtin), name=p.name or "",
        size=p.size or "", is_verified=bool(p.is_verified),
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
    category_id: int | None = Query(None, ge=1),
    price_group_id: int | None = Query(None, ge=1),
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
        vendor_id=vendor_id, category_id=category_id,
        price_group_id=price_group_id,
        sort=sort, direction=dir,
    )
    payload = paginate(query, pagination, adapter=_item_row)
    return ItemListResponse(
        rows=payload["rows"],
        total=payload["total"],
        page=payload["page"],
        total_pages=payload["total_pages"],
    )


@router.get("/items/{item_id}", response_model=ItemResponse)
def get_item_route(
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    try:
        return ItemResponse(item=_item_row(live_item(db, sid, item_id)))
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/items/{item_id}/changes", response_model=ItemChangeListResponse)
def item_changes_route(
    item_id: int = Path(..., ge=1),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemChangeListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")

    def row(c: PriceBookItemChange) -> ItemChangeRow:
        return ItemChangeRow(
            id=c.id, changed_at=c.changed_at.isoformat(),
            price=c.price_cents / 100.0, cost=c.cost_cents / 100.0,
            source=c.source, user_name=c.user_name,
        )

    payload = paginate(changes_query(db, sid, item_id), pagination, adapter=row)
    return ItemChangeListResponse(
        rows=payload["rows"], total=payload["total"],
        page=payload["page"], total_pages=payload["total_pages"],
    )


@router.get("/items/{item_id}/purchases", response_model=ItemPurchaseListResponse)
def item_purchases_route(
    item_id: int = Path(..., ge=1),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemPurchaseListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    require_permission(claims, "purchases", "read")

    def row(line: PurchaseInvoiceLine) -> ItemPurchaseRow:
        bill = line.invoice
        return ItemPurchaseRow(
            id=line.id, invoice_id=bill.id,
            invoice_number=bill.invoice_number,
            invoice_date=bill.invoice_date.isoformat(),
            vendor_name=bill.vendor.name if bill.vendor else "",
            quantity=float(line.quantity or 0), buy_unit=line.buy_unit,
            units_per_case=line.units_per_case,
            is_return=bool(line.is_return), unit_cost=line.unit_cost,
            line_total=line.line_total,
            cost_of_one=(
                round(line.line_total / line.units, 2) if line.units else 0.0
            ),
        )

    payload = paginate(purchases_query(db, sid, item_id), pagination, adapter=row)
    return ItemPurchaseListResponse(
        rows=payload["rows"], total=payload["total"],
        page=payload["page"], total_pages=payload["total_pages"],
    )


def _item_conflict(exc: CatalogConflictError) -> HTTPException:
    """A question to the person carries what the page asks with."""
    if isinstance(exc, CountQuestion):
        return HTTPException(status_code=409, detail={
            "code": "counted_same_day", "message": str(exc), "item": exc.item,
            "more": exc.more,
        })
    if isinstance(exc, GroupPriceQuestion):
        return HTTPException(status_code=409, detail={
            "code": "price_group", "message": str(exc),
            "group": exc.group, "count": exc.count,
        })
    return HTTPException(status_code=409, detail=str(exc))


@router.post("/items", response_model=ItemResponse, status_code=201)
def create_item_route(
    body: ItemWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        item = create_item(
            db, sid, body.model_dump(),
            by=By(name=operator_display_name(claims)),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise _item_conflict(exc)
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
        item = update_item(
            db, sid, item_id, body.model_dump(exclude_unset=True),
            by=By(name=operator_display_name(claims)),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise _item_conflict(exc)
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


# ── Categories and price groups ────────────────────────────


def _category_row(db: Session, row: ItemCategory, count: int) -> CategoryRow:
    return CategoryRow(id=row.id, name=row.name, item_count=count)


def _group_row(db: Session, row: PriceGroup, count: int) -> PriceGroupRow:
    return PriceGroupRow(
        id=row.id, name=row.name, item_count=count,
        price=_dollars(group_price(db, row.id)) if count else None,
    )


@router.get("/categories", response_model=CategoryListResponse)
def list_categories_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    return CategoryListResponse(categories=[
        _category_row(db, row, count) for row, count in list_rows(db, sid, ItemCategory)
    ])


@router.post("/categories", response_model=CategoryResponse, status_code=201)
def create_category_route(
    body: NameRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = add_row(db, sid, ItemCategory, body.name)
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_item_category",
        target_type="item_category", target_id=str(row.id),
        summary=f"category {row.name}",
    )
    db.commit()
    return CategoryResponse(category=_category_row(db, row, 0))


@router.put("/categories/{row_id}", response_model=CategoryResponse)
def update_category_route(
    body: NameRequest,
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = rename_row(db, sid, ItemCategory, row_id, body.name)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="update_item_category",
        target_type="item_category", target_id=str(row.id),
        summary=f"category {row.name}",
    )
    db.commit()
    return CategoryResponse(category=_category_row(db, row, item_count(db, row)))


@router.post("/categories/{row_id}/items", response_model=CategoryResponse)
def change_category_items_route(
    body: ListItemsRequest,
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> CategoryResponse:
    """Put items in the category and take others out, in one go."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = find_row(db, sid, ItemCategory, row_id)
        added, removed = change_items(
            db, row, add=body.add, remove=body.remove,
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_operator(
        db, claims, action="change_category_items",
        target_type="item_category", target_id=str(row.id),
        summary=f"category {row.name}: {added} items in, {removed} out",
    )
    db.commit()
    return CategoryResponse(category=_category_row(db, row, item_count(db, row)))


@router.delete("/categories/{row_id}", response_model=OkResponse)
def delete_category_route(
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Its items stay, with none."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "delete")
    try:
        row = delete_row(db, sid, ItemCategory, row_id)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_operator(
        db, claims, action="delete_item_category",
        target_type="item_category", target_id=str(row_id),
        summary=f"category {row.name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


@router.get("/price-groups", response_model=PriceGroupListResponse)
def list_price_groups_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceGroupListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    return PriceGroupListResponse(price_groups=[
        _group_row(db, row, count) for row, count in list_rows(db, sid, PriceGroup)
    ])


@router.post("/price-groups", response_model=PriceGroupResponse, status_code=201)
def create_price_group_route(
    body: NameRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceGroupResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = add_row(db, sid, PriceGroup, body.name)
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="create_price_group",
        target_type="price_group", target_id=str(row.id),
        summary=f"price group {row.name}",
    )
    db.commit()
    return PriceGroupResponse(price_group=_group_row(db, row, 0))


@router.put("/price-groups/{row_id}", response_model=PriceGroupResponse)
def update_price_group_route(
    body: PriceGroupUpdateRequest,
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceGroupResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = rename_row(db, sid, PriceGroup, row_id, body.name)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    summary = f"price group {row.name}"
    if body.price is not None:
        changed = price_group(
            db, row, to_cents(body.price),
            by=By(name=operator_display_name(claims)),
        )
        summary += f": ${body.price:,.2f} on {changed} items"
    audit_operator(
        db, claims, action="update_price_group",
        target_type="price_group", target_id=str(row.id),
        summary=summary,
    )
    db.commit()
    return PriceGroupResponse(price_group=_group_row(db, row, item_count(db, row)))


@router.post("/price-groups/{row_id}/items", response_model=PriceGroupResponse)
def change_price_group_items_route(
    body: GroupItemsRequest,
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceGroupResponse:
    """Put items in the group, at its price, and take others out."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    try:
        row = find_row(db, sid, PriceGroup, row_id)
        added, removed, priced = change_group_items(
            db, row, add=body.add, remove=body.remove,
            price_cents=None if body.price is None else to_cents(body.price),
            by=By(name=operator_display_name(claims)),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="change_price_group_items",
        target_type="price_group", target_id=str(row.id),
        summary=(
            f"price group {row.name}: {added} items in, {removed} out, "
            f"{priced} at a new price"
        ),
    )
    db.commit()
    return PriceGroupResponse(price_group=_group_row(db, row, item_count(db, row)))


@router.delete("/price-groups/{row_id}", response_model=OkResponse)
def delete_price_group_route(
    row_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Its items stay, with none."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "delete")
    try:
        row = delete_row(db, sid, PriceGroup, row_id)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_operator(
        db, claims, action="delete_price_group",
        target_type="price_group", target_id=str(row_id),
        summary=f"price group {row.name} deleted",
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
        code=found.code.raw, kind=found.code.kind,
        note=found.code.note,
        item=_item_row(found.item) if found.item is not None else None,
        product=(
            product_row(found.product) if found.product is not None else None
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
            by_name=operator_display_name(claims),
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


def _case_comes_to(item: PriceBookItem | None) -> float | None:
    """A case of it, the vendor's discount taken off."""
    if item is None or item.case_cost_cents is None:
        return None
    return _dollars(max(
        0, int(item.case_cost_cents) - int(item.case_discount_cents or 0),
    ))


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
                item_case_size=line.item.case_size if line.item else None,
                item_case_cost=_case_comes_to(line.item),
                description=line.description or "",
                buy_unit=line.buy_unit,
                units_per_case=line.units_per_case,
                is_return=bool(line.is_return),
                quantity=float(line.quantity or 0),
                unit_cost=line.unit_cost,
                line_total=line.line_total,
            )
            for line in inv.lines
        ],
    )


def _saved_response(db: Session, saved: Saved) -> InvoiceResponse:
    changed = (
        db.query(PriceBookItem).filter(
            PriceBookItem.id.in_(saved.cost_changed),
            PriceBookItem.is_active.is_(True),
        ).all() if saved.cost_changed else []
    )
    return InvoiceResponse(
        invoice=_invoice_row(saved.invoice, with_lines=True),
        items_cost_updated=len(changed),
        # The items of a price group are one price.
        prices_to_check=len({
            (item.price_group_id is None, item.price_group_id or item.id)
            for item in changed if look_at(item)
        }),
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
    try:
        invoice = live_invoice(db, sid, invoice_id)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return InvoiceResponse(
        invoice=_invoice_row(invoice, with_lines=True),
        items_cost_updated=0, prices_to_check=0,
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
        saved = create_invoice(
            db, sid, _invoice_dates_or_422(body),
            created_by=int(claims["sub"]),
            by_name=operator_display_name(claims),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise _item_conflict(exc)
    invoice = saved.invoice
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
    return _saved_response(db, saved)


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
        saved = update_invoice(
            db, sid, invoice_id, _invoice_dates_or_422(body),
            by_name=operator_display_name(claims),
        )
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except CatalogConflictError as exc:
        raise _item_conflict(exc)
    invoice = saved.invoice
    audit_operator(
        db, claims, action="update_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice.id),
        summary=f"invoice {invoice.invoice_number} updated",
    )
    db.commit()
    return _saved_response(db, saved)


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
        invoice = delete_invoice(
            db, sid, invoice_id, by_name=operator_display_name(claims),
        )
    except CatalogNotFoundError:
        raise HTTPException(status_code=404, detail="Invoice not found")
    audit_operator(
        db, claims, action="delete_purchase_invoice",
        target_type="purchase_invoice", target_id=str(invoice_id),
        summary=f"invoice {invoice.invoice_number} deleted",
    )
    db.commit()
    return {"ok": True}
