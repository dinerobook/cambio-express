"""DayClose module — Controllers (FastAPI router).

Mounts at `/api/v2/dayclose/*`:

  GET    /departments              list departments (?include_inactive=1)
  GET    /departments/missing      register numbers no department holds
  GET    /departments/suggest      what a department's name says it is
  POST   /departments              create department
  PUT    /departments/{id}         change any field of the form (name,
                                   type, tax, commission, age, product
                                   code, register numbers, the ticks)
  DELETE /departments/{id}         delete (Departments Delete: off for
                                   a store's Admin until the platform
                                   gives it, owner 2026-12-10)
  POST   /departments/import/modisoft/check
                                   read a Modisoft departments export
                                   and plan each row (writes nothing)
  POST   /departments/import/modisoft
                                   create / update the reviewed rows
  GET    /day/{date}               day summary (closes + dept rollup)
  POST   /day/{date}/closes        upsert one register/shift close
                                   (replaces on the same register +
                                   shift key; dept lines replace-all)
  DELETE /closes/{id}              remove a close (admin)

Cashiers (employees) hold day_close.create/read so they can submit
their own shift close; a day locked on the store daily book refuses
both writes (409) until it is unlocked. Departments are added (and
imported), edited and deleted with the Departments Add / Edit / Delete
boxes; deleting a register close needs Day close Edit. Every mutation
records an operator-audit row (invariant #7).
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import parse_iso_day, store_local_today
from api.Core.Database import get_db
from api.Core.Money import to_dollars
from api.Core.Responses import OkResponse
from api.Core.Uploads import decode_base64
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    has_permission,
    require_permission,
    resolve_store_scope,
)
from api.Modules.DayClose.Models import Department, RegisterClose
from api.Modules.DayClose.Requests import (
    DayCloseSummaryResponse,
    DepartmentImportCheckRequest,
    DepartmentImportCheckResponse,
    DepartmentImportCheckRow,
    DepartmentImportIssue,
    DepartmentImportRequest,
    DepartmentImportResponse,
    DepartmentListResponse,
    MissingDepartmentNumber,
    MissingDepartmentNumbersResponse,
    DepartmentResponse,
    DepartmentRow,
    DepartmentSaleRow,
    DepartmentSuggestionResponse,
    DepartmentTotalRow,
    DepartmentTypeGroupRow,
    DepartmentTypeListResponse,
    DepartmentTypeRow,
    DepartmentUpdateRequest,
    DepartmentWriteRequest,
    RegisterCloseRow,
    RegisterCloseWriteRequest,
)
from api.Modules.StoreBook.Services import (
    DayLockedError,
    assert_day_writable,
)
from api.Modules.DayClose.Services import (
    DayCloseNotFoundError,
    DayCloseStateError,
    create_department,
    day_summary,
    delete_department,
    delete_register_close,
    list_departments,
    pos_codes_by_department,
    update_department,
    upsert_register_close,
)
from api.Modules.DayClose.Services.department_types import (
    DepartmentTypeError,
    list_groups,
    list_types,
    takes_commission,
    type_by_key,
)
from api.Modules.DayClose.Services.commission_dates import commission_periods
from api.Modules.DayClose.Services.department_guess import suggest
from api.Modules.DayClose.Services.department_status import (
    Status, department_status,
)
from api.Modules.DayClose.Services.modisoft_departments import (
    ImportFileError,
    PlannedRow,
    apply_rows,
    check_file,
)

router = APIRouter(prefix="/dayclose", tags=["dayclose"])


def _department_row(
    d: Department, pos_codes: list[str], place: tuple[str, bool],
    status: Status, typ: Any, since: date | None,
) -> DepartmentRow:
    # A fee is the store's own in full.
    fee = typ is not None and typ.group_key == "services" and (
        typ.revenue_mode == "full_sale"
    )
    return DepartmentRow(
        id=d.id, name=d.name or "",
        is_active=bool(d.is_active),
        type_group=str(typ.group_key) if typ is not None else "",
        department_type=d.department_type or "merchandise",
        is_taxable=bool(d.is_taxable),
        tax_rate=float(d.tax_rate) if d.tax_rate else None,
        min_age=int(d.min_age) if d.min_age else None,
        nacs_code=d.nacs_code or "",
        pos_codes=pos_codes,
        is_negative_sales=bool(d.is_negative_sales),
        is_ebt=bool(d.is_ebt),
        commission_rate=1.0 if fee else (
            float(d.commission_rate) if d.commission_rate else None
        ),
        commission_since=since.isoformat() if since else None,
        is_discountable=bool(d.is_discountable),
        is_department_key=bool(d.is_department_key),
        is_coupon_key=bool(d.is_coupon_key),
        on_till_report=bool(d.on_till_report),
        book_line=place[0], waiting=status.waiting,
        answered=bool(d.kind_answered),
        needs=status.needs, wrong_way=status.wrong_way,
    )


def _fill_waiting_days(
    db: Session, claims: dict[str, Any], store_id: int,
) -> None:
    """A register number has its department now: the Daily book days that
    waited for it take the register's figures."""
    from api.Modules.StoreBook.Services.register_day import fill_for_person
    db.flush()
    fill_for_person(db, claims, store_id)


def _said(db: Session, d: Department) -> dict[str, str]:
    """What the audit log compares: the answers that move money, and the
    name and numbers it goes by."""
    typ = type_by_key(db, str(d.department_type))
    return {
        "name": str(d.name or ""),
        "type": str(typ.group_key if typ is not None else d.department_type),
        "negative": "yes" if d.is_negative_sales else "no",
        "commission": f"{round(float(d.commission_rate or 0) * 100, 4):g}%",
        "tax": (
            "no" if not d.is_taxable
            else f"{round(float(d.tax_rate) * 100, 4):g}%" if d.tax_rate else "yes"
        ),
        "POS": ", ".join(
            pos_codes_by_department(db, int(d.store_id)).get(int(d.id), []),
        ) or "none",
    }


def _answered(body: Any) -> bool:
    """A person said what the department is."""
    return bool({"type_group", "department_type"} & body.model_fields_set)


def _extras(body: Any) -> dict[str, Any]:
    from api.Modules.DayClose.Services import EXTRA_FIELDS
    return {key: getattr(body, key) for key in EXTRA_FIELDS}


def type_row(t: Any) -> DepartmentTypeRow:
    return DepartmentTypeRow(
        id=int(t.id), key=str(t.key), name=str(t.name or ""),
        group_key=t.group_key, revenue_mode=t.revenue_mode,
        commission_rate=float(t.commission_rate) if t.commission_rate else None,
        allow_tax=bool(t.allow_tax),
        allow_negative_sales=bool(t.allow_negative_sales),
        book_side="out" if t.book_side == "out" else "in",
        book_line=str(t.book_line) if t.book_line else None,
        takes_commission=takes_commission(t),
        sort_order=int(t.sort_order or 0),
    )


def group_rows(db: Session) -> list[DepartmentTypeGroupRow]:
    """The five types a person picks from, in order."""
    return [
        DepartmentTypeGroupRow(
            id=int(g.id), key=str(g.key), name=str(g.name or ""),
            example=str(g.example or ""),
            sort_order=int(g.sort_order or 0),
        )
        for g in list_groups(db)
    ]


def _department_rows(
    db: Session, sid: int, rows: list[Department], *, may_place: bool,
) -> list[DepartmentRow]:
    from api.Modules.StoreBook.Services.accounts import department_places
    types = {str(t.key): t for t in list_types(db)}
    periods = commission_periods(db, sid)
    codes = pos_codes_by_department(db, sid)
    places = department_places(db, sid, rows)
    status = department_status(
        db, sid, rows, places=places, codes=codes,
        today=store_local_today(db, sid),
        may_place=may_place,
    )
    return [
        _department_row(
            d, codes.get(d.id, []), places[int(d.id)], status[int(d.id)],
            types.get(str(d.department_type)),
            periods[int(d.id)][-1].since if int(d.id) in periods else None,
        )
        for d in rows
    ]


def _close_row(c: RegisterClose) -> RegisterCloseRow:
    return RegisterCloseRow(
        id=c.id,
        register_label=c.register_label or "",
        shift_label=c.shift_label or "",
        gross_sales=c.gross_sales,
        sales_tax=c.sales_tax,
        cash_total=c.cash_total,
        card_total=c.card_total,
        other_total=c.other_total,
        cash_counted=c.cash_counted,
        over_short=(
            None if c.over_short_cents is None
            else to_dollars(c.over_short_cents)
        ),
        tender_variance=to_dollars(c.tender_variance_cents),
        notes=c.notes or "",
        source=c.source or "manual",
        department_sales=[
            DepartmentSaleRow(
                department_id=line.department_id,
                department_name=line.department.name or "",
                amount=line.amount,
            )
            for line in sorted(
                c.department_sales,
                key=lambda l: l.department.name or "",
            )
        ],
    )


# ── Departments ────────────────────────────────────────────


@router.get("/department-types", response_model=DepartmentTypeListResponse)
def list_department_types_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeListResponse:
    """The types and the rules behind them, for the department form and
    picker: one list for every store."""
    resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    return DepartmentTypeListResponse(
        types=[type_row(t) for t in list_types(db)], groups=group_rows(db),
    )


@router.get("/departments", response_model=DepartmentListResponse)
def list_departments_route(
    include_inactive: bool = Query(False),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentListResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    return DepartmentListResponse(departments=_department_rows(
        db, sid, list_departments(db, sid, include_inactive=include_inactive),
        may_place=has_permission(claims, "chart_of_accounts", "update"),
    ))


@router.get(
    "/departments/suggest", response_model=DepartmentSuggestionResponse,
)
def suggest_department_route(
    name: str = Query(..., min_length=1, max_length=80),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentSuggestionResponse:
    """What a department called this is (null = a person has to say)."""
    resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    said = suggest(name, list_types(db))
    return DepartmentSuggestionResponse(
        type_group=said.type_group, is_negative_sales=said.negative,
        commission_rate=said.commission_rate,
    )


@router.get(
    "/departments/missing", response_model=MissingDepartmentNumbersResponse,
)
def missing_department_numbers_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MissingDepartmentNumbersResponse:
    """The department numbers the register sold under in the last 30
    days that no department holds (the bell's "not set up" item), with
    the register's own name for each, for "Set up". Same box as the
    bell: Add on departments."""
    from api.Modules.DayClose.Services.missing_numbers import missing_numbers

    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    return MissingDepartmentNumbersResponse(numbers=[
        MissingDepartmentNumber(
            code=m.code, name=m.name,
            first_day=m.first_day.isoformat(),
            last_day=m.last_day.isoformat(),
            last_amount=to_dollars(m.last_amount_cents),
        )
        for m in missing_numbers(db, sid, store_local_today(db, sid))
    ])


@router.post("/departments", response_model=DepartmentResponse, status_code=201)
def create_department_route(
    body: DepartmentWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    # Asked before anything of the form is written.
    may_place = has_permission(claims, "chart_of_accounts", "update")
    try:
        dept = create_department(
            db, sid, name=body.name.strip(),
            department_type=body.department_type,
            type_group=body.type_group,
            is_taxable=body.is_taxable,
            tax_rate=body.tax_rate,
            min_age=body.min_age,
            nacs_code=body.nacs_code,
            pos_codes=body.pos_codes,
            commission_rate=body.commission_rate,
            answered=_answered(body),
            **_extras(body),
        )
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    except DayCloseStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    row = _department_rows(db, sid, [dept], may_place=may_place)[0]
    audit_operator(
        db, claims, action="create_department",
        target_type="department", target_id=str(dept.id),
        summary=(
            f"department {dept.name} ({row.department_type}"
            + (f", POS {', '.join(row.pos_codes)}" if row.pos_codes else "")
            + ")"
        )[:500],
    )
    _fill_waiting_days(db, claims, sid)
    db.commit()
    return DepartmentResponse(department=row)


@router.put("/departments/{department_id}", response_model=DepartmentResponse)
def update_department_route(
    department_id: int = Path(..., ge=1),
    body: DepartmentUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "update")
    # Asked before anything of the form is written.
    may_place = has_permission(claims, "chart_of_accounts", "update")
    found = db.get(Department, department_id)
    was = _said(db, found) if found is not None and found.store_id == sid else {}
    try:
        dept = update_department(
            db, sid, department_id,
            name=body.name.strip() if body.name is not None else None,
            department_type=body.department_type,
            type_group=body.type_group,
            is_taxable=body.is_taxable,
            tax_rate=body.tax_rate,
            min_age=body.min_age,
            nacs_code=body.nacs_code,
            pos_codes=body.pos_codes,
            commission_rate=body.commission_rate,
            commission_since=body.commission_since,
            answered=_answered(body),
            **_extras(body),
        )
        now = _said(db, dept)
    except DepartmentTypeError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    except DayCloseNotFoundError:
        raise HTTPException(status_code=404, detail="Department not found")
    except DayCloseStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    row = _department_rows(db, sid, [dept], may_place=may_place)[0]
    audit_operator(
        db, claims, action="update_department",
        target_type="department", target_id=str(dept.id),
        summary="; ".join([f"department {dept.name} updated", *(
            f"{key} {was.get(key)} -> {value}"
            + (f" from {body.commission_since}"
               if key == "commission" and body.commission_since else "")
            for key, value in now.items() if value != was.get(key)
        )])[:500],
    )
    if body.pos_codes is not None:
        _fill_waiting_days(db, claims, sid)
    db.commit()
    return DepartmentResponse(department=row)


@router.delete("/departments/{department_id}", response_model=OkResponse)
def delete_department_route(
    department_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Delete a department: gone from every list, picker and new day;
    the days it sold on keep their numbers (``delete_department``)."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "delete")
    try:
        dept = delete_department(db, sid, department_id)
    except DayCloseNotFoundError:
        raise HTTPException(status_code=404, detail="Department not found")
    audit_operator(
        db, claims, action="delete_department",
        target_type="department", target_id=str(dept.id),
        summary=f"department {dept.name} deleted",
    )
    db.commit()
    return OkResponse(ok=True)


# ── Modisoft department import ─────────────────────────────


def _check_row(p: PlannedRow) -> DepartmentImportCheckRow:
    r = p.row
    return DepartmentImportCheckRow(
        line=r.line, name=r.name, pos_code=r.pos_code,
        modisoft_type=r.modisoft_type,
        type_group=p.type_group, type_sure=p.type_sure,
        is_negative_sales=p.negative,
        is_taxable=r.is_taxable, tax_rate=r.tax_rate, min_age=r.min_age,
        nacs_code=r.nacs_code, items=r.items,
        status=p.status,
        existing_id=p.existing_id, existing_name=p.existing_name,
        existing_type_group=p.existing_type_group,
        changes=p.changes,
        problem=p.problem,
        problem_name=p.problem_name,
        unused=p.unused, include=p.include,
    )


@router.post(
    "/departments/import/modisoft/check",
    response_model=DepartmentImportCheckResponse,
)
def check_department_import_route(
    body: DepartmentImportCheckRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentImportCheckResponse:
    """Read a Modisoft departments export and plan every row against
    the store's departments. Writes nothing."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    data = decode_base64(
        body.content_base64, detail="Could not read the uploaded file.",
    )
    try:
        report = check_file(db, sid, data)
    except ImportFileError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    finally:
        db.rollback()
    return DepartmentImportCheckResponse(
        rows=[_check_row(p) for p in report.rows],
        columns_used=report.columns_used,
        columns_ignored=report.columns_ignored,
        issues=[
            DepartmentImportIssue(
                code=code,
                count=issue.count, lines=issue.lines,
            )
            for code, issue in report.issues.items()
        ],
    )


@router.post(
    "/departments/import/modisoft", response_model=DepartmentImportResponse,
)
def import_departments_route(
    body: DepartmentImportRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentImportResponse:
    """Create or update the rows the person kept after the check, each
    with the type they chose. All or nothing: one refused row (a
    register number another department holds, a name taken) is a 409
    and nothing is saved. Adding needs Departments Add; a row that
    changes a department the store has also needs Edit."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    # Asked before anything is written: the permission read must not
    # share the import's transaction.
    can_edit = has_permission(claims, "departments", "update")
    try:
        result = apply_rows(db, sid, [r.model_dump() for r in body.rows])
    except DepartmentTypeError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.message)
    except DayCloseStateError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    if result.updated and not can_edit:
        db.rollback()
        raise HTTPException(
            status_code=403,
            detail="Changing departments you have needs Departments Edit.",
        )
    audit_operator(
        db, claims, action="import_departments",
        target_type="department", target_id=str(sid),
        summary=(
            f"Modisoft departments: {result.created} new, "
            f"{result.updated} updated, {result.unchanged} unchanged"
        ),
    )
    _fill_waiting_days(db, claims, sid)
    db.commit()
    return DepartmentImportResponse(
        created=result.created, updated=result.updated,
        unchanged=result.unchanged,
    )


# ── Day close ──────────────────────────────────────────────


def _summary_response(
    db: Session, sid: int, day: date,
) -> DayCloseSummaryResponse:
    summary = day_summary(db, sid, day)
    return DayCloseSummaryResponse(
        date=day.isoformat(),
        closes=[_close_row(c) for c in summary.closes],
        department_totals=[
            DepartmentTotalRow(
                department_id=t.department.id,
                department_name=t.department.name or "",
                amount=to_dollars(t.amount_cents),
            )
            for t in summary.department_totals
        ],
        gross_sales=to_dollars(summary.gross_sales_cents),
        sales_tax=to_dollars(summary.sales_tax_cents),
        cash_total=to_dollars(summary.cash_total_cents),
        card_total=to_dollars(summary.card_total_cents),
        other_total=to_dollars(summary.other_total_cents),
        over_short=(
            None if summary.over_short_cents is None
            else to_dollars(summary.over_short_cents)
        ),
        tender_variance=to_dollars(summary.tender_variance_cents),
        uncounted_drawers=summary.uncounted_drawers,
    )


def _refuse_locked_day(db: Session, store_id: int, d: date) -> None:
    """A locked store daily book is view only: a cashier can't add,
    replace or remove a register close on it until the day is
    unlocked. Same 409 as the store daily book's own edits. (POS
    imports still land on a locked day — StoreBook ``apply_import``.)"""
    try:
        assert_day_writable(db, store_id, d)
    except DayLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/day/{day}", response_model=DayCloseSummaryResponse)
def day_summary_route(
    day: str = Path(..., min_length=10, max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DayCloseSummaryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "read")
    return _summary_response(db, sid, parse_iso_day(day, field="day"))


@router.post("/day/{day}/closes", response_model=DayCloseSummaryResponse)
def upsert_close_route(
    day: str = Path(..., min_length=10, max_length=10),
    body: RegisterCloseWriteRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DayCloseSummaryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "create")
    d = parse_iso_day(day, field="day")
    _refuse_locked_day(db, sid, d)
    lines = {l.department_id: l.amount for l in body.department_sales}
    if len(lines) != len(body.department_sales):
        raise HTTPException(
            status_code=422,
            detail="Each department may appear only once.",
        )
    try:
        row = upsert_register_close(
            db, sid, d,
            register_label=body.register_label,
            shift_label=body.shift_label,
            gross_sales=body.gross_sales,
            sales_tax=body.sales_tax,
            cash_total=body.cash_total,
            card_total=body.card_total,
            other_total=body.other_total,
            cash_counted=body.cash_counted,
            notes=body.notes,
            department_sales=lines,
            created_by=int(claims["sub"]),
        )
    except DayCloseNotFoundError:
        raise HTTPException(status_code=404, detail="Department not found")
    except DayCloseStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="upsert_register_close",
        target_type="register_close", target_id=str(row.id),
        summary=f"{d.isoformat()} {row.register_label}"
                f"{' / ' + row.shift_label if row.shift_label else ''} "
                f"gross ${row.gross_sales:,.2f}",
    )
    db.commit()
    return _summary_response(db, sid, d)


@router.delete("/closes/{close_id}", response_model=DayCloseSummaryResponse)
def delete_close_route(
    close_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DayCloseSummaryResponse:
    sid = resolve_store_scope(claims)
    require_permission(claims, "day_close", "update")
    existing = db.get(RegisterClose, close_id)
    if existing is not None and existing.store_id == sid:
        _refuse_locked_day(db, sid, existing.report_date)
    try:
        row = delete_register_close(db, sid, close_id)
    except DayCloseNotFoundError:
        raise HTTPException(
            status_code=404, detail="Register close not found",
        )
    d = row.report_date
    audit_operator(
        db, claims, action="delete_register_close",
        target_type="register_close", target_id=str(close_id),
        summary=f"{d.isoformat()} {row.register_label}"
                f"{' / ' + row.shift_label if row.shift_label else ''}",
    )
    db.commit()
    return _summary_response(db, sid, d)
