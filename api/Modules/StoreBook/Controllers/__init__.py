"""StoreBook — Controllers.

  GET   /storebook/month?year=&month=   calendar month
  GET   /storebook/accounts             the chart of accounts
  PUT   /storebook/accounts             put departments on other lines
  GET   /storebook/lines                the sheet's lines and ready-made ones
  POST  /storebook/lines                add a line of the store's own
  PATCH /storebook/lines/{key}          rename / hide / show a line
  DELETE /storebook/lines/{key}         delete an unused own line
  GET   /storebook/{day}                one day's sheet + layout (reads only)
  PATCH /storebook/{day}                partial operator edit
  POST  /storebook/{day}/lock           lock / unlock
  POST  /storebook/{day}/restore        take back an imported value
  POST  /storebook/{day}/register       take the register's day close

The lines a store adds are its "custom fields" on screen (Chart of
accounts, Custom fields): ``custom_fields``, a box of its own.

The day is gated on the ``day_close`` resource — the Store Daily Book is the
same operator responsibility the Day close page carried, so the
permission an operator already has keeps working rather than
needing a new grant handed out before anyone can close a day.
"""
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import parse_iso_day
from api.Core.Database import get_db, lock_store
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services.principal import (
    require_permission, resolve_store_scope,
)
from api.Modules.StoreBook.Models import FIELD_GROUPS, StoreDailyEntry
from api.Modules.PosImport.Services.transactions import register_clock
from api.Modules.StoreBook.Requests import (
    StoreBookAccountsResponse, StoreBookAccountsUpdateRequest,
    StoreBookCardBrand, StoreBookCardBrandList, StoreBookCashInvoices,
    StoreBookSalesCheck,
    StoreBookLineCreateRequest, StoreBookLineRow, StoreBookLinesResponse,
    StoreBookLineUpdateRequest, StoreBookSheetLine,
    StoreBookDayResponse, StoreBookLockRequest, StoreBookMonthResponse,
    StoreBookMonthRow, StoreBookPreviousClosing, StoreBookRegisterDay, StoreBookRegisterItem,
    StoreBookRestoreRequest, StarterLineRow, StoreBookTotals, StoreBookUpdateRequest,
)
from api.Modules.StoreBook.Services import (
    DayLockedError, StoreBookError, column_totals,
    entry_for_reading, get_or_create_entry, month_summary, originals_for, over_short_cents,
    restore_original, set_lock, typed_zeros, update_entry,
)
from api.Modules.StoreBook.Services.accounts import (
    AccountDepartmentNotFound, overview, waiting_departments,
)
from api.Modules.StoreBook.Services.cash_purchases import (
    LINE as CASH_PURCHASES, cash_invoices,
)
from api.Modules.StoreBook.Services.department_line import place_departments
from api.Modules.StoreBook.Services.formulas import previous_entry, worked_day
from api.Modules.StoreBook.Services.payment_types import (
    PaymentTypeNotFound, check_line_name, days_with, delete_payment_type,
    first_answers, kinds, save_payment_types,
)
from api.Modules.StoreBook.Services.lines import (
    LineNotFound, add_line, bring_back, delete_line, layout_for, lines_overview,
    own_values, update_line,
)
from api.Modules.StoreBook.Services.day_transactions import (
    card_brands, chevron_rewards_cents, sales_checks,
)
from api.Modules.StoreBook.Services.stand_ins import stand_ins
from api.Modules.StoreBook.Services.starter_lines import (
    ready_for_store, starter_fields,
)
from api.Modules.StoreBook.Services.register_day import (
    RegisterDay, RegisterDayBeforeStart, RegisterDayNotReady, RegisterItem,
    before_register_start, fill_for_person, is_pending, pull_register_day, register_day,
    register_day_enabled, register_day_open, register_from_date,
    register_lines, register_report_days,
)

router = APIRouter(prefix="/storebook", tags=["storebook"])


def _register_items(items: list[RegisterItem]) -> list[StoreBookRegisterItem]:
    return [
        StoreBookRegisterItem(
            kind=i.kind, code=i.code, name=i.name,
            amount_cents=i.amount_cents,
        )
        for i in items
    ]


def _sales_check(
    db: Session, store_id: int, day: date,
) -> StoreBookSalesCheck | None:
    found = sales_checks(db, store_id, day, day).get(day)
    if found is None:
        return None
    return StoreBookSalesCheck(
        entry_date=day.isoformat(), transactions_cents=found[0],
        register_cents=found[1],
    )


def _card_brands(
    db: Session, store_id: int, day: date, register_values: dict[str, int] | None,
) -> list[StoreBookCardBrandList]:
    out: list[StoreBookCardBrandList] = []
    for brands in card_brands(db, store_id, day):
        register = (
            register_values.get(brands.line)
            if register_values is not None else None
        )
        out.append(StoreBookCardBrandList(
            line=brands.line,  # type: ignore[arg-type]
            rows=[
                StoreBookCardBrand(
                    group=r.group,  # type: ignore[arg-type]
                    name=r.name, amount_cents=r.amount_cents, count=r.count,
                )
                for r in brands.rows
            ],
            total_cents=brands.total_cents,
            register_cents=register,
            difference_cents=(
                brands.total_cents - register if register is not None else None
            ),
        ))
    return out


def _register_payload(
    db: Session, entry: StoreDailyEntry, figures: RegisterDay,
) -> StoreBookRegisterDay:
    """The register's day close beside the sheet. Reads only."""
    store_id = int(entry.store_id)
    here = stand_ins(db, entry)
    return StoreBookRegisterDay(
        has_data=figures.has_data,
        ready=figures.ready,
        pending=is_pending(entry, figures),
        problem=figures.problem,
        period_start=register_clock(figures.period_start),
        period_end=register_clock(figures.period_end),
        received_at=(
            figures.received_at.isoformat() if figures.received_at else None
        ),
        unmapped=_register_items(figures.unmapped),
        unplaced=_register_items(figures.unplaced),
        lines=[
            here.get(line, line) for line in register_lines(db, store_id)
        ],
        department_split=figures.department_split,
        period_count=figures.period_count,
        sales_check=_sales_check(db, store_id, entry.entry_date),
        card_brands=_card_brands(
            db, store_id, entry.entry_date,
            figures.values if figures.ready else None,
        ),
        chevron_rewards_cents=chevron_rewards_cents(
            db, store_id, entry.entry_date,
        ),
    )


def _day_payload(db: Session, entry: StoreDailyEntry) -> StoreBookDayResponse:
    store_id = int(entry.store_id)
    # The lines worked out from others (formulas, carried figures):
    # never stored, worked out on every read (``formulas``).
    worked = worked_day(db, store_id, entry)
    totals = column_totals(entry, worked.totals)
    # None for a store without the register feed, and for a day before
    # it was switched on: no register figure is shown (P16 part 2),
    # whatever an earlier pull left.
    figures = (
        register_day(db, store_id, entry.entry_date)
        if register_day_open(db, store_id, entry.entry_date) else None
    )
    here = stand_ins(db, entry)
    return StoreBookDayResponse(
        entry_date=entry.entry_date.isoformat(),
        store_id=store_id,
        values={
            **{
                key: int(getattr(entry, f"{key}_cents", 0) or 0)
                for column in FIELD_GROUPS
                for section in column["sections"]
                for field in section["fields"]
                for key in (field["key"],)
            },
            # The store's own lines (``line:<id>``).
            **own_values(db, store_id, entry),
            **worked.values,
        },
        originals={} if figures is None else {
            **{k: v for k, v in originals_for(entry).items() if k not in here},
            **figures.beside,
        },
        typed_zeros=sorted(typed_zeros(entry)),
        totals=StoreBookTotals(
            sales_cents=totals["sales"],
            tenders_cents=totals["tenders"],
            deposit_cents=totals["deposit"],
            over_short_cents=over_short_cents(entry, worked.totals),
        ),
        notes=entry.notes or "",
        is_locked=entry.locked_at is not None,
        locked_at=(
            entry.locked_at.isoformat() if entry.locked_at else None
        ),
        # The store's sheet: hidden lines left out unless this day
        # holds something on them, its own lines added.
        layout=layout_for(db, store_id, entry),  # type: ignore[arg-type]
        register_day=(
            None if figures is None else _register_payload(db, entry, figures)
        ),
        previous_closing=_previous_closing(db, entry),
        cash_invoices=_cash_invoices(db, entry),
    )


def _cash_invoices(
    db: Session, entry: StoreDailyEntry,
) -> StoreBookCashInvoices | None:
    day = entry.entry_date
    cents, count = cash_invoices(
        db, int(entry.store_id), day, day,
    ).get(day, (0, 0))
    if not count:
        return None
    return StoreBookCashInvoices(
        cents=cents, count=count,
        line=stand_ins(db, entry).get(CASH_PURCHASES, CASH_PURCHASES),
    )


def _previous_closing(
    db: Session, entry: StoreDailyEntry,
) -> StoreBookPreviousClosing | None:
    """The cash counted at the end of the sheet before this one."""
    before = previous_entry(db, entry)
    cents = int(before.closing_cash_cents or 0) if before is not None else 0
    if before is None or not cents:
        return None
    return StoreBookPreviousClosing(
        entry_date=before.entry_date.isoformat(), cents=cents,
    )


@router.get("/month", response_model=StoreBookMonthResponse)
def storebook_month_route(
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookMonthResponse:
    """Calendar month: the days that have a sheet, with each day's
    totals and lock state, plus month rollups for the header."""
    require_permission(claims, "day_close", "read")
    store_id = resolve_store_scope(claims)
    rows = month_summary(db, store_id, year, month)
    from calendar import monthrange
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])

    # Fuel rollups for the header cards come from the entries
    # themselves rather than a second query shape.
    entries = (
        db.query(StoreDailyEntry)
        .filter(
            StoreDailyEntry.store_id == store_id,
            StoreDailyEntry.entry_date >= first,
            StoreDailyEntry.entry_date <= last,
        )
        .all()
    )
    return StoreBookMonthResponse(
        year=year, month=month,
        rows=[
            StoreBookMonthRow(**r) for r in rows
        ],
        sales_checks=_month_checks(
            db, store_id, first, last,
        ),
        total_sales_cents=sum(r["sales_cents"] for r in rows),
        total_fuel_cents=sum(
            int(e.fuel_amount_cents or 0) for e in entries
        ),
    )


def _month_checks(
    db: Session, store_id: int, start: date, end: date,
) -> list[StoreBookSalesCheck]:
    """S4: the days of the month whose transactions and register day
    close both exist, from the day the register Daily book was switched
    on; none for a store without it."""
    if not register_day_enabled(db, store_id):
        return []
    since = register_from_date(db, store_id)
    return [
        StoreBookSalesCheck(
            entry_date=day.isoformat(), transactions_cents=mine,
            register_cents=theirs,
        )
        for day, (mine, theirs) in sorted(
            sales_checks(db, store_id, start, end).items(),
        )
        if since is None or day >= since
    ]


def _require_register_feed(db: Session, store_id: int) -> None:
    """The page is not there without the register feed (404)."""
    if not register_day_enabled(db, store_id):
        raise HTTPException(
            status_code=404,
            detail="The register feed is not switched on for this store.",
        )


def _accounts_payload(db: Session, store_id: int) -> StoreBookAccountsResponse:
    return StoreBookAccountsResponse(
        layout=layout_for(  # type: ignore[arg-type]
            db, store_id, include_hidden=True,
        ),
        lines=[StoreBookLineRow(**row) for row in lines_overview(db, store_id)],
        **overview(db, store_id),
    )


def _audit_lines(
    db: Session, claims: dict[str, Any], store_id: int, summary: str,
) -> None:
    audit_operator(
        db, claims, target_type="store_book_line", action="update",
        target_id=str(store_id), summary=summary[:500],
    )


# A built-in line's key, or ``line:<id>`` for the store's own.
_LINE_KEY = Path(..., min_length=1, max_length=40, pattern=r"^[a-z_]+$|^line:\d+$")


def _lines_payload(db: Session, store_id: int) -> StoreBookLinesResponse:
    """Every line of the sheet, what the register puts on it, and the
    ready-made lines the store may still add."""
    feed = register_day_enabled(db, store_id)
    chart = overview(db, store_id) if feed else None
    names: dict[str, list[str]] = {}
    for dept in chart["departments"] if chart else []:
        for key in {dept["line"], dept["discount_line"], dept["refund_line"]}:
            if key:
                names.setdefault(key, []).append(dept["name"])
    payments: dict[str, list[str]] = {}
    for pay in chart["payment_types"] if chart else []:
        if pay["line"]:
            payments.setdefault(pay["line"], []).append(pay["name"] or pay["code"])
    filled = {row["line"] for row in chart["fixed"]} if chart else set()
    return StoreBookLinesResponse(
        lines=[
            StoreBookSheetLine(
                **row, departments=names.get(row["key"], []),
                payment_types=payments.get(row["key"], []),
                register_fills=row["key"] in filled,
            )
            for row in lines_overview(db, store_id)
        ],
        ready=[
            StarterLineRow(**starter_fields(row))
            for row in ready_for_store(db, store_id, register=feed)
        ],
    )


# Before ``/{day}``, which would take "lines" for a date.
@router.get("/lines", response_model=StoreBookLinesResponse)
def storebook_lines_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookLinesResponse:
    """Chart of accounts, Custom fields. For every store with the Daily
    book, with a register or without one; the box is off for every store
    until the platform turns it on (owner, 2026-12-29)."""
    store_id = resolve_store_scope(claims)
    require_permission(claims, "custom_fields", "update")
    return _lines_payload(db, store_id)


@router.post("/lines", response_model=StoreBookLinesResponse)
def storebook_line_add_route(
    body: StoreBookLineCreateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookLinesResponse:
    """Add a line of the store's own to a column of its daily book. A
    name deleted there comes back as it was, with its days."""
    store_id = resolve_store_scope(claims)
    require_permission(claims, "custom_fields", "update")
    try:
        check_line_name(db, store_id, body.name, column=body.column)
        back = bring_back(
            db, store_id, name=body.name, column=body.column,
            user_id=int(claims["sub"]),
        )
        line = back or add_line(
            db, store_id, name=body.name, column=body.column,
            user_id=int(claims["sub"]), code=body.code,
            category=body.category, in_total=body.in_total,
            source=body.source, formula=body.formula,
            carry_from=body.carry_from,
        )
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    _audit_lines(
        db, claims, store_id,
        f"{'brought back' if back else 'added'} the daily book line "
        f"{line.name!r} ({line.column}, "
        f"{line.code}, {line.source}"
        + (f": {line.formula}" if line.formula else "")
        + (f": {line.carry_from}" if line.carry_from else "") + ")",
    )
    db.commit()
    return _lines_payload(db, store_id)


def _fill_days_that_waited(
    db: Session, claims: dict[str, Any], store_id: int,
    waited: set[int], said: dict[str, tuple[str, bool]],
) -> None:
    """The first answer for a department that waited (``waited``: who did
    before this save), or for a payment number (``said``: what each was
    before it), puts its money on the register's days too: for a payment
    number the days that have it, so one the register never sent touches
    no day. A ready-made number made another kind counts too: the days
    taken before it followed the program's answer, not the store's."""
    db.flush()
    days = register_report_days(db, store_id)
    if not waited - waiting_departments(db, store_id):
        has = days_with(db, store_id, first_answers(db, store_id, said))
        days = [d for d in days if d in has]
    if days:
        fill_for_person(db, claims, store_id, days)


@router.patch("/lines/{key}", response_model=StoreBookLinesResponse)
def storebook_line_update_route(
    body: StoreBookLineUpdateRequest,
    key: str = _LINE_KEY,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookLinesResponse:
    """Change the store's own line (name, code, category, column, in
    the total, formula or carried figure), or switch a built-in one off
    or on. A formula that does not work out is a 422 saying why."""
    store_id = resolve_store_scope(claims)
    require_permission(claims, "custom_fields", "update")
    try:
        check_line_name(
            db, store_id, body.name, column=body.column, key=key,
            switch_on=body.hidden is False,
        )
        changed = update_line(
            db, store_id, key, name=body.name, hidden=body.hidden,
            user_id=int(claims["sub"]), code=body.code,
            category=body.category, in_total=body.in_total,
            column=body.column, source=body.source, formula=body.formula,
            carry_from=body.carry_from,
        )
    except LineNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    if changed:
        _audit_lines(db, claims, store_id, f"daily book line {changed}")
    db.commit()
    return _lines_payload(db, store_id)


@router.delete("/lines/{key}", response_model=StoreBookLinesResponse)
def storebook_line_delete_route(
    key: str = _LINE_KEY,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookLinesResponse:
    """Delete a line of the store's own. The days that have money on it
    keep it. One a department or a payment type is on is refused (409),
    naming them."""
    store_id = resolve_store_scope(claims)
    require_permission(claims, "custom_fields", "delete")
    # Nobody puts a department on it meanwhile.
    lock_store(db, store_id)
    try:
        name = delete_line(db, store_id, key, user_id=int(claims["sub"]))
    except LineNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    _audit_lines(db, claims, store_id, f"deleted the daily book line {name!r}")
    db.commit()
    return _lines_payload(db, store_id)


# Before ``/{day}``, which would take "accounts" for a date.
@router.get("/accounts", response_model=StoreBookAccountsResponse)
def storebook_accounts_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookAccountsResponse:
    """The chart of accounts: which daily book line each register
    department's sales go to. Setup, so it needs Edit on the daily
    book, and only a store with the register feed has it."""
    store_id = resolve_store_scope(claims)
    _require_register_feed(db, store_id)
    require_permission(claims, "chart_of_accounts", "update")
    return _accounts_payload(db, store_id)


@router.put("/accounts", response_model=StoreBookAccountsResponse)
def storebook_accounts_update_route(
    body: StoreBookAccountsUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookAccountsResponse:
    """Put departments In, Out, on a line or on none (or back where
    the register has a place for them), and
    say what the register's payment type numbers are. All of it lands
    or none. The first answer for a department that waited, or for a
    payment number, fills the days that waited for it; any other change
    reaches a day already taken when it is opened. A locked day keeps its
    figures until it is unlocked."""
    store_id = resolve_store_scope(claims)
    _require_register_feed(db, store_id)
    require_permission(claims, "chart_of_accounts", "update")
    # Two people adding the same number wait for each other.
    lock_store(db, store_id)
    waited = waiting_departments(db, store_id)
    said = kinds(db, store_id)
    try:
        changed = place_departments(
            # Not sent = as stored (discount / refund lines).
            db, store_id,
            [c.model_dump(exclude_unset=True) for c in body.departments],
            user_id=int(claims["sub"]),
        ) if body.departments else []
        changed += save_payment_types(
            db, store_id, [p.model_dump() for p in body.payment_types],
            user_id=int(claims["sub"]),
        )
    except AccountDepartmentNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    if changed:
        audit_operator(
            db, claims, target_type="store_book_account", action="update",
            target_id=str(store_id),
            summary=(
                "changed the chart of accounts: " + "; ".join(changed)
            )[:500],
        )
        _fill_days_that_waited(db, claims, store_id, waited, said)
    db.commit()
    return _accounts_payload(db, store_id)


@router.delete(
    "/payment-types/{code}", response_model=StoreBookAccountsResponse,
)
def storebook_payment_type_delete_route(
    code: str = Path(..., pattern=r"^[A-Za-z0-9]{1,10}$"),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookAccountsResponse:
    """Take a payment type number this store does not have off the
    list: one typed by mistake, or one every store starts with. One the
    register has sent is refused (409)."""
    store_id = resolve_store_scope(claims)
    _require_register_feed(db, store_id)
    require_permission(claims, "chart_of_accounts", "delete")
    lock_store(db, store_id)
    try:
        changed = delete_payment_type(
            db, store_id, code, user_id=int(claims["sub"]),
        )
    except PaymentTypeNotFound as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except StoreBookError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, target_type="store_book_account", action="update",
        target_id=str(store_id),
        summary=("changed the chart of accounts: " + "; ".join(changed))[:500],
    )
    db.commit()
    return _accounts_payload(db, store_id)


@router.get("/{day}", response_model=StoreBookDayResponse)
def storebook_day_route(
    day: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookDayResponse:
    """One day's sheet. Reads only (invariant 17): a day nobody wrote
    on is shown empty and saved by its first write, so looking at a
    future day never puts a $0.00 day on the month calendar."""
    require_permission(claims, "day_close", "read")
    store_id = resolve_store_scope(claims)
    entry = entry_for_reading(db, store_id, parse_iso_day(day, field="day"))
    return _day_payload(db, entry)


@router.patch("/{day}", response_model=StoreBookDayResponse)
def storebook_update_route(
    day: str = Path(...),
    body: StoreBookUpdateRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookDayResponse:
    """Partial edit. A locked day is refused with 409 so the SPA
    can tell 'you need to unlock' apart from a validation error."""
    require_permission(claims, "day_close", "update")
    store_id = resolve_store_scope(claims)
    entry = get_or_create_entry(db, store_id, parse_iso_day(day, field="day"))

    values: dict[str, Any] = {}
    values.update(body.values or {})
    if body.notes is not None:
        values["notes"] = body.notes
    try:
        update_entry(db, entry, values)
    except DayLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except StoreBookError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    audit_operator(
        db, claims, target_type="store_daily_entry", action="update",
        target_id=entry.entry_date.isoformat(),
        summary=f"updated the daily book for {entry.entry_date}",
    )
    db.commit()
    return _day_payload(db, entry)


@router.post("/{day}/lock", response_model=StoreBookDayResponse)
def storebook_lock_route(
    day: str = Path(...),
    body: StoreBookLockRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookDayResponse:
    """Lock or unlock the day. Needs Edit on the store daily book
    AND the ``day_lock`` switch (same switch as the MSB daily
    book's lock)."""
    require_permission(claims, "day_close", "update")
    require_permission(claims, "day_lock", "update")
    store_id = resolve_store_scope(claims)
    entry = get_or_create_entry(db, store_id, parse_iso_day(day, field="day"))
    set_lock(db, entry, locked=body.locked, user_id=int(claims["sub"]))
    audit_operator(
        db, claims, target_type="store_daily_entry",
        action="lock" if body.locked else "unlock",
        target_id=entry.entry_date.isoformat(),
        summary=(
            f"{'locked' if body.locked else 'unlocked'} the daily book "
            f"for {entry.entry_date}"
        ),
    )
    db.commit()
    return _day_payload(db, entry)


@router.post("/{day}/restore", response_model=StoreBookDayResponse)
def storebook_restore_route(
    day: str = Path(...),
    body: StoreBookRestoreRequest = ...,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookDayResponse:
    """Take the register's number back for one overridden field."""
    require_permission(claims, "day_close", "update")
    store_id = resolve_store_scope(claims)
    _require_register_feed(db, store_id)
    entry = get_or_create_entry(db, store_id, parse_iso_day(day, field="day"))
    if before_register_start(db, store_id, entry.entry_date):
        # "Use" is not offered before the switch (P16 part 2).
        raise HTTPException(
            status_code=409,
            detail="This day is before the register Daily book was "
            "switched on, so it stays as it was.",
        )
    try:
        restore_original(db, entry, body.field_key)
    except DayLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except StoreBookError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    audit_operator(
        db, claims, target_type="store_daily_entry", action="update",
        target_id=entry.entry_date.isoformat(),
        summary=(
            f"restored the imported value for {body.field_key} "
            f"on {entry.entry_date}"
        ),
    )
    db.commit()
    return _day_payload(db, entry)


@router.post("/{day}/register", response_model=StoreBookDayResponse)
def storebook_register_route(
    day: str = Path(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StoreBookDayResponse:
    """Take the register's day close onto the sheet: empty boxes are
    filled, a box somebody typed in keeps its number and shows the
    register's beside it. The page calls this when it opens a day
    whose register figures it has not taken (``register_day.pending``),
    and from its Refresh button. A person asked, so a locked day is
    refused like any other edit."""
    require_permission(claims, "day_close", "update")
    store_id = resolve_store_scope(claims)
    _require_register_feed(db, store_id)
    entry = get_or_create_entry(db, store_id, parse_iso_day(day, field="day"))
    try:
        pull_register_day(db, entry)
    except (DayLockedError, RegisterDayNotReady, RegisterDayBeforeStart) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    audit_operator(
        db, claims, target_type="store_daily_entry", action="update",
        target_id=entry.entry_date.isoformat(),
        summary=(
            f"took the register's day close onto the daily book "
            f"for {entry.entry_date}"
        ),
    )
    db.commit()
    return _day_payload(db, entry)


__all__ = ["router"]
