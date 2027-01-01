"""Fuel — Controllers.

  GET    /fuel/grades             the store's grades + register numbers
  POST   /fuel/grades             add a grade
  PATCH  /fuel/grades/{id}        rename, tank / blend, the mix, order
  DELETE /fuel/grades/{id}        delete a grade that holds nothing
  GET    /fuel/day/{day}          one day's fuel book (writes nothing)
  PATCH  /fuel/day/{day}          store what a person typed
  GET    /fuel/invoices           the jobber's invoices (paged, ?q=)
  POST   /fuel/invoices           add an invoice
  PUT    /fuel/invoices/{id}      change an invoice
  DELETE /fuel/invoices/{id}      delete an invoice (not a paid one)
  GET    /fuel/payments/open      unpaid invoices, card money, fees, due
  PUT    /fuel/payments/card-fee  the fee on one day's card row
  POST   /fuel/payments/fees      a fee of its own
  DELETE /fuel/payments/fees/{id} delete an unpaid fee of its own
  GET    /fuel/payments           payments made (paged)
  POST   /fuel/payments           record a payment settling open items
  DELETE /fuel/payments/{id}      undo a payment

Three areas of their own (owner, 2026-12-28; they rode on the Daily
book's until then): ``fuel`` is the day (gallons, sticks),
``fuel_invoices`` the invoices and payments, so every cost, and
``fuel_setup`` the grades. All behind the store's ``fuel_book`` switch:
a 404 while it is off.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db
from api.Core.Pagination import PaginationParams, paginate
from api.Core.Responses import OkResponse
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    has_permission, require_permission, resolve_store_scope,
)
from api.Modules.Fuel.Requests import (
    FuelDayLineRow, FuelDayResponse, FuelDayTotals, FuelDayUpdateRequest,
    FuelGradeCreateRequest, FuelBookGrade, FuelGradesResponse,
    FuelGradeUpdateRequest, FuelInvoiceLineRow, FuelInvoiceListResponse,
    FuelInvoiceResponse, FuelInvoiceRow, FuelInvoiceWriteRequest, FuelUnsetGrade,
    FuelCardFeeRequest, FuelCardRow, FuelOpenResponse, FuelOwnFeeRequest,
    FuelOwnFeeRow, FuelPaymentListResponse, FuelPaymentResponse, FuelPaymentRow,
    FuelPaymentWriteRequest,
)
from api.Modules.Fuel.Services import (
    LARGE_OVER_SHORT_GALLONS, DayFigures, FuelError, FuelGradeInUse,
    FuelGradeNotFound, add_grade, delete_grade, fuel_day, fuel_enabled,
    grade_row, grades_overview, own_grade, register_codes, save_day, store_grades,
    update_grade,
)
from api.Modules.Fuel.Services.ready_grades import LOWEST_ID

router = APIRouter(prefix="/fuel", tags=["fuel"])


def _store(
    db: Session, claims: dict[str, Any], resource: str, action: str,
    *others: tuple[str, str],
) -> int:
    """The caller's store, with the fuel book on and this box (or one
    of ``others``) held. The switch is checked first: the page is not
    there without it (404), and the Admin's Fuel boxes follow the same
    switch."""
    store_id = resolve_store_scope(claims)
    if not fuel_enabled(db, store_id):
        raise HTTPException(
            status_code=404,
            detail="The fuel book is not switched on for this store.",
        )
    if not any(has_permission(claims, area, act) for area, act in others):
        require_permission(claims, resource, action)
    return store_id


def _sees_costs(claims: dict[str, Any]) -> bool:
    """The invoice's cost under Delivered is the invoices' box."""
    return has_permission(claims, "fuel_invoices", "read")


def _refuse(db: Session, exc: FuelError) -> HTTPException:
    db.rollback()
    if isinstance(exc, FuelGradeNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, FuelGradeInUse):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


def _grades_payload(db: Session, store_id: int) -> FuelGradesResponse:
    return FuelGradesResponse(**grades_overview(db, store_id))


@router.get("/grades", response_model=FuelGradesResponse)
def fuel_grades_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelGradesResponse:
    store_id = _store(
        db, claims, "fuel", "read",
        ("fuel_invoices", "read"), ("fuel_setup", "update"),
        ("fuel_setup", "delete"),
    )
    return _grades_payload(db, store_id)


@router.post("/grades", response_model=FuelGradesResponse, status_code=201)
def fuel_grade_add_route(
    body: FuelGradeCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelGradesResponse:
    store_id = _store(db, claims, "fuel_setup", "update")
    try:
        grade = add_grade(
            db, store_id, code=body.code, name=body.name, kind=body.kind,
            blend=(
                None if body.blend is None
                else [(p.source_grade_id, p.percent) for p in body.blend]
            ),
            user_id=int(claims["sub"]),
        )
    except FuelError as exc:
        raise _refuse(db, exc)
    names = {g.id: g.name for g in store_grades(db, store_id)}
    mix = ", ".join(
        f"{p.percent:g}% {names.get(p.source_grade_id, '')}"
        for p in grade.blend_parts
    )
    audit_operator(
        db, claims, target_type="fuel_grade", action="create",
        target_id=str(grade.id), target_label=grade.name,
        summary=(
            f"added fuel grade {grade.code} {grade.name} ({grade.kind})"
            + (f": {mix}" if mix else "")
        ),
    )
    db.commit()
    return _grades_payload(db, store_id)


@router.patch("/grades/{grade_id}", response_model=FuelGradesResponse)
def fuel_grade_update_route(
    # Below zero: a ready-made grade (``ready_grades``).
    grade_id: int = Path(..., ge=LOWEST_ID),
    body: FuelGradeUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelGradesResponse:
    store_id = _store(db, claims, "fuel_setup", "update")
    user_id = int(claims["sub"])
    try:
        grade_id = int(own_grade(db, store_id, grade_id, user_id).id)
        changed = update_grade(
            db, store_id, grade_id,
            name=body.name, code=body.code, kind=body.kind,
            blend=(
                None if body.blend is None
                else [(p.source_grade_id, p.percent) for p in body.blend]
            ),
            user_id=user_id,
        )
    except FuelError as exc:
        raise _refuse(db, exc)
    if changed:
        audit_operator(
            db, claims, target_type="fuel_grade", action="update",
            target_id=str(grade_id), summary=changed[:500],
        )
        db.commit()
    else:
        # Nothing to save: ready-made grades stay ready-made.
        db.rollback()
    return _grades_payload(db, store_id)


@router.delete("/grades/{grade_id}", response_model=FuelGradesResponse)
def fuel_grade_delete_route(
    # Below zero: a ready-made grade (``ready_grades``).
    grade_id: int = Path(..., ge=LOWEST_ID),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelGradesResponse:
    store_id = _store(db, claims, "fuel_setup", "delete")
    user_id = int(claims["sub"])
    try:
        grade_id = int(own_grade(db, store_id, grade_id, user_id).id)
        name = delete_grade(db, store_id, grade_id, user_id)
    except FuelError as exc:
        raise _refuse(db, exc)
    audit_operator(
        db, claims, target_type="fuel_grade", action="delete",
        target_id=str(grade_id), target_label=name,
        summary=f"deleted fuel grade {name}",
    )
    db.commit()
    return _grades_payload(db, store_id)


def _day_payload(
    db: Session, figures: DayFigures, *, costs: bool,
) -> FuelDayResponse:
    sold = (
        register_codes(db, int(figures.grades[0].store_id))
        if figures.grades else {}
    )
    rows = [grade_row(db, g, figures.grades, sold) for g in figures.grades]
    return FuelDayResponse(
        day=figures.day.isoformat(),
        grades=[FuelBookGrade(**r) for r in rows],
        lines=[
            FuelDayLineRow(
                grade_id=int(f.grade.id),
                register_gallons=f.register_gallons,
                register_amount_cents=f.register_amount_cents,
                gallons_sold=f.gallons_sold,
                amount_sold_cents=f.amount_sold_cents,
                sold_gallons=f.sold_gallons,
                sold_amount_cents=f.sold_amount_cents,
                delivered_gallons=f.delivered_gallons,
                invoice_gallons=f.invoice_gallons,
                invoice_cost_per_gallon_cents=(
                    f.invoice_cost_per_gallon_cents if costs else None
                ),
                blend_out_gallons=f.blend_out_gallons,
                opening_inches=f.opening_inches,
                opening_gallons=f.opening_gallons,
                opening_from=(
                    f.opening_from.isoformat() if f.opening_from else None
                ),
                opening_estimated=f.opening_estimated,
                books_gallons=f.books_gallons,
                closing_inches=f.closing_inches,
                closing_gallons=f.closing_gallons,
                over_short_gallons=f.over_short_gallons,
                large_over_short=f.large_over_short,
                sold_no_tank=f.sold_no_tank,
                sold_missing_day=(
                    f.sold_missing.isoformat() if f.sold_missing else None
                ),
                delivery_again_day=(
                    f.delivery_again.isoformat() if f.delivery_again else None
                ),
            )
            for f in figures.lines
        ],
        unset=[
            FuelUnsetGrade(code=code, gallons=gallons, amount_cents=cents)
            for code, gallons, cents in figures.unset
        ],
        has_register_data=figures.has_register_data,
        totals=FuelDayTotals(
            gallons=round(sum(f.sold_gallons for f in figures.lines), 3),
            amount_cents=sum(f.sold_amount_cents for f in figures.lines),
        ),
        notes=figures.notes,
        updated_at=(
            figures.updated_at.isoformat() if figures.updated_at else None
        ),
        large_over_short_gallons=LARGE_OVER_SHORT_GALLONS,
    )


@router.get("/day/{day}", response_model=FuelDayResponse)
def fuel_day_route(
    day: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelDayResponse:
    """One day's fuel book. Writes nothing: the first save creates
    the day."""
    store_id = _store(db, claims, "fuel", "read")
    return _day_payload(
        db, fuel_day(db, store_id, parse_iso_day(day, field="day")),
        costs=_sees_costs(claims),
    )


@router.patch("/day/{day}", response_model=FuelDayResponse)
def fuel_day_update_route(
    day: str = Path(...),
    body: FuelDayUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelDayResponse:
    store_id = _store(db, claims, "fuel", "update")
    when = parse_iso_day(day, field="day")
    try:
        save_day(
            db, store_id, when,
            lines=(
                None if body.lines is None
                else [line.model_dump(exclude_unset=True) for line in body.lines]
            ),
            notes=body.notes, user_id=int(claims["sub"]),
        )
    except FuelError as exc:
        raise _refuse(db, exc)
    audit_operator(
        db, claims, target_type="fuel_day", action="update",
        target_id=when.isoformat(),
        summary=f"updated the fuel book for {when}",
    )
    db.commit()
    return _day_payload(
        db, fuel_day(db, store_id, when), costs=_sees_costs(claims),
    )


__all__ = ["router"]


# ── Invoices ──────────────────────────────────────────────────


def _invoice_row(inv: Any, *, paid: bool = False) -> FuelInvoiceRow:
    from api.Modules.Fuel.Services.invoices import (
        cost_per_gallon_cents, invoice_gallons, invoice_total_cents,
    )
    return FuelInvoiceRow(
        id=int(inv.id), invoice_date=inv.invoice_date.isoformat(),
        payee=inv.payee or "", invoice_no=inv.invoice_no or "",
        bol_no=inv.bol_no or "", total_cents=invoice_total_cents(inv),
        gallons=invoice_gallons(inv),
        lines=[
            FuelInvoiceLineRow(
                grade_id=int(line.grade_id),
                grade_name=_grade_name(inv, int(line.grade_id)),
                net_gallons=round(float(line.net_gallons), 3),
                amount_cents=int(line.amount_cents or 0),
                cost_per_gallon_cents=cost_per_gallon_cents(
                    int(line.amount_cents or 0), float(line.net_gallons),
                ),
            )
            for line in inv.lines
        ],
        paid=paid,
    )


def _grade_name(inv: Any, grade_id: int) -> str:
    from sqlalchemy.orm import object_session
    from api.Modules.Fuel.Models import FuelGrade
    db = object_session(inv)
    grade = db.get(FuelGrade, grade_id) if db is not None else None
    return str(grade.name) if grade is not None else ""


def _invoice_body(body: FuelInvoiceWriteRequest) -> dict[str, Any]:
    data = body.model_dump()
    data["invoice_date"] = parse_iso_day(body.invoice_date, field="invoice_date")
    return data


@router.get("/invoices", response_model=FuelInvoiceListResponse)
def list_invoices_route(
    q: str = Query("", max_length=80),
    pagination: PaginationParams = Depends(),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelInvoiceListResponse:
    """The store's fuel invoices, newest first; ``q`` matches the
    payee, invoice or bill-of-lading number."""
    from api.Modules.Fuel.Services.invoices import list_invoices
    from api.Modules.Fuel.Services.payments import paid_invoice_ids
    store_id = _store(db, claims, "fuel_invoices", "read")
    term = q.strip() if len(q.strip()) >= 2 else ""
    paid = paid_invoice_ids(db, store_id)
    page = paginate(
        list_invoices(db, store_id, q=term), pagination,
        adapter=lambda inv: _invoice_row(inv, paid=int(inv.id) in paid),
    )
    return FuelInvoiceListResponse(**page)


@router.post("/invoices", response_model=FuelInvoiceResponse, status_code=201)
def create_invoice_route(
    body: FuelInvoiceWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelInvoiceResponse:
    from api.Modules.Fuel.Services.invoices import (
        FuelInvoiceError, FuelInvoiceTwin, create_invoice, describe,
    )
    store_id = _store(db, claims, "fuel_invoices", "create")
    try:
        inv = create_invoice(db, store_id, _invoice_body(body), user_id=int(claims["sub"]))
    except FuelInvoiceTwin as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    except FuelInvoiceError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    audit_operator(
        db, claims, action="create_fuel_invoice", target_type="fuel_invoice",
        target_id=str(inv.id), summary=describe(inv),
    )
    db.commit()
    return FuelInvoiceResponse(invoice=_invoice_row(inv))


@router.put("/invoices/{invoice_id}", response_model=FuelInvoiceResponse)
def update_invoice_route(
    body: FuelInvoiceWriteRequest,
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelInvoiceResponse:
    from api.Modules.Fuel.Services.invoices import (
        FuelInvoiceError, FuelInvoiceNotFound, FuelInvoiceTwin, describe,
        update_invoice,
    )
    store_id = _store(db, claims, "fuel_invoices", "update")
    try:
        inv = update_invoice(
            db, store_id, invoice_id, _invoice_body(body), user_id=int(claims["sub"]),
        )
    except FuelInvoiceNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except FuelInvoiceTwin as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    except FuelInvoiceError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    audit_operator(
        db, claims, action="update_fuel_invoice", target_type="fuel_invoice",
        target_id=str(inv.id), summary=describe(inv),
    )
    db.commit()
    return FuelInvoiceResponse(invoice=_invoice_row(inv))


@router.delete("/invoices/{invoice_id}", response_model=OkResponse)
def delete_invoice_route(
    invoice_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    from api.Modules.Fuel.Services.invoices import (
        FuelInvoiceError, FuelInvoiceNotFound, delete_invoice,
    )
    store_id = _store(db, claims, "fuel_invoices", "delete")
    try:
        label = delete_invoice(db, store_id, invoice_id)
    except FuelInvoiceNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except FuelInvoiceError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, action="delete_fuel_invoice", target_type="fuel_invoice",
        target_id=str(invoice_id), summary=label,
    )
    db.commit()
    return OkResponse(ok=True)


# ── Payments ──────────────────────────────────────────────────


def _open_answer(db: Session, store_id: int) -> FuelOpenResponse:
    from api.Modules.Fuel.Services.payments import open_items
    o = open_items(db, store_id)
    return FuelOpenResponse(
        invoices=[_invoice_row(i) for i in o.invoices],
        cards=[
            FuelCardRow(day=r.day.isoformat(), code=r.code, name=r.name,
                        gross_cents=r.gross_cents, fee_cents=r.fee_cents,
                        net_cents=r.net_cents, fee_locked=r.fee_locked)
            for r in o.cards
        ],
        fees=[
            FuelOwnFeeRow(id=f.id, day=f.day.isoformat(), fee_cents=f.fee_cents, note=f.note)
            for f in o.fees
        ],
        invoices_cents=o.invoices_cents, cards_cents=o.cards_cents,
        fees_cents=o.fees_cents, due_cents=o.due_cents,
    )


def _payment_row(p: Any) -> FuelPaymentRow:
    kinds = [str(i.kind) for i in p.items]
    return FuelPaymentRow(
        id=int(p.id), pay_date=p.pay_date.isoformat(), payee=p.payee or "",
        ref_no=p.ref_no or "", bank=p.bank or "", amount_cents=int(p.amount_cents or 0),
        invoice_count=kinds.count("invoice"), card_count=kinds.count("card"),
        fee_count=kinds.count("fee"),
    )


def _payment_refuse(db: Session, exc: Exception) -> HTTPException:
    from api.Modules.Fuel.Services.payments import (
        FuelPaymentChanged, FuelPaymentNotFound,
    )
    db.rollback()
    if isinstance(exc, FuelPaymentNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, FuelPaymentChanged):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/payments/open", response_model=FuelOpenResponse)
def open_items_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelOpenResponse:
    """Unpaid invoices, the card money the jobber holds, fees, and what
    the store owes (owner, 2026-12-15)."""
    return _open_answer(db, _store(db, claims, "fuel_invoices", "read"))


@router.put("/payments/card-fee", response_model=FuelOpenResponse)
def card_fee_route(
    body: FuelCardFeeRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelOpenResponse:
    from api.Modules.Fuel.Services.payments import FuelPaymentError, set_card_fee
    store_id = _store(db, claims, "fuel_invoices", "update")
    day = parse_iso_day(body.day, field="day")
    try:
        set_card_fee(db, store_id, day, body.code, body.fee_cents, user_id=int(claims["sub"]))
    except FuelPaymentError as exc:
        raise _payment_refuse(db, exc)
    audit_operator(
        db, claims, action="set_fuel_card_fee", target_type="fuel_card_fee",
        target_id=f"{day.isoformat()}:{body.code}",
        summary=f"{day.isoformat()} payment {body.code}: fee {body.fee_cents}",
    )
    db.commit()
    return _open_answer(db, store_id)


@router.post("/payments/fees", response_model=FuelOpenResponse, status_code=201)
def own_fee_route(
    body: FuelOwnFeeRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelOpenResponse:
    from api.Modules.Fuel.Services.payments import FuelPaymentError, add_own_fee
    store_id = _store(db, claims, "fuel_invoices", "create")
    day = parse_iso_day(body.day, field="day")
    try:
        fee = add_own_fee(db, store_id, day, body.fee_cents, body.note, user_id=int(claims["sub"]))
    except FuelPaymentError as exc:
        raise _payment_refuse(db, exc)
    audit_operator(
        db, claims, action="add_fuel_fee", target_type="fuel_card_fee",
        target_id=str(fee.id), summary=f"{day.isoformat()}: fee {body.fee_cents} {body.note}".strip(),
    )
    db.commit()
    return _open_answer(db, store_id)


@router.delete("/payments/fees/{fee_id}", response_model=FuelOpenResponse)
def delete_own_fee_route(
    fee_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelOpenResponse:
    from api.Modules.Fuel.Services.payments import (
        FuelPaymentError, FuelPaymentNotFound, delete_own_fee,
    )
    store_id = _store(db, claims, "fuel_invoices", "delete")
    try:
        delete_own_fee(db, store_id, fee_id)
    except (FuelPaymentError, FuelPaymentNotFound) as exc:
        raise _payment_refuse(db, exc)
    audit_operator(
        db, claims, action="delete_fuel_fee", target_type="fuel_card_fee",
        target_id=str(fee_id), summary=f"fee {fee_id} deleted",
    )
    db.commit()
    return _open_answer(db, store_id)


@router.get("/payments", response_model=FuelPaymentListResponse)
def list_payments_route(
    pagination: PaginationParams = Depends(),
    q: str = Query(
        "", max_length=120,
        description="Search: who was paid, the reference and the bank.",
    ),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelPaymentListResponse:
    from api.Modules.Fuel.Services.payments import list_payments
    store_id = _store(db, claims, "fuel_invoices", "read")
    page = paginate(list_payments(db, store_id, q), pagination, adapter=_payment_row)
    return FuelPaymentListResponse(**page)


@router.post("/payments", response_model=FuelPaymentResponse, status_code=201)
def create_payment_route(
    body: FuelPaymentWriteRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> FuelPaymentResponse:
    from api.Modules.Fuel.Services.payments import FuelPaymentError, create_payment
    store_id = _store(db, claims, "fuel_invoices", "create")
    data = body.model_dump()
    data["pay_date"] = parse_iso_day(body.pay_date, field="pay_date")
    data["cards"] = [
        {"day": parse_iso_day(c.day, field="cards"), "code": c.code} for c in body.cards
    ]
    try:
        payment = create_payment(db, store_id, data, user_id=int(claims["sub"]))
    except FuelPaymentError as exc:
        raise _payment_refuse(db, exc)
    row = _payment_row(payment)
    audit_operator(
        db, claims, action="create_fuel_payment", target_type="fuel_payment",
        target_id=str(payment.id),
        summary=(f"{row.pay_date} {row.payee or '-'} #{row.ref_no or '-'}: {row.amount_cents} cents "
                 f"({row.invoice_count} invoices, {row.card_count} card rows, {row.fee_count} fees)"),
    )
    db.commit()
    return FuelPaymentResponse(payment=row)


@router.delete("/payments/{payment_id}", response_model=OkResponse)
def delete_payment_route(
    payment_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> OkResponse:
    """Undo a payment: what it settled is open again. A correction,
    not a delete: whoever makes payments may undo one."""
    from api.Modules.Fuel.Services.payments import FuelPaymentNotFound, delete_payment
    store_id = _store(db, claims, "fuel_invoices", "update")
    try:
        payment = delete_payment(db, store_id, payment_id)
    except FuelPaymentNotFound as exc:
        raise _payment_refuse(db, exc)
    audit_operator(
        db, claims, action="delete_fuel_payment", target_type="fuel_payment",
        target_id=str(payment_id),
        summary=f"{payment.pay_date.isoformat()} {payment.amount_cents} cents deleted",
    )
    db.commit()
    return OkResponse(ok=True)
