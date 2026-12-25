"""RetailPL — Controllers.

  GET  /retail-pl?from=&to=          the statement for any dates
  GET  /retail-pl/entries?from=&to=  what a person typed, and the picker
  POST /retail-pl/entries            type an amount
  PUT  /retail-pl/entries/{id}       change it
  DELETE /retail-pl/entries/{id}     take it off
  PUT  /retail-pl/figures            change an automatic figure
  PUT  /retail-pl/bank-lines/{slug}  count a bank category, or not

On the P&L's own rights (``monthly.read`` / ``monthly.update``): who may
see one profit and loss may see the other.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import resolve_period, store_local_today
from api.Core.Database import get_db
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    require_permission, resolve_store_scope,
)
from api.Modules.RetailPL.Requests import (
    RetailPLBankLineRequest, RetailPLChecks, RetailPLDayAmount,
    RetailPLEntriesResponse, RetailPLEntryRequest, RetailPLEntryRow,
    RetailPLFigureRequest, RetailPLFuel, RetailPLFuelGrade, RetailPLLeftOut,
    RetailPLLine, RetailPLNamedLine, RetailPLOption, RetailPLResponse,
)
from api.Modules.RetailPL.Services import (
    MAX_DAYS, RetailPLError, automatic_pl, retail_pl,
)
from api.Modules.RetailPL.Services.entries import (
    delete_entry, entries_between, entry_options, named_category,
    save_entry, set_bank_line,
)
from api.Modules.RetailPL.Services.figures import set_figure
from api.Modules.RetailPL.Services.money import categories
from api.Modules.RetailPL.Services.shapes import DayAmount, FuelPart, Line

router = APIRouter(prefix="/retail-pl", tags=["retail-pl"])


def _lines(lines: list[Line]) -> list[RetailPLLine]:
    return [
        RetailPLLine(
            key=line.key, name=line.name, amount_cents=line.amount_cents,
            source=line.source,
            count=line.count, auto_cents=line.auto_cents,
        )
        for line in lines
    ]


def _fuel(part: FuelPart | None) -> RetailPLFuel | None:
    if part is None:
        return None
    return RetailPLFuel(
        gallons=part.gallons, sales_cents=part.sales_cents,
        no_cost_sales_cents=part.no_cost_sales_cents,
        no_cost_gallons=part.no_cost_gallons,
        cost_cents=part.cost_cents, bought_cents=part.bought_cents,
        has_invoices=part.has_invoices,
        auto_cost_cents=part.auto_cost_cents,
        over_short_gallons=part.over_short_gallons,
        over_short_cents=part.over_short_cents,
        profit_cents=part.profit_cents,
        grades=[
            RetailPLFuelGrade(
                name=g.name, gallons=g.gallons, sales_cents=g.sales_cents,
                cost_cents=g.cost_cents, no_cost_gallons=g.no_cost_gallons,
            )
            for g in part.grades
        ],
    )


def _days(rows: list[DayAmount]) -> list[RetailPLDayAmount]:
    return [
        RetailPLDayAmount(
            day=r.day.isoformat(), name=r.name, gallons=r.gallons,
            amount_cents=r.amount_cents,
        )
        for r in rows
    ]


def _dates(
    db: Session, store_id: int, raw_from: str | None, raw_to: str | None,
) -> tuple[date, date]:
    """The dates asked for, at most a year; none = this month so far."""
    start, end = resolve_period(
        raw_from, raw_to, today=store_local_today(db, store_id),
    )
    if (end - start).days >= MAX_DAYS:
        raise HTTPException(
            status_code=422, detail="Pick at most one year.",
        )
    return start, end


@router.get("", response_model=RetailPLResponse)
def retail_pl_route(
    raw_from: str | None = Query(None, alias="from", max_length=10),
    raw_to: str | None = Query(None, alias="to", max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> RetailPLResponse:
    """The store's retail profit and loss, worked out from its books
    (at most a year). No dates = this month so far."""
    require_permission(claims, "monthly", "read")
    store_id = resolve_store_scope(claims)
    start, end = _dates(db, store_id, raw_from, raw_to)
    pl = retail_pl(db, store_id, start, end)
    c = pl.checks
    return RetailPLResponse(
        d_from=start.isoformat(), d_to=end.isoformat(),
        days=pl.days, days_in_book=pl.days_in_book,
        sales=_lines(pl.sales), cost=_lines(pl.cost), fuel=_fuel(pl.fuel),
        other_income=_lines(pl.other_income), expenses=_lines(pl.expenses),
        sales_cents=pl.sales_cents, cost_cents=pl.cost_cents,
        store_profit_cents=pl.store_profit_cents,
        fuel_profit_cents=pl.fuel_profit_cents,
        other_income_cents=pl.other_income_cents,
        gross_profit_cents=pl.gross_profit_cents,
        expenses_cents=pl.expenses_cents, cash_counted=pl.cash_counted,
        cash_over_short_cents=pl.cash_over_short_cents,
        lottery_over_short_cents=pl.lottery_over_short_cents,
        over_short_cents=pl.over_short_cents,
        net_profit_cents=pl.net_profit_cents,
        left_out=[
            RetailPLLeftOut(
                key=x.key, name=x.name, amount_cents=x.amount_cents,
                reason=x.reason,
                bank=x.bank,
            )
            for x in pl.left_out
        ],
        checks=RetailPLChecks(
            register_days_not_in_book=[
                d.isoformat() for d in c.register_days_not_in_book
            ],
            days_not_closed=[d.isoformat() for d in c.days_not_closed],
            fuel_days_differ=_days(c.fuel_days_differ),
            fuel_below_empty=c.fuel_below_empty,
            fuel_big_sticks=_days(c.fuel_big_sticks),
            fuel_sold_missing=_days(c.fuel_sold_missing),
            fuel_not_set_up=c.fuel_not_set_up,
            pass_through_in_sales=[
                RetailPLNamedLine(key=x.key, name=x.name)
                for x in c.pass_through_in_sales
            ],
            no_goods_cost=c.no_goods_cost,
            bank_on_monthly=c.bank_on_monthly,
            bank_rows_without_category=c.bank_rows_without_category,
        ),
    )


# ── Money typed by hand ────────────────────────────────────────


@router.get("/entries", response_model=RetailPLEntriesResponse)
def entries_route(
    raw_from: str | None = Query(None, alias="from", max_length=10),
    raw_to: str | None = Query(None, alias="to", max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> RetailPLEntriesResponse:
    """What a person typed on these dates, newest first, and what an
    amount can be for."""
    require_permission(claims, "monthly", "read")
    store_id = resolve_store_scope(claims)
    start, end = _dates(db, store_id, raw_from, raw_to)
    names = categories(db, store_id)
    return RetailPLEntriesResponse(
        rows=[
            RetailPLEntryRow(
                id=row.id, day=row.day.isoformat(), slug=row.slug,
                name=names[row.slug].name if row.slug in names else "",
                amount_cents=row.amount_cents, note=row.note,
            )
            for row in entries_between(db, store_id, start, end)
        ],
        options=[
            RetailPLOption(
                slug=o.slug, name=o.name,
                section=o.section,
            )
            for o in entry_options(db, store_id)
        ],
    )


def _save(
    db: Session, claims: dict[str, Any], body: RetailPLEntryRequest,
    entry_id: int | None,
) -> OkResponse:
    require_permission(claims, "monthly", "update")
    store_id = resolve_store_scope(claims)
    try:
        slug, made = named_category(db, store_id, body.slug, body.new_name or "")
        row, name = save_entry(
            db, store_id, day=body.day, slug=slug,
            cents=body.amount_cents, note=body.note,
            user_id=int(claims["sub"]), entry_id=entry_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RetailPLError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if made is not None:
        # The same line in the log as one made on Setup → Categories.
        audit_operator(
            db, claims, action="monthly_category_create",
            target_type="monthly_pl_category", target_id=str(made.id),
            target_label=str(made.name)[:160],
            summary=f"section={made.section}",
        )
    audit_operator(
        db, claims, action="retail_pl_entry_save",
        target_type="retail_pl_entry", target_id=str(row.id),
        summary=(
            f"{'Added' if entry_id is None else 'Changed'} on the Retail "
            f"P&L: {name}, {row.day.isoformat()}, "
            f"${row.amount_cents / 100:,.2f}"
        ),
    )
    db.commit()
    return OkResponse(ok=True)


@router.post("/entries", response_model=OkResponse, status_code=201)
def add_entry_route(
    body: RetailPLEntryRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Type an amount on the statement: the rent, a fuel bill."""
    return _save(db, claims, body, None)


@router.put("/entries/{entry_id}", response_model=OkResponse)
def change_entry_route(
    body: RetailPLEntryRequest,
    entry_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    return _save(db, claims, body, entry_id)


@router.delete("/entries/{entry_id}", response_model=OkResponse)
def delete_entry_route(
    entry_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    require_permission(claims, "retail_pl", "delete")
    store_id = resolve_store_scope(claims)
    try:
        row = delete_entry(db, store_id, entry_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit_operator(
        db, claims, action="retail_pl_entry_delete",
        target_type="retail_pl_entry", target_id=str(entry_id),
        summary=(
            f"Deleted from the Retail P&L: {row.slug}, "
            f"{row.day.isoformat()}, ${row.amount_cents / 100:,.2f}"
        ),
    )
    db.commit()
    return OkResponse(ok=True)


@router.put("/figures", response_model=OkResponse)
def figure_route(
    body: RetailPLFigureRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Change a figure that filled itself, for one month; the store's
    own then counts. No amount goes back to the automatic one."""
    require_permission(claims, "monthly", "update")
    store_id = resolve_store_scope(claims)
    try:
        name = set_figure(
            db, store_id, month=body.month, key=body.key,
            cents=body.amount_cents, user_id=int(claims["sub"]),
            work_out=lambda a, b: automatic_pl(
                db, store_id, a, b, lines_only=True,
            ),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RetailPLError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    to = (
        "back to automatic" if body.amount_cents is None
        else f"${body.amount_cents / 100:,.2f}"
    )
    audit_operator(
        db, claims, action="retail_pl_figure",
        target_type="retail_pl_line", target_id=body.key,
        summary=f"Retail P&L {body.month.strftime('%Y-%m')}: {name}, {to}",
    )
    db.commit()
    return OkResponse(ok=True)


@router.put("/bank-lines/{slug}", response_model=OkResponse)
def bank_line_route(
    body: RetailPLBankLineRequest,
    slug: str = Path(..., min_length=1, max_length=60),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Count one bank category on the statement, or leave it out
    because the books already hold that money."""
    require_permission(claims, "monthly", "update")
    store_id = resolve_store_scope(claims)
    try:
        name = set_bank_line(
            db, store_id, slug, body.counted, user_id=int(claims["sub"]),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit_operator(
        db, claims, action="retail_pl_bank_line",
        target_type="bank_category", target_id=slug,
        summary=f"Retail P&L: {name} {'counted' if body.counted else 'left out'}",
    )
    db.commit()
    return OkResponse(ok=True)


__all__ = ["router"]
