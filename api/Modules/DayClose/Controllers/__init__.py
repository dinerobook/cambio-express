"""DayClose module — Controllers (FastAPI router).

Mounts at `/api/v2/dayclose/*`:

  GET    /departments              list departments
  GET    /departments/missing      register numbers no department holds
  GET    /departments/defaults     the ready-made departments, as this
                                   store may take them
  POST   /departments/defaults     make the ones picked, all or nothing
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

Nobody types a register close: booking the register's files makes them
(``PosImport.Services.ingest``).
Departments are added (and imported), edited and deleted with the
Departments Add / Edit / Delete boxes. Every mutation
records an operator-audit row (invariant #7).
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import store_local_today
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
from api.Modules.DayClose.Models import Department
from api.Modules.DayClose.Requests import (
    DefaultDepartmentRow,
    DefaultDepartmentsAdded,
    DefaultDepartmentsRequest,
    DefaultDepartmentsResponse,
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
    DepartmentSuggestionResponse,
    DepartmentTypeGroupRow,
    DepartmentTypeListResponse,
    DepartmentTypeRow,
    DepartmentUpdateRequest,
    DepartmentWriteRequest,
    FittingDepartment,
)
from api.Modules.DayClose.Services import (
    DayCloseNotFoundError,
    DayCloseStateError,
    create_department,
    delete_department,
    list_departments,
    pos_codes_by_department,
    update_department,
)
from api.Modules.DayClose.Services.department_types import (
    DepartmentTypeError,
    list_groups,
    list_types,
    type_by_key,
)
from api.Modules.DayClose.Services.commission_dates import commission_periods
from api.Modules.DayClose.Services.default_departments import (
    BY_KEY,
    add_defaults,
    fitting_department,
    offered,
)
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
        key=str(t.key), name=str(t.name or ""),
        group_key=t.group_key, revenue_mode=t.revenue_mode,
        commission_rate=float(t.commission_rate) if t.commission_rate else None,
        allow_tax=bool(t.allow_tax),
    )


def group_rows(db: Session) -> list[DepartmentTypeGroupRow]:
    """The five types a person picks from, in order."""
    return [
        DepartmentTypeGroupRow(
            key=str(g.key), name=str(g.name or ""),
            example=str(g.example or ""),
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


# ── Departments ────────────────────────────────────────────


def _may_ask(claims: dict[str, Any], *others: tuple[str, str]) -> None:
    """Day close reads, and whoever has a box of ``others``: their own
    form shows it."""
    if not any(has_permission(claims, area, action) for area, action in others):
        require_permission(claims, "day_close", "read")


@router.get("/department-types", response_model=DepartmentTypeListResponse)
def list_department_types_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentTypeListResponse:
    """The types and the rules behind them, for the department form and
    picker: one list for every store."""
    resolve_store_scope(claims)
    _may_ask(claims, ("departments", "create"))
    return DepartmentTypeListResponse(
        types=[type_row(t) for t in list_types(db)], groups=group_rows(db),
    )


@router.get("/departments", response_model=DepartmentListResponse)
def list_departments_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DepartmentListResponse:
    sid = resolve_store_scope(claims)
    # An item, also a new one on a purchase invoice, picks its
    # department from this list.
    _may_ask(claims, ("purchases", "read"), ("catalog", "read"))
    rows = _department_rows(
        db, sid, list_departments(db, sid),
        may_place=has_permission(claims, "chart_of_accounts", "update"),
    )
    if not has_permission(claims, "day_close", "read"):
        # What the store earns on one is no part of an item.
        for row in rows:
            row.commission_rate = row.commission_since = None
    return DepartmentListResponse(departments=rows)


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
    _may_ask(claims, ("departments", "create"))
    said = suggest(name, list_types(db))
    return DepartmentSuggestionResponse(
        type_group=said.type_group, is_negative_sales=said.negative,
        commission_rate=said.commission_rate, sure=said.sure,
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
    departments = list_departments(db, sid)
    codes = pos_codes_by_department(db, sid)
    numbers = []
    for m in missing_numbers(db, sid, store_local_today(db, sid)):
        fits = fitting_department(m, departments, codes)
        numbers.append(MissingDepartmentNumber(
            code=m.code, name=m.name,
            first_day=m.first_day.isoformat(),
            last_day=m.last_day.isoformat(),
            last_amount=to_dollars(m.last_amount_cents),
            fits=FittingDepartment(id=fits.id, name=fits.name or "")
            if fits is not None else None,
        ))
    return MissingDepartmentNumbersResponse(numbers=numbers)


# ── The ready-made departments ─────────────────────────────


def _places(db: Session, claims: dict[str, Any], store_id: int) -> bool:
    """Whether what this person makes goes In or Out at once: the
    register fills the store's Daily book, and the Chart of accounts,
    where that is said, is theirs to change."""
    from api.Modules.StoreBook.Services.register_day import (
        register_day_enabled,
    )
    return register_day_enabled(db, store_id) and has_permission(
        claims, "chart_of_accounts", "update",
    )


@router.get(
    "/departments/defaults", response_model=DefaultDepartmentsResponse,
)
def default_departments_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DefaultDepartmentsResponse:
    """The ready-made departments (Fuel, Lottery Sales, Money Order...),
    each with the number the register's own name gives it, and the ones
    the store has already. Writes nothing."""
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    groups = {str(t.key): str(t.group_key) for t in list_types(db)}
    return DefaultDepartmentsResponse(
        departments=[
            DefaultDepartmentRow(
                key=o.default.key, name=o.default.name,
                type_group=groups[o.default.kind], side=o.default.side,
                pos_codes=list(o.codes), fixed=bool(o.default.codes),
                register_name=o.register_name, existing_name=o.existing,
                deleted=o.deleted,
            )
            for o in offered(db, sid, store_local_today(db, sid))
        ],
        places=_places(db, claims, sid),
    )


@router.post(
    "/departments/defaults", response_model=DefaultDepartmentsAdded,
    status_code=201,
)
def add_default_departments_route(
    body: DefaultDepartmentsRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> DefaultDepartmentsAdded:
    """Make the ready-made departments a person ticked, with the
    register numbers they saw. All or nothing: one the store has by now,
    or a number of another department, is a 409 and nothing is saved.
    Each then goes In or Out as its row said, where the person may say
    that (``places``); else it waits on the Chart of accounts like any
    new department."""
    from api.Modules.StoreBook.Services import StoreBookError
    from api.Modules.StoreBook.Services.accounts import waiting_departments
    from api.Modules.StoreBook.Services.department_line import (
        place_departments,
    )
    sid = resolve_store_scope(claims)
    require_permission(claims, "departments", "create")
    wanted = [(d.key, d.pos_codes) for d in body.departments]
    keys = [key for key, _codes in wanted]
    if len(set(keys)) != len(keys) or not BY_KEY.keys() >= set(keys):
        raise HTTPException(
            status_code=422, detail="That list changed. Refresh the page.",
        )
    # Asked before anything is written.
    places = _places(db, claims, sid)
    try:
        made = add_defaults(db, sid, wanted)
    except DepartmentTypeError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.message)
    except DayCloseStateError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    numbers = pos_codes_by_department(db, sid)
    audit_operator(
        db, claims, action="import_default_departments",
        target_type="department", target_id=str(sid),
        summary=("default departments added: " + ", ".join(
            str(dept.name) + (
                f" (POS {', '.join(numbers[dept.id])})"
                if dept.id in numbers else ""
            )
            for _default, dept in made
        ))[:500],
    )
    if places:
        waiting = waiting_departments(db, sid)
        try:
            changed = place_departments(
                db, sid,
                [
                    {"department_id": dept.id, "line": default.side}
                    for default, dept in made if dept.id in waiting
                ],
                user_id=int(claims["sub"]),
            )
        except StoreBookError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc))
        if changed:
            audit_operator(
                db, claims, target_type="store_book_account", action="update",
                target_id=str(sid),
                summary=(
                    "changed the chart of accounts: " + "; ".join(changed)
                )[:500],
            )
    _fill_waiting_days(db, claims, sid)
    db.commit()
    return DefaultDepartmentsAdded(created=len(made))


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
        existing_name=p.existing_name,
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
