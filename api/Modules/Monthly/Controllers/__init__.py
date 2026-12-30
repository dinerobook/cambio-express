"""Monthly module — Controllers (FastAPI router).

Mounts at `/api/v2/monthly/*`. Read-side endpoints:

  GET /monthly/months         → every (year, month) with a saved P&L
                                or a day in either daily book
  GET /monthly/labels         → the store's name for each P&L line
  PUT /monthly/labels         → rename P&L lines
  GET /monthly/{year}/{month} → single-month P&L, live from the daily
                                books + bank feed; 404 only when
                                nothing at all feeds the month
  POST /monthly/{year}/{month}/close, /reopen
                              → keep a month's figures, or let them move
  GET /monthly/{year}/{month}/transactions
                              → every dollar of the month, one row
                                each (flag `pl_transactions`)

JWT-required, scoped to the principal's store. Superadmin (no
store scope) → 403.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from api.Core.Audit import audit_operator
from api.Core.Clock import store_local_today
from api.Core.Database import get_db
from api.Core.Pagination import PaginationParams, pagination_dep, paginate_list
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Auth.Services import resolve_store_scope
from api.Modules.Auth.Services.principal import has_permission, require_permission
from api.Modules.Monthly.Repositories import list_logged_months
from api.Modules.Monthly.Requests.monthly import (
    MonthCloseRequest, MonthReopenResponse, ProfitOwnerShare, ProfitOwnersResponse,
    ProfitOwnersUpdateRequest,
)
from api.Modules.Monthly.Requests.tally import (
    TallyPlace, TallyReason, TallyResponse, TallyUnknown,
)
from api.Modules.Monthly.Requests.transactions import (
    StarterApplyRequest, StarterApplyResponse, StarterType, StarterTypesResponse,
)
from api.Modules.Monthly.Requests import (
    MonthLogged,
    MonthCloseChange,
    MonthCloseInfo,
    MonthlyAutoFigure,
    MonthlyCustomLine,
    MonthlyLabelsResponse,
    MonthlyLabelsUpdateRequest,
    MonthlyLeftOut,
    MonthlyLineLabelRow,
    MonthlyRangeResponse,
    MonthlyResponse,
    MonthlyReturnedChecks,
    MonthlyRow,
    MonthlyUpdateRequest,
    MonthsLoggedResponse,
    PLAcceptRequest,
    PLAcceptResponse,
    PLCategoryCreateRequest,
    PLCategoryListResponse,
    PLCategoryRenameRequest,
    PLCategoryResponse,
    PLCategoryRow,
    PLEntryCategoryRequest,
    PLEntryCategoryResponse,
    PLEntryTarget,
    PLTransactionCounts,
    PLTransactionRow,
    PLTransactionsResponse,
)
from api.Modules.Monthly.Services import (
    MONTHLY_LINE_DEFAULTS,
    MONTHLY_LINE_SECTIONS,
    MonthlySummary,
    UnknownMonthlyLineError,
    custom_line_labels,
    months_with_daily_entries,
    resolved_line_labels,
    set_line_labels,
    summarize_monthly,
    update_monthly,
)
from api.Modules.Monthly.Services.own_figures import FigureTooLarge
from datetime import date
from typing import Any


router = APIRouter()


def _returned_checks(
    db: Session, store_id: int, start: date, end: date,
) -> MonthlyReturnedChecks | None:
    """The Returned checks line, opened (Monthly INVARIANTS "Returned
    check gain/loss")."""
    from api.Modules.ReturnChecks.Services.rollups import story

    s = story(db, store_id, start, end)
    if not s.any:
        return None
    return MonthlyReturnedChecks(
        returned=s.returned, returned_count=s.returned_count,
        paid_back=s.paid_back, fees=s.fees, written_off=s.written_off,
        owed=s.owed, owed_count=s.owed_count,
    )


def _to_row(db: Session, s: MonthlySummary) -> MonthlyRow:
    from api.Modules.Monthly.Services.daily_feed import month_bounds

    r = s.row
    # Build a kwarg dict for every Pydantic field by introspecting
    # MonthlyRow's annotations — keeps the adapter from drifting
    # if a column is added / removed.
    mo_count, mo_charges = s.money_orders
    kw: dict[str, Any] = {
        "id": r.id if s.saved else None, "store_id": r.store_id,
        "year": int(r.year), "month": int(r.month),
        "notes": r.notes or "",
        "total_income":   s.total_income,
        "total_expenses": s.total_expenses,
        "net_profit":     s.net_profit,
        "taken_out":      s.taken_out,
        "bank_locked":    s.bank_lines,
        "daily_fed":      s.daily_fed,
        "auto_figures":   [
            MonthlyAutoFigure.model_validate(vars(f)) for f in s.auto_figures
        ],
        "own_lines":      sorted(s.own),
        "days_entered":   s.daily.days,
        "uncounted_days": s.uncounted_days,
        "money_order_count":   mo_count,
        "money_order_charges": mo_charges,
        "saved":          s.saved,
        "returned_checks": _returned_checks(
            db, int(r.store_id), *month_bounds(int(r.year), int(r.month))),
        "custom_lines":   [
            MonthlyCustomLine(
                id=c.id, slug=c.slug, name=c.name, section=c.section,
                amount=c.amount, parent=c.parent, parent_name=c.parent_name,
            )
            for c in s.custom
        ],
    }
    for f in MonthlyRow.model_fields:
        if f in kw:
            continue
        # Every line reads its live value (bank feed, daily books,
        # return-check workflow), not only what was last saved.
        kw[f] = s.value(f)
    return MonthlyRow(**kw)


def _shares(owners: list[Any]) -> list[ProfitOwnerShare]:
    return [ProfitOwnerShare(name=o.name, percent=o.share_bp / 100.0) for o in owners]


def _close_info(db: Session, sid: int, y: int, m: int) -> MonthCloseInfo | None:
    from api.Modules.Monthly.Services.closing import changes, find_close
    from api.Modules.Monthly.Services.monthly import live_summary
    from api.Modules.Tenancy.Models import User

    close = find_close(db, sid, y, m)
    if close is None:
        return None
    who = db.get(User, close.closed_by) if close.closed_by else None
    return MonthCloseInfo(
        closed_at=close.closed_at, tallied=bool(close.tallied),
        closed_by=str(who.full_name or who.username) if who is not None else "",
        changes=[
            MonthCloseChange(
                line=c.line, name=c.name, was=c.was_cents / 100.0, now=c.now_cents / 100.0,
            )
            for c in changes(close, live_summary(db, sid, y, m))
        ],
    )


def _refuse_closed(db: Session, sid: int, y: int, m: int) -> None:
    """409 while the month is closed: its P&L is changed by reopening
    it, never under it."""
    from api.Modules.Monthly.Services.closing import find_close

    if find_close(db, sid, y, m) is not None:
        raise HTTPException(status_code=409, detail={
            "code": "month_closed",
            "message": "This month is closed. Reopen it to change it.",
        })


def _month_labels(db: Session, store_id: int) -> dict[str, str]:
    """The store's name for each line, plus each of its own
    categories under its `plc_<id>` slug (Transactions tab rows and
    the statement name them from this one map)."""
    from api.Modules.Monthly.Services.custom_categories import (
        enabled, store_categories,
    )

    labels = resolved_line_labels(db, store_id)
    if enabled(db, store_id):
        labels.update({c.slug: str(c.name) for c in store_categories(db, store_id)})
    return labels


@router.get("/range", response_model=MonthlyRangeResponse)
def range_route(
    date_from: str = Query(..., alias="from", max_length=10),
    date_to: str = Query(..., alias="to", max_length=10),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthlyRangeResponse:
    """The P&L for any days (the Period P&L, merged into this page —
    Monthly INVARIANTS "Any date range"). Read-only. A month inside
    the range counts whole, typed lines included; a month the range
    cuts counts what has a day, and its typed lines come back in
    `left_out`. `monthly.read`; at most `range.MAX_DAYS` days."""
    from api.Core.Clock import parse_iso_day
    from api.Modules.Monthly.Services.range import MAX_DAYS, range_summary

    require_permission(claims, "monthly", "read")
    sid = resolve_store_scope(claims)
    d_from = parse_iso_day(date_from, field="from")
    d_to = parse_iso_day(date_to, field="to")
    if d_to < d_from:
        raise HTTPException(status_code=422, detail="The range ends before it starts.")
    if (d_to - d_from).days >= MAX_DAYS:
        raise HTTPException(status_code=422, detail="Pick three years or less.")
    s = range_summary(db, sid, d_from, d_to)
    kw: dict[str, Any] = {
        "id": None, "store_id": sid, "year": d_to.year, "month": d_to.month,
        "notes": "", "saved": False,
        "total_income": s.total_income, "total_expenses": s.total_expenses,
        "net_profit": s.net_profit, "taken_out": s.taken_out,
        "bank_locked": sorted(s.bank_locked),
        "daily_fed": sorted(s.daily_fed - s.bank_locked),
        "days_entered": s.days_entered,
        "uncounted_days": s.uncounted_days,
        "money_order_count": s.money_order_count,
        "money_order_charges": s.money_order_charges,
        "cash_carry_forward": 0.0,
        "returned_checks": _returned_checks(db, sid, d_from, d_to),
        "custom_lines": [MonthlyCustomLine(**c) for c in s.custom.values()],
    }
    for f in MonthlyRow.model_fields:
        if f not in kw:
            default = MonthlyRow.model_fields[f].default
            kw[f] = s.lines.get(f, 0.0) if isinstance(default, float) else default
    return MonthlyRangeResponse(
        report=MonthlyRow(**kw),
        labels=_month_labels(db, sid),
        date_from=d_from, date_to=d_to,
        whole_months=s.whole_months,
        left_out=[
            MonthlyLeftOut(line=x.line, amount=x.amount, year=x.year, month=x.month)
            for x in s.left_out
        ],
    )


@router.get("/months", response_model=MonthsLoggedResponse)
def months_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthsLoggedResponse:
    require_permission(claims, "monthly", "read")
    store_id = resolve_store_scope(claims)
    # A month with a day in either daily book has a P&L whether or
    # not anyone saved it, so it belongs in the picker too.
    pairs = set(list_logged_months(db, store_id))
    pairs |= months_with_daily_entries(db, store_id)
    return MonthsLoggedResponse(
        months=[
            MonthLogged(year=y, month=m)
            for y, m in sorted(pairs, reverse=True)
        ],
    )


# ── A store's own P&L categories ──────────────────────────────
#
# Declared before `/{year}/{month}`, which would otherwise catch
# `/categories/custom`. Monthly INVARIANTS "Store categories".


def _custom_on(db: Session, sid: int) -> None:
    from api.Modules.Monthly.Services.custom_categories import enabled
    if not enabled(db, sid):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "pl_transactions_off",
                "message": "Store categories come with the Transactions tab, which is not switched on for this store.",
            },
        )


def _category_row(c: Any, used: dict[int, int]) -> PLCategoryRow:
    return PLCategoryRow(
        id=int(c.id), slug=c.slug, name=str(c.name),
        section="income" if c.section == "income" else "expense",
        archived=c.archived_at is not None, in_use=used.get(int(c.id), 0),
        parent=str(c.parent or ""),
    )


def _category_or_404(db: Session, sid: int, cat_id: int) -> Any:
    from api.Modules.Monthly.Services.custom_categories import find_category
    row = find_category(db, sid, cat_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return row


def _category_answer(db: Session, sid: int, row: Any) -> PLCategoryResponse:
    from api.Modules.Monthly.Services.custom_categories import in_use
    return PLCategoryResponse(category=_category_row(row, in_use(db, sid)))


def _audit_category(db: Session, claims: dict[str, Any], action: str, row: Any, summary: str) -> None:
    audit_operator(
        db, claims, action=action, target_type="monthly_pl_category",
        target_id=str(row.id), target_label=str(row.name)[:160], summary=summary,
    )


@router.get("/categories/custom", response_model=PLCategoryListResponse)
def custom_categories_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLCategoryListResponse:
    """The store's own P&L categories, archived ones included."""
    from api.Modules.Monthly.Services.custom_categories import (
        enabled, in_use, store_categories,
    )
    require_permission(claims, "monthly", "read")
    sid = resolve_store_scope(claims)
    if not enabled(db, sid):
        return PLCategoryListResponse(enabled=False, rows=[])
    used = in_use(db, sid)
    return PLCategoryListResponse(
        enabled=True,
        rows=[_category_row(c, used) for c in store_categories(db, sid)],
    )


@router.post(
    "/categories/custom", response_model=PLCategoryResponse, status_code=201,
)
def create_custom_category_route(
    body: PLCategoryCreateRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLCategoryResponse:
    """Add a category. As many as the store likes (owner,
    2026-11-27); a name the store already uses is a 422."""
    from api.Modules.Monthly.Services.custom_categories import (
        CategoryError, create_category,
    )
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _custom_on(db, sid)
    try:
        row = create_category(db, sid, body.name, body.section, body.parent)
    except CategoryError as exc:
        raise HTTPException(status_code=422, detail={"field": "name", "message": str(exc)})
    _audit_category(
        db, claims, "monthly_category_create", row,
        f"section={row.section}" + (f" parent={row.parent}" if row.parent else ""),
    )
    db.commit()
    return _category_answer(db, sid, row)


@router.put("/categories/custom/{cat_id}", response_model=PLCategoryResponse)
def rename_custom_category_route(
    cat_id: int = Path(..., ge=1),
    body: PLCategoryRenameRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLCategoryResponse:
    """Rename a category. The rows on it stay on it: the id is what
    they point at."""
    from api.Modules.Monthly.Services.custom_categories import (
        CategoryError, rename_category,
    )
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _custom_on(db, sid)
    row = _category_or_404(db, sid, cat_id)
    before = str(row.name)
    try:
        rename_category(db, row, body.name)
    except CategoryError as exc:
        raise HTTPException(status_code=422, detail={"field": "name", "message": str(exc)})
    _audit_category(db, claims, "monthly_category_rename", row, f"from={before}"[:500])
    db.commit()
    return _category_answer(db, sid, row)


@router.post("/categories/custom/{cat_id}/archive", response_model=PLCategoryResponse)
def archive_custom_category_route(
    cat_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLCategoryResponse:
    """Take a category off the picker. The rows already on it keep
    counting on it; Restore puts it back."""
    from api.Core.Clock import utc_now
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _custom_on(db, sid)
    row = _category_or_404(db, sid, cat_id)
    if row.archived_at is None:
        row.archived_at = utc_now()
        _audit_category(db, claims, "monthly_category_archive", row, "archived")
        db.commit()
    return _category_answer(db, sid, row)


@router.get("/categories/starter", response_model=StarterTypesResponse)
def starter_types_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StarterTypesResponse:
    """The kinds of business with a starting list, and how many
    categories each holds (Setup → Categories, "Add starting
    categories")."""
    from api.Modules.Monthly.Services.starter_categories import TYPES, for_money_services
    require_permission(claims, "monthly", "read")
    resolve_store_scope(claims)
    counts = {k: 0 for k in TYPES}
    for t in for_money_services(db):
        if t.business_type in counts:
            counts[str(t.business_type)] += 1
    return StarterTypesResponse(types=[StarterType(key=k, count=n) for k, n in counts.items()])


@router.post("/categories/starter", response_model=StarterApplyResponse)
def starter_apply_route(
    body: StarterApplyRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> StarterApplyResponse:
    """Give the store the starting categories of one or more kinds of
    business (owner, 2026-12-18: several, a c-store can also do money
    services). A name the store already has is skipped, so pressing it
    twice adds nothing twice. Monthly INVARIANTS "Starting categories"."""
    from api.Modules.Monthly.Services.starter_categories import TemplateError, apply
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _custom_on(db, sid)
    try:
        res = apply(db, sid, body.business_types)
    except TemplateError as exc:
        raise HTTPException(status_code=422, detail={"field": "business_types", "message": str(exc)})
    if res.added:
        audit_operator(
            db, claims, action="monthly_category_starter",
            target_type="monthly_pl_category", target_id="",
            target_label=", ".join(sorted(set(body.business_types)))[:160],
            summary=f"Added {len(res.added)} starting categor"
                    f"{'y' if len(res.added) == 1 else 'ies'}",
            store_id=sid,
        )
    db.commit()
    return StarterApplyResponse(added=res.added, skipped=res.skipped)


@router.post("/categories/custom/{cat_id}/restore", response_model=PLCategoryResponse)
def restore_custom_category_route(
    cat_id: int = Path(..., ge=1),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLCategoryResponse:
    """Put an archived category back on the picker (422 if an active
    one has taken its name since)."""
    from api.Modules.Monthly.Services.custom_categories import _taken
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _custom_on(db, sid)
    row = _category_or_404(db, sid, cat_id)
    if row.archived_at is not None:
        if _taken(db, sid, str(row.name), but=int(row.id)):
            raise HTTPException(status_code=422, detail={
                "field": "name",
                "message": "The store already has a category with that name.",
            })
        row.archived_at = None
        _audit_category(db, claims, "monthly_category_restore", row, "restored")
        db.commit()
    return _category_answer(db, sid, row)


@router.get(
    "/{year}/{month}",
    response_model=MonthlyResponse,
)
def monthly_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthlyResponse:
    require_permission(claims, "monthly", "read")
    store_id = resolve_store_scope(claims)
    summary = summarize_monthly(db, store_id, int(year), int(month))
    if summary is None:
        raise HTTPException(
            status_code=404,
            detail="Nothing recorded for this month yet",
        )
    from api.Modules.Monthly.Services.closing import can_close, find_close, owners_of
    from api.Modules.Monthly.Services.ledger import pl_transactions_enabled
    return MonthlyResponse(
        report=_to_row(db, summary),
        labels=_month_labels(db, store_id),
        transactions_enabled=pl_transactions_enabled(db, store_id),
        close=_close_info(db, store_id, int(year), int(month)),
        can_close=can_close(int(year), int(month), store_local_today(db, store_id)),
        owners=_shares(owners_of(
            db, store_id, find_close(db, store_id, int(year), int(month)),
        )) if has_permission(claims, "profit_split", "read") else None,
    )


@router.get(
    "/{year}/{month}/transactions",
    response_model=PLTransactionsResponse,
)
def monthly_transactions_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    view: str = Query("all", pattern="^(review|in_pl|not_pl|all)$"),
    line: str = Query("", max_length=60),
    source: str = Query("", pattern="^(|bank|daily|other)$"),
    q: str = Query("", max_length=100),
    pagination: PaginationParams = Depends(pagination_dep),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLTransactionsResponse:
    """The Transactions tab: every dollar of the month, one row each,
    with the line it counts on (Services/ledger.py). Counted rows add
    up to the statement line by line.

    Needs the P&L (`monthly.read`) and the bank rows
    (`bank_sync.read`), and the store's `pl_transactions` switch
    (which needs `bank_matching`): off → 403. `line` narrows to one
    P&L line (the statement's drill-down), `source` to bank rows,
    the daily books or the rest, `q` searches the description (two
    characters or more). `counts` is the whole month, unfiltered."""
    from calendar import monthrange
    from dataclasses import asdict

    from api.Modules.Monthly.Services.entry_categories import target_options
    from api.Modules.Monthly.Services.ledger import (
        build_ledger, pl_transactions_enabled, view_counts,
    )

    require_permission(claims, "monthly", "read")
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    if not pl_transactions_enabled(db, sid):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "pl_transactions_off",
                "message": "The Transactions tab is not switched on for this store.",
            },
        )
    y, m = int(year), int(month)
    summary = summarize_monthly(db, sid, y, m)
    rows = build_ledger(db, sid, y, m, summary)
    counts = view_counts(rows)
    sources = {
        "bank": {"bank", "ach"},
        "daily": {"entry", "day", "service", "money_order_charges"},
        "other": {"returned_checks", "typed"},
    }
    needle = q.strip().lower() if len(q.strip()) >= 2 else ""
    picked = [
        r for r in rows
        if (view == "all" or r.view == view)
        and (not line or r.line == line)
        and (not source or r.source in sources[source])
        and (not needle or needle in r.description.lower())
    ]
    page = paginate_list(picked, pagination)
    return PLTransactionsResponse(
        rows=[
            PLTransactionRow.model_validate({
                **{k: v for k, v in asdict(r).items() if k != "section"},
                "amount": round(r.amount, 2), "bucket": r.bucket,
            })
            for r in page["rows"]
        ],
        total=page["total"], page=page["page"],
        total_pages=page["total_pages"],
        counts=PLTransactionCounts(**counts),
        total_income=summary.total_income if summary else 0.0,
        total_expenses=summary.total_expenses if summary else 0.0,
        net_profit=summary.net_profit if summary else 0.0,
        days_entered=summary.daily.days if summary else 0,
        days_in_month=monthrange(y, m)[1],
        suggested=sum(1 for r in rows if _acceptable(r)),
        entry_targets=[
            PLEntryTarget(slug=slug, label=label)
            for slug, label in target_options(db, sid)
        ],
    )


@router.get("/{year}/{month}/tally", response_model=TallyResponse)
def tally_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> TallyResponse:
    """The month-end tally: the money counted (cash, bank, on its way,
    owed) against the P&L, and what is on one side only
    (Services/tally.py). It lists bank rows, so it needs
    `bank_sync.read` beside `monthly.read`. Read only."""
    from api.Modules.Monthly.Services.tally import FIRST_MONTH, Tally, tally_month

    require_permission(claims, "monthly", "read")
    require_permission(claims, "bank_sync", "read")
    sid = resolve_store_scope(claims)
    y, m = int(year), int(month)
    started = (y, m) >= FIRST_MONTH
    t = (tally_month(db, sid, y, m, today=store_local_today(db, sid)) if started
         else Tally(date(y, m, 1), None))

    def reasons(rows: list[Any]) -> list[TallyReason]:
        return [TallyReason(
            key=r.key, amount=r.cents / 100.0, day=r.day, text=r.text,
            transaction_id=r.transaction_id) for r in rows]

    return TallyResponse(
        started=started, opening_day=t.start, as_of=t.as_of, final=t.final,
        tallies=t.tallies,
        places=[TallyPlace(key=p.key, opening=p.opening_cents / 100.0,
                           closing=p.closing_cents / 100.0)
                for p in t.places if p.opening_cents or p.closing_cents],
        opening=t.opening_cents / 100.0, closing=t.closing_cents / 100.0,
        net_profit=t.net_profit_cents / 100.0, taken_out=t.taken_out_cents / 100.0,
        gap=t.gap_cents / 100.0, reasons=reasons(t.reasons),
        unexplained=t.unexplained_cents / 100.0,
        unknown=[TallyUnknown(key=u.key, text=u.text) for u in t.unknown],
        slow=reasons(t.slow),
    )


def _acceptable(r: Any) -> bool:
    """A daily entry still on its own line, with a suggestion. A bank
    row's suggestion is answered in Reconcile, never here (owner,
    2026-12-23)."""
    return bool(
        r.suggested_slug and r.txn_id is None
        and r.entry_id is not None and not r.entry_category)


@router.post(
    "/{year}/{month}/transactions/accept",
    response_model=PLAcceptResponse,
)
def accept_suggestions_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    body: PLAcceptRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLAcceptResponse:
    """Put daily book entries on their suggested P&L line: the ones in
    `entry_ids`, or every one of the month ("Accept all"). The daily
    book's money is untouched. Bank rows are answered in Reconcile
    (`POST /bank/suggestions/accept`). One audit row for the batch."""
    from api.Modules.Monthly.Services.ledger import (
        build_ledger, pl_transactions_enabled,
    )

    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    if not pl_transactions_enabled(db, sid):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "pl_transactions_off",
                "message": "The Transactions tab is not switched on for this store.",
            },
        )
    y, m = int(year), int(month)
    _refuse_closed(db, sid, y, m)
    wanted = set(body.entry_ids)
    moved = _put_entries(db, sid, [
        (int(r.entry_id), r.suggested_slug)
        for r in build_ledger(db, sid, y, m, summarize_monthly(db, sid, y, m))
        if _acceptable(r) and r.entry_id is not None
        and (not wanted or int(r.entry_id) in wanted)
    ])
    if moved:
        audit_operator(
            db, claims,
            action="accept_entry_suggestions",
            target_type="daily_line_item",
            target_id=f"{y}-{m:02d}",
            target_label=f"{y}-{m:02d}",
            summary=(
                f"accepted={len(moved)} entries="
                + ",".join(str(i) for i in moved)
            )[:500],
        )
    db.commit()
    return PLAcceptResponse(accepted=len(moved))


def _put_entries(db: Session, sid: int, picks: list[tuple[int, str]]) -> list[int]:
    """Put each daily entry on its suggested line; answer the ids
    moved. A locked day does not stop it: the daily book's money is
    untouched."""
    from api.Modules.DailyBook.Models import DailyLineItem
    from api.Modules.Monthly.Services.entry_categories import (
        is_valid_target, movable_kinds,
    )

    kinds = movable_kinds()
    moved: list[int] = []
    for entry_id, slug in picks:
        item = db.get(DailyLineItem, entry_id)
        if (
            item is None or int(item.store_id) != sid
            or str(item.kind) not in kinds or item.pl_category
            or not is_valid_target(db, sid, slug)
        ):
            continue
        setattr(item, "pl_category", slug)
        moved.append(entry_id)
    return moved


@router.put(
    "/entries/{entry_id}/category",
    response_model=PLEntryCategoryResponse,
)
def entry_category_route(
    entry_id: int = Path(..., ge=1),
    body: PLEntryCategoryRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PLEntryCategoryResponse:
    """Put a cash / check expense or purchase entry on another expense
    line of the P&L, or back on its own (`slug` ""). Monthly
    INVARIANTS "Daily entries on another line". Moves no money in the
    daily book, so a locked day is fine. Needs `monthly.update` and
    the switch; another store's entry is a 404, a kind that cannot
    move or a line the store cannot pick is a 422. Audited."""
    from api.Modules.DailyBook.Models import DailyLineItem
    from api.Modules.Monthly.Services.entry_categories import (
        is_valid_target, movable_kinds,
    )
    from api.Modules.Monthly.Services.ledger import pl_transactions_enabled

    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    if not pl_transactions_enabled(db, sid):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "pl_transactions_off",
                "message": "The Transactions tab is not switched on for this store.",
            },
        )
    item = db.get(DailyLineItem, entry_id)
    if item is None or int(item.store_id) != sid:
        raise HTTPException(status_code=404, detail="Entry not found.")
    if str(item.kind) not in movable_kinds():
        raise HTTPException(
            status_code=422,
            detail="Only cash and check expenses and purchases can go on another line.",
        )
    _refuse_closed(db, sid, item.report_date.year, item.report_date.month)
    slug = body.slug.strip()
    if slug and not is_valid_target(db, sid, slug):
        raise HTTPException(
            status_code=422, detail="Pick one of the store's expense lines.",
        )
    before = str(item.pl_category or "") or "-"
    setattr(item, "pl_category", slug or None)
    audit_operator(
        db, claims,
        action="monthly_entry_category",
        target_type="daily_line_item",
        target_id=str(entry_id),
        target_label=f"{item.report_date.isoformat()} {item.kind}",
        summary=f"{before} -> {slug or '-'}",
    )
    db.commit()
    return PLEntryCategoryResponse(entry_id=entry_id, entry_category=slug)


@router.put(
    "/{year}/{month}",
    response_model=MonthlyResponse,
)
def update_monthly_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    body: MonthlyUpdateRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthlyResponse:
    """Save the month. `figures` holds the lines the person changed:
    each counts instead of what fills the line by itself, and null
    goes back to that (Monthly INVARIANTS "The person's own figure").
    A plain value sent for a line the bank or the daily books speak
    for this month is left out, so what was typed on it stays.

    JWT-required. Principal's store_id MUST match the URL scope
    (cross-store / superadmin → 403). Admin role required (the
    legacy admin-side route is gated by admin_required).

    Auto-creates the row when missing.
    """
    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    _refuse_closed(db, sid, int(year), int(month))
    payload = body.model_dump(exclude_unset=True)
    notes_sent = "notes" in payload
    notes = payload.pop("notes", "")
    figures = payload.pop("figures", {})
    fields = {k: v for k, v in payload.items() if v is not None}
    try:
        update_monthly(
            db,
            store_id=sid, year=int(year), month=int(month),
            fields=fields, notes=notes,
            figures=figures, user_id=int(claims["sub"]),
        )
    except UnknownMonthlyLineError as exc:
        raise HTTPException(status_code=422, detail={
            "field": exc.field,
            "message": f"'{exc.field}' is not a line of this store's P&L.",
        }) from exc
    except FigureTooLarge as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Names the lines the operator sent, never the amounts (the P&L
    # numbers are sensitive) — INVARIANTS.md "Audit invariants".
    touched = sorted({*fields, *(k for k, v in figures.items() if v is not None)})
    back = sorted(k for k, v in figures.items() if v is None)
    touched += ["notes"] if notes_sent else []
    said = ["saved " + ", ".join(touched) if touched else "saved"]
    if back:
        said.append("automatic again: " + ", ".join(back))
    audit_operator(
        db, claims,
        action="update_monthly",
        target_type="monthly",
        target_id=f"{int(year)}-{int(month):02d}",
        target_label=f"{int(year)}-{int(month):02d}",
        summary="; ".join(said)[:500],
    )
    db.commit()
    summary = summarize_monthly(db, sid, int(year), int(month))
    if summary is None:
        raise HTTPException(
            status_code=500, detail="Monthly disappeared after save",
        )
    return MonthlyResponse(
        report=_to_row(db, summary),
        labels=_month_labels(db, sid),
    )


@router.put("/owners", response_model=ProfitOwnersResponse)
def save_owners_route(
    body: ProfitOwnersUpdateRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ProfitOwnersResponse:
    """Save who owns the store and each one's share of the profit, all
    together: they add up to 100% (422 with a `field` when not). Needs
    `profit_split.update`. A closed month keeps its own. Audited."""
    from api.Modules.Monthly.Services.profit_split import SplitError, save_owners

    require_permission(claims, "profit_split", "update")
    sid = resolve_store_scope(claims)
    try:
        owners = save_owners(db, sid, [(o.name, o.percent) for o in body.owners])
    except SplitError as exc:
        raise HTTPException(status_code=422, detail={
            "field": "owners", "message": str(exc),
        }) from exc
    audit_operator(
        db, claims, action="profit_owners_update", target_type="store",
        target_id=str(sid), target_label="Profit split",
        summary=(", ".join(f"{o.name} {o.share_bp / 100:g}%" for o in owners)
                 or "removed")[:500],
    )
    db.commit()
    return ProfitOwnersResponse(owners=_shares(owners))


@router.post("/{year}/{month}/close", response_model=MonthCloseInfo)
def close_month_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    body: MonthCloseRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthCloseInfo:
    """Keep the month's P&L as it stands (Services/closing.py). Needs
    its own box, `month_close.update`. 409 with a `code` when it is
    not over, does not tally, or cannot be tallied and the person did
    not say to close it anyway (`without_tally`). Audited."""
    from api.Modules.Monthly.Services.closing import CannotClose, close_month

    require_permission(claims, "month_close", "update")
    sid = resolve_store_scope(claims)
    y, m = int(year), int(month)
    try:
        close = close_month(
            db, sid, y, m, user_id=int(claims["sub"]),
            today=store_local_today(db, sid), without_tally=body.without_tally,
        )
    except CannotClose as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": exc.message},
        ) from exc
    _audit_close(db, claims, "month_close", y, m,
                 "closed" if close.tallied else "closed without a tally")
    db.commit()
    info = _close_info(db, sid, y, m)
    assert info is not None
    return info


@router.post("/{year}/{month}/reopen", response_model=MonthReopenResponse)
def reopen_month_route(
    year: int = Path(..., ge=2000, le=2100),
    month: int = Path(..., ge=1, le=12),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthReopenResponse:
    """Open a closed month again: its P&L is live from now on. Needs
    `month_close.update`; an open month answers `reopened: false`.
    Audited."""
    from api.Modules.Monthly.Services.closing import find_close

    require_permission(claims, "month_close", "update")
    sid = resolve_store_scope(claims)
    y, m = int(year), int(month)
    close = find_close(db, sid, y, m)
    if close is None:
        return MonthReopenResponse(reopened=False)
    db.delete(close)
    _audit_close(db, claims, "month_reopen", y, m, "reopened")
    db.commit()
    return MonthReopenResponse(reopened=True)


def _audit_close(
    db: Session, claims: dict[str, Any], action: str, y: int, m: int, summary: str,
) -> None:
    audit_operator(
        db, claims, action=action, target_type="monthly",
        target_id=f"{y}-{m:02d}", target_label=f"{y}-{m:02d}", summary=summary,
    )


# ── P&L line names ────────────────────────────────────────────
#
# The P&L ships with the names the first customers used — "Boost
# Mobile", "Money order rent", "EmagineNet / tech" — and a store in
# a different line of business recognises about half of them. These
# two endpoints let it use its own words. What they change is a
# label and nothing else: the column keeps its name, so every bank
# rule, every tagged transaction and every month already closed
# still point at the same place. See `Services/labels.py`.


def _labels_payload(db: Session, store_id: int) -> MonthlyLabelsResponse:
    from api.Modules.BankSync.Services import BANK_PL_CATEGORIES

    from api.Modules.Monthly.Services.labels import (
        OFFERED_ONLY_IN_USE, hidden_lines,
    )

    custom = custom_line_labels(db, store_id)
    hidden = hidden_lines(db, store_id)
    taggable = set(BANK_PL_CATEGORIES.values())
    return MonthlyLabelsResponse(lines=[
        MonthlyLineLabelRow(
            field=field,
            label=custom.get(field) or default,
            default_label=default,
            is_custom=field in custom,
            section=MONTHLY_LINE_SECTIONS[field],
            is_slot=field in OFFERED_ONLY_IN_USE,
            bank_taggable=field in taggable,
            hidden=field in hidden,
        )
        for field, default in MONTHLY_LINE_DEFAULTS.items()
    ])


@router.get("/labels", response_model=MonthlyLabelsResponse)
def monthly_labels_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthlyLabelsResponse:
    """Every renameable P&L line with the store's name for it.

    Read-permission only: an employee who can see the P&L should
    see it under the same names the admin does.
    """
    require_permission(claims, "monthly", "read")
    return _labels_payload(db, resolve_store_scope(claims))


@router.put("/labels", response_model=MonthlyLabelsResponse)
def update_monthly_labels_route(
    body: MonthlyLabelsUpdateRequest = Body(...),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MonthlyLabelsResponse:
    """Rename P&L lines. Partial — only the lines in the body are
    touched, and an empty value resets one to its shipped default.

    Renaming is a per-store bookkeeping decision, so it takes
    `monthly.update` (the same right as editing the month) and
    writes an audit row naming the lines that moved.
    """
    from api.Modules.Monthly.Services.labels import hidden_lines, set_line_hidden

    require_permission(claims, "monthly", "update")
    sid = resolve_store_scope(claims)
    before = custom_line_labels(db, sid)
    was_hidden = hidden_lines(db, sid)
    try:
        set_line_labels(db, sid, body.labels)
        for field, hide in body.hidden.items():
            set_line_hidden(db, sid, field, hide)
    except UnknownMonthlyLineError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "field": exc.field,
                "message": f"'{exc.field}' is not a renameable P&L line.",
            },
        ) from exc
    after = custom_line_labels(db, sid)
    changed = sorted(
        f for f in set(before) | set(after)
        if before.get(f) != after.get(f)
    )
    if changed:
        audit_operator(
            db, claims,
            action="monthly_labels_update",
            target_type="monthly_line_label",
            target_id="",
            target_label=", ".join(
                f"{f} → {after.get(f) or MONTHLY_LINE_DEFAULTS[f]}"
                for f in changed
            )[:200],
            summary=f"Renamed {len(changed)} P&L line"
                    f"{'' if len(changed) == 1 else 's'}",
            store_id=sid,
        )
    now_hidden = hidden_lines(db, sid)
    flipped = sorted(was_hidden ^ now_hidden)
    if flipped:
        audit_operator(
            db, claims,
            action="monthly_lines_hidden",
            target_type="monthly_line_label",
            target_id="",
            target_label=", ".join(
                f"{f} {'hidden' if f in now_hidden else 'shown'}" for f in flipped
            )[:200],
            summary=f"Hid or showed {len(flipped)} P&L line"
                    f"{'' if len(flipped) == 1 else 's'}",
            store_id=sid,
        )
    db.commit()
    return _labels_payload(db, sid)
