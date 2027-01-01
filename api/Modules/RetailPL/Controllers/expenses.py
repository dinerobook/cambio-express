"""RetailPL — the Daily book's Expenses tab, and the names it uses.

  GET    /expenses?month=2026-12        a month's expenses and other income
  POST   /expenses                      add one
  PUT    /expenses/{id}                 change it
  DELETE /expenses/{id}                 delete it
  GET    /expenses/categories           the store's names (Setup → Chart of
                                        accounts → Expense categories)
  POST   /expenses/categories           add a name
  PUT    /expenses/categories/{id}      rename it
  DELETE /expenses/categories/{id}      take it out of the pickers
  GET    /expenses/starting-categories  the superadmin's names to tick
  POST   /expenses/starting-categories  add the ticked ones

Boxes: ``expenses`` for the tab, ``expense_categories`` for the names. A
name made where an expense is typed needs the names' box too.
"""
from __future__ import annotations

import calendar
import re
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import paper_day
from api.Core.Database import get_db
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import require_permission
from api.Modules.RetailPL.Controllers.scope import retail_store
from api.Modules.RetailPL.Models import RetailExpenseCategory
from api.Modules.RetailPL.Requests.expenses import (
    ExpenseBuiltInRow, ExpenseCategoriesResponse, ExpenseCategoryCreate,
    ExpenseCategoryRename, ExpenseCategoryRow, ExpenseCategorySaved,
    ExpenseChangeRequest,
    ExpenseOption, ExpenseRequest, ExpenseRow, ExpensesResponse,
    StartingCategoriesAdded, StartingCategoriesRequest,
    StartingCategoriesResponse, StartingCategoryRow,
)
from api.Modules.RetailPL.Services import entries
from api.Modules.RetailPL.Services import expense_categories as names
from api.Modules.RetailPL.Services.money import old_names
from api.Modules.RetailPL.Services.shapes import ChangedMeanwhile, RetailPLError
from api.Modules.Tenancy.Models import Store

router = APIRouter(prefix="/expenses", tags=["expenses"])

HOW = {"check": "check", "bank": "bank", "card": "card", "cash": "other cash"}


def _refusal(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ChangedMeanwhile):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


# ── The tab ────────────────────────────────────────────────────


def _month(raw: str) -> tuple[date, date]:
    if not re.fullmatch(r"[1-9]\d{3}-(0[1-9]|1[0-2])", raw):
        raise HTTPException(
            status_code=422, detail="Pick a month, like 2026-12.",
        )
    start = date(int(raw[:4]), int(raw[5:]), 1)
    last = calendar.monthrange(start.year, start.month)[1]
    return start, start.replace(day=last)


@router.get("", response_model=ExpensesResponse)
def expenses_route(
    month: str = Query(..., max_length=7),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ExpensesResponse:
    """What was typed for one month, newest first, and what an expense
    can be for."""
    store_id = retail_store(db, claims, ("expenses", "read"))
    start, end = _month(month)
    known = {c.slug: c for c in names.store_names(db, store_id)}
    typed = entries.entries_between(db, store_id, start, end)
    strays = {row.slug for row in typed} - {*names.BUILT_IN, *known}
    old = old_names(db, store_id, strays) if strays else {}

    def half(slug: str) -> Any:
        if slug in names.BUILT_IN:
            return names.BUILT_IN[slug][0]
        return known[slug].section if slug in known else names.EXPENSE

    return ExpensesResponse(
        rows=[
            ExpenseRow(
                id=row.id, day=row.day.isoformat(), section=half(row.slug),
                slug=row.slug,
                name=known[row.slug].name if row.slug in known
                else old.get(row.slug, ""),
                amount_cents=row.amount_cents,
                paid_by=row.paid_by,
                note=row.note, version=entries.version(row),
            )
            for row in typed
        ],
        options=[
            ExpenseOption(
                slug=o.slug, name=o.name,
                section=o.section,
            )
            for o in names.expense_options(db, store_id)
        ],
    )


def _audit_name(
    db: Session, claims: dict[str, Any], row: RetailExpenseCategory,
    action: str, summary: str,
) -> None:
    audit_operator(
        db, claims, action=action, target_type="expense_category",
        target_id=str(row.id), target_label=str(row.name)[:160],
        summary=summary[:500],
    )


def _save(
    db: Session, claims: dict[str, Any], body: ExpenseRequest,
    entry_id: int | None = None, version: str | None = None,
) -> OkResponse:
    store_id = retail_store(
        db, claims, ("expenses", "create" if entry_id is None else "update"),
    )
    if body.new_name.strip():
        require_permission(claims, "expense_categories", "update")
    said = entries.Said(
        section=body.section, day=paper_day(body.day, field="day"), cents=body.amount_cents,
        slug=body.slug, note=body.note, paid_by=body.paid_by,
    )
    try:
        row, made = entries.save_entry(
            db, store_id, said, user_id=int(claims["sub"]),
            entry_id=entry_id, seen_at=version, new_name=body.new_name,
        )
    except (LookupError, ChangedMeanwhile, RetailPLError) as exc:
        raise _refusal(exc) from exc
    if made is not None:
        _audit_name(
            db, claims, made, "expense_category_create",
            f"Added to {names.HALF[made.section]}: {made.name}",
        )
    audit_operator(
        db, claims, action="expense_save",
        target_type="expense", target_id=str(row.id),
        summary=(
            f"{'Added' if entry_id is None else 'Changed'}: "
            f"{_words(db, row)}"
        )[:500],
    )
    db.commit()
    return OkResponse(ok=True)


def _words(db: Session, row: Any) -> str:
    how = f", {HOW[row.paid_by]}" if row.paid_by in HOW else ""
    return (
        f"{entries.said_name(db, row.slug)}, "
        f"{row.day.isoformat()}, ${row.amount_cents / 100:,.2f}{how}"
    )


@router.post("", response_model=OkResponse, status_code=201)
def add_expense_route(
    body: ExpenseRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Add an expense or other income: the rent, the light bill."""
    return _save(db, claims, body)


@router.put("/{entry_id}", response_model=OkResponse)
def change_expense_route(
    body: ExpenseChangeRequest,
    entry_id: int = Path(..., ge=1, le=2**31 - 1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    return _save(db, claims, body, entry_id, body.version)


@router.delete("/{entry_id}", response_model=OkResponse)
def delete_expense_route(
    entry_id: int = Path(..., ge=1, le=2**31 - 1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    store_id = retail_store(db, claims, ("expenses", "delete"))
    try:
        row = entries.find_entry(db, store_id, entry_id)
        words = _words(db, row)
        entries.delete_entry(db, store_id, entry_id)
    except LookupError as exc:
        raise _refusal(exc) from exc
    audit_operator(
        db, claims, action="expense_delete",
        target_type="expense", target_id=str(entry_id),
        summary=f"Deleted: {words}"[:500],
    )
    db.commit()
    return OkResponse(ok=True)


# ── The names ──────────────────────────────────────────────────

EDIT = ("expense_categories", "update")
DELETE = ("expense_categories", "delete")


@router.get("/categories", response_model=ExpenseCategoriesResponse)
def categories_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ExpenseCategoriesResponse:
    store_id = retail_store(db, claims, EDIT, DELETE)
    used = names.used(db, store_id)
    return ExpenseCategoriesResponse(
        rows=[
            ExpenseCategoryRow(
                id=c.id, slug=c.slug, name=c.name,
                section=c.section,
                used=used.get(c.slug, 0),
            )
            for c in names.store_names(db, store_id, deleted=False)
        ],
        built_in=[
            ExpenseBuiltInRow(
                slug=kind, section=section,
            )
            for kind, (section, _words)
            in names.built_in_kinds(db, store_id).items()
        ],
    )


@router.post("/categories", response_model=ExpenseCategorySaved, status_code=201)
def add_category_route(
    body: ExpenseCategoryCreate,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ExpenseCategorySaved:
    store_id = retail_store(db, claims, EDIT)
    try:
        row = names.add_name(
            db, store_id, body.name, body.section, user_id=int(claims["sub"]),
        )
    except RetailPLError as exc:
        raise _refusal(exc) from exc
    _audit_name(
        db, claims, row, "expense_category_create",
        f"Added to {names.HALF[row.section]}: {row.name}",
    )
    db.commit()
    return ExpenseCategorySaved(ok=True, name=str(row.name))


@router.put("/categories/{category_id}", response_model=ExpenseCategorySaved)
def rename_category_route(
    body: ExpenseCategoryRename,
    category_id: int = Path(..., ge=1, le=2**31 - 1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ExpenseCategorySaved:
    store_id = retail_store(db, claims, EDIT)
    try:
        row, was = names.rename(db, store_id, category_id, body.name)
    except (LookupError, RetailPLError) as exc:
        raise _refusal(exc) from exc
    if row.name != was:
        _audit_name(
            db, claims, row, "expense_category_update",
            f"Renamed: {was} → {row.name}",
        )
    db.commit()
    return ExpenseCategorySaved(ok=True, name=str(row.name))


@router.delete("/categories/{category_id}", response_model=OkResponse)
def delete_category_route(
    category_id: int = Path(..., ge=1, le=2**31 - 1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    store_id = retail_store(db, claims, DELETE)
    try:
        row = names.delete(db, store_id, category_id)
    except (LookupError, RetailPLError) as exc:
        raise _refusal(exc) from exc
    _audit_name(
        db, claims, row, "expense_category_delete",
        f"Deleted from {names.HALF[row.section]}: {row.name}",
    )
    db.commit()
    return OkResponse(ok=True)


@router.get("/starting-categories", response_model=StartingCategoriesResponse)
def starting_categories_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StartingCategoriesResponse:
    """The superadmin's names for the store's kind of shop, to tick."""
    store_id = retail_store(db, claims, EDIT)
    return StartingCategoriesResponse(rows=[
        StartingCategoryRow(
            name=s.name, section=s.section,
            have=s.have,
        )
        for s in names.starting_names(db, db.get(Store, store_id))
    ])


@router.post(
    "/starting-categories", response_model=StartingCategoriesAdded,
    status_code=201,
)
def add_starting_categories_route(
    body: StartingCategoriesRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StartingCategoriesAdded:
    store_id = retail_store(db, claims, EDIT)
    try:
        rows = names.add_starting(
            db, db.get(Store, store_id), body.names,
            user_id=int(claims["sub"]),
        )
    except RetailPLError as exc:
        raise _refusal(exc) from exc
    for row in rows:
        _audit_name(
            db, claims, row, "expense_category_create",
            f"Added to {names.HALF[row.section]}: {row.name}",
        )
    db.commit()
    return StartingCategoriesAdded(added=len(rows))


__all__ = ["router"]
