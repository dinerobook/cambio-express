"""Catalog — how many are left, and the prices worth a look.

  GET    /stock               every counted item (?q=&department_id=&low=1)
  GET    /items/{id}/stock    one item's shelf
  POST   /items/{id}/count    how many are on the shelf now
  DELETE /items/{id}/count    stop following it
  GET    /price-checks        costs that went up; prices to change at the
                              register
  POST   /items/{id}/price    the price a person decided on

Reading is ``catalog.read``, counting and pricing ``catalog.update``.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator, operator_display_name
from api.Core.Database import get_db
from api.Core.Money import to_cents, to_dollars
from api.Core.Pagination import PaginationParams, paginate_list, pagination_dep
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    require_permission, resolve_store_scope,
)
from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.Catalog.Requests import (
    AtRegisterRow, CostUpRow, CountedItem, CountRequest, DecidePriceRequest,
    ItemStockResponse, PackRow, PriceChecksResponse, StockListResponse,
    StockRow,
)
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)
from api.Modules.Catalog.Services.item_costs import pack_size
from api.Modules.Catalog.Services.items import live_item
from api.Modules.Catalog.Services.price_checks import (
    CostUp, at_the_register, costs_up, decide_price,
)
from api.Modules.Catalog.Services.prices import By, margin
from api.Modules.Catalog.Services.stock import (
    Stock, count_item, forget_counts, list_stock, needs_timezone, packs_of,
    sales_through, stock_of,
)

router = APIRouter(prefix="/catalog", tags=["catalog"])


def _item(db: Session, store_id: int, item_id: int) -> PriceBookItem:
    try:
        return live_item(db, store_id, item_id)
    except CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def _stock_row(stock: Stock) -> StockRow:
    item = stock.item
    return StockRow(
        item_id=int(item.id), pos_code=item.pos_code, name=item.name,
        department_name=item.department.name if item.department else "",
        on_hand=stock.on_hand, counted=float(stock.count.quantity),
        counted_at=stock.count.counted_at.isoformat(),
        counted_by=stock.count.user_name or "",
        received=round(stock.received, 3), sold=round(stock.sold, 3),
        stock_min=item.stock_min, is_low=stock.is_low,
        value=to_dollars(stock.value_cents),
    )


def _shelf(
    db: Session, store_id: int, item: PriceBookItem, stock: Stock | None,
) -> ItemStockResponse:
    """``item``'s shelf; ``stock`` = None while nobody counted it."""
    single = item if item.pack_of_item_id is None else item.pack_of
    return ItemStockResponse(
        item=CountedItem(
            item_id=int(single.id), pos_code=single.pos_code,
            name=single.name, case_size=single.case_size,
            packs=[
                PackRow(
                    item_id=int(pack.id), pos_code=pack.pos_code,
                    name=pack.name, units=pack_size(pack),
                )
                for pack in packs_of(db, single)
            ],
        ),
        stock=_stock_row(stock) if stock is not None else None,
        sales_through=_through(db, store_id),
        needs_timezone=needs_timezone(db, store_id),
    )


def _through(db: Session, store_id: int) -> str | None:
    day = sales_through(db, store_id)
    return day.isoformat() if day is not None else None


@router.get("/stock", response_model=StockListResponse)
def list_stock_route(
    q: str = Query("", max_length=160),
    department_id: int | None = Query(None, ge=1),
    low: bool = Query(False),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StockListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    rows, low_count = list_stock(
        db, sid, q=q, department_id=department_id, low=low,
    )
    payload = paginate_list(rows, pagination)
    return StockListResponse(
        rows=[_stock_row(row) for row in payload["rows"]],
        total=payload["total"], page=payload["page"],
        total_pages=payload["total_pages"],
        low_count=low_count,
        total_value=to_dollars(sum(row.value_cents for row in rows)),
        sales_through=_through(db, sid),
    )


@router.get("/items/{item_id}/stock", response_model=ItemStockResponse)
def item_stock_route(
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemStockResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    item = _item(db, sid, item_id)
    return _shelf(db, sid, item, stock_of(db, sid, item))


@router.post("/items/{item_id}/count", response_model=ItemStockResponse)
def count_item_route(
    body: CountRequest,
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ItemStockResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    item = _item(db, sid, item_id)
    try:
        stock = count_item(
            db, item, body.quantity, by_name=operator_display_name(claims),
        )
    except CatalogConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="count_price_book_item",
        target_type="price_book_item", target_id=str(stock.item.id),
        summary=(
            f"item {stock.item.pos_code} {stock.item.name}: "
            f"{body.quantity:g} counted"
        ),
    )
    db.commit()
    return _shelf(db, sid, item, stock)


@router.delete("/items/{item_id}/count", response_model=OkResponse)
def forget_counts_route(
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    item = _item(db, sid, item_id)
    if forget_counts(db, item):
        audit_operator(
            db, claims, action="stop_counting_price_book_item",
            target_type="price_book_item", target_id=str(item.id),
            summary=f"item {item.pos_code} {item.name}: stock not followed",
        )
    db.commit()
    return OkResponse(ok=True)


def _cost_up_row(row: CostUp) -> CostUpRow:
    item = row.item
    return CostUpRow(
        item_id=int(item.id), pos_code=item.pos_code, name=item.name,
        price_group_id=item.price_group_id,
        price_group_name=item.price_group.name if item.price_group else "",
        items=row.items, price=item.price, cost=item.cost,
        cost_was=to_dollars(row.cost_was),
        margin_was=margin(int(item.price_cents), int(item.price_cost_cents))
        if item.price_cost_cents else None,
        margin_goal=item.margin_goal,
    )


@router.get("/price-checks", response_model=PriceChecksResponse)
def price_checks_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PriceChecksResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "read")
    return PriceChecksResponse(
        costs_up=[_cost_up_row(row) for row in costs_up(db, sid)],
        at_register=[
            AtRegisterRow(
                item_id=int(item.id), pos_code=item.pos_code, name=item.name,
                items=items, price=item.price,
                register_price=to_dollars(item.register_price_cents),
            )
            for item, items in at_the_register(db, sid)
        ],
    )


@router.post("/items/{item_id}/price", response_model=OkResponse)
def decide_price_route(
    body: DecidePriceRequest,
    item_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "catalog", "update")
    item = _item(db, sid, item_id)
    decide_price(
        db, item, None if body.price is None else to_cents(body.price),
        By("check", operator_display_name(claims)),
    )
    audit_operator(
        db, claims, action="decide_price_book_price",
        target_type="price_book_item", target_id=str(item.id),
        summary=(
            f"item {item.pos_code} {item.name}: "
            + ("price kept at " if body.price is None else "price set to ")
            + f"${item.price:,.2f}"
        ),
    )
    db.commit()
    return OkResponse(ok=True)


__all__ = ["router"]
