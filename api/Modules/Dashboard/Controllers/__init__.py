"""Dashboard module — Controllers (FastAPI router).

Mounts at `/api/v2/dashboard/*`. Single read-only endpoint:

    GET /dashboard/summary  → the landing payload, shaped by box

The payload follows the boxes the caller holds, never the role's
name (owner, 2026-12-08):

  - ``dashboard_overview.read`` → "overview": KPIs, company-of-month
    rollup, recent transfers / batches, bank-account peek,
    today / this-month report status.
  - ``dashboard.read``          → "day": today's transfers +
    same-day totals.

Every block inside is gated on its own box as well.

A platform login (superadmin, staff, support) has no store here: its
dashboard is ``GET /superadmin/dashboard``.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.Core.Clock import local_today
from api.Core.Database import get_db
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Dashboard.Requests import DashboardSummaryResponse
from typing import Any


router = APIRouter()


def _sales_by_day(
    db: Session, store_id: int, first: date, today: date,
) -> dict[date, int]:
    """Day → its sales in cents: the Daily book's, the same figure the
    Retail P&L counts, so a store that types its book by hand sees its
    sales too; a day with none on the book takes its register closes'.
    Never both. The overview and "my day" both read this one."""
    from sqlalchemy import func

    from api.Modules.DayClose.Models import RegisterClose
    from api.Modules.RetailPL.Services.day_sales import book_sales_by_day

    closes = (
        db.query(
            RegisterClose.report_date,
            func.coalesce(func.sum(RegisterClose.gross_sales_cents), 0),
        )
        .filter(
            RegisterClose.store_id == store_id,
            RegisterClose.report_date >= first,
            RegisterClose.report_date <= today,
        )
        .group_by(RegisterClose.report_date)
        .all()
    )
    return {
        **{day: int(cents or 0) for day, cents in closes},
        **book_sales_by_day(db, store_id, first, today),
    }


def _latest_day_sales(
    db: Session, store_id: int, today: date,
) -> dict[str, Any] | None:
    """"My day"'s store sales: today's, else the last day that has any
    (30 days back), so the tile shows a real number first thing in the
    morning."""
    from datetime import timedelta

    by_day = _sales_by_day(db, store_id, today - timedelta(days=29), today)
    if not by_day:
        return None
    day = max(by_day)
    return {"date": day.isoformat(), "amount": by_day[day] / 100.0}


def _top_departments(
    db: Session, store_id: int, today: date,
) -> dict[str, Any] | None:
    """The five departments that sold most on the last booked day."""
    from api.Modules.DayClose.Models import RegisterClose
    from api.Modules.DayClose.Services import day_summary

    latest = (
        db.query(RegisterClose.report_date)
        .filter(
            RegisterClose.store_id == store_id,
            RegisterClose.report_date <= today,
        )
        .order_by(RegisterClose.report_date.desc())
        .first()
    )
    if latest is None:
        return None
    # Payouts (a minus department) sold nothing.
    sold = sorted(
        (
            t for t in day_summary(db, store_id, latest[0]).department_totals
            if t.amount_cents > 0
        ),
        key=lambda t: (-t.amount_cents, t.department.name or ""),
    )[:5]
    if not sold:
        return None
    return {
        "date": latest[0].isoformat(),
        "rows": [
            {"name": t.department.name or "", "amount": t.amount_cents / 100.0}
            for t in sold
        ],
    }


def _register_activity(
    db: Session, store_id: int, today: date,
) -> dict[str, Any] | None:
    """What the register itself did on the latest booked day
    (D-4): ticket count, voids, refunds, and fuel.

    Every competitor's dashboard leads with these because they are
    the numbers a manager scans for trouble — a void count that
    jumps, a refund that should not be there. We have had the data
    since transactions were persisted; this surfaces it.

    ``None`` until the store has booked a business day from its
    register, so a store that keys its book by hand never sees an
    empty block.

    Fuel gallons deliberately exclude cancelled lines, like every
    other total in this codebase: a voided pump sale did not move
    fuel.

    Receipts, total rung, refunds and fuel count sales and refunds
    only (``counts_toward_sales``). A void keeps the grand total of
    a ticket nobody paid for, and Passport writes most of a void's
    lines as normal, so filtering on line status alone lets it in;
    register opens and financial events are not receipts. The
    voided-tickets tile counts what Transactions' "Voided tickets" tab
    lists, where it links.
    """
    from sqlalchemy import func

    from api.Modules.PosImport.Models import (
        PosTransaction, PosTransactionLine,
    )
    from api.Modules.PosImport.Services.transactions import (
        counts_toward_sales,
    )

    # The day the books show it on (one date for a register day).
    latest = (
        db.query(PosTransaction.reporting_date)
        .filter(
            PosTransaction.store_id == store_id,
            PosTransaction.reporting_date.isnot(None),
        )
        .order_by(PosTransaction.reporting_date.desc())
        .first()
    )
    if latest is None:
        return None
    target = latest[0]

    # A fuel prepay deposit its completion superseded is the same
    # ticket rung twice: the completion restates it in full, so
    # counting both would double the receipt and its money.
    base = db.query(PosTransaction).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.reporting_date == target,
        PosTransaction.superseded.is_(False),
    )
    counted = base.filter(counts_toward_sales())
    receipts = counted.count()
    voided = db.query(PosTransaction).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.reporting_date == target,
        PosTransaction.kind == "void",
    ).count()
    refunds = counted.filter(PosTransaction.kind == "refund").count()
    rung_cents = (
        counted.with_entities(
            func.coalesce(func.sum(PosTransaction.grand_total_cents), 0),
        ).scalar() or 0
    )

    fuel = (
        db.query(
            func.coalesce(func.sum(PosTransactionLine.gallons), 0.0),
            func.coalesce(func.sum(PosTransactionLine.amount_cents), 0),
        )
        .join(
            PosTransaction,
            PosTransaction.id == PosTransactionLine.transaction_id,
        )
        .filter(
            counts_toward_sales(),
            PosTransactionLine.store_id == store_id,
            PosTransactionLine.reporting_date == target,
            PosTransactionLine.is_fuel.is_(True),
            PosTransactionLine.status != "cancel",
        )
        .one()
    )

    return {
        "date": target.isoformat(),
        "is_today": target == today,
        "receipts": receipts,
        "voided_tickets": voided,
        "refunds": refunds,
        "total_rung": int(rung_cents) / 100.0,
        "fuel_gallons": float(fuel[0] or 0.0),
        "fuel_sales": int(fuel[1] or 0) / 100.0,
    }


def _recent_receipts(
    db: Session, store_id: int, limit: int = 6,
) -> list[dict[str, Any]]:
    """The last few tickets, for the receipts panel. Newest first.
    Tickets only: no register open or till event, and no prepay deposit
    beside the completion that replaced it. A voided ticket stays, with
    its pill."""
    from sqlalchemy import and_, func, or_

    from api.Modules.PosImport.Models import PosTransaction
    from api.Modules.PosImport.Services.transactions import (
        cashier_names, counts_toward_sales, register_stamp, store_timezone,
    )

    tz = store_timezone(db, store_id)
    names = cashier_names(db, store_id)
    rows = (
        db.query(PosTransaction)
        .filter(
            PosTransaction.store_id == store_id,
            or_(counts_toward_sales(), and_(
                PosTransaction.kind == "void",
                PosTransaction.training_mode.is_(False),
            )),
        )
        .order_by(
            PosTransaction.reporting_date.desc(),
            func.coalesce(
                PosTransaction.ended_at, PosTransaction.started_at,
            ).desc(),
            PosTransaction.id.desc(),
        )
        .limit(limit)
        .all()
    )
    return [
        {
            "id": t.id,
            "transaction_no": t.transaction_no or "",
            "register_id": t.register_id or "",
            "cashier_id": t.cashier_id or "",
            "cashier_name": names.get(t.cashier_id or "", ""),
            "kind": t.kind or "",
            # What the panel shows: the event's own end time, else its
            # start (the Transactions page's rule).
            "ended_at": register_stamp(t.ended_at or t.started_at, tz),
            "business_date": (t.reporting_date or t.business_date).isoformat(),
            "total": int(t.grand_total_cents or 0) / 100.0,
            "has_voided_line": bool(t.has_voided_line),
        }
        for t in rows
    ]


def _lottery_snapshot(
    db: Session, store_id: int, today: date,
) -> dict[str, Any] | None:
    """Latest lottery day-close rollup. Prefers today; falls back
    to the most recent counted day. None until the store has any
    active packs or counts."""
    from api.Modules.Lottery.Models import LotteryDayCount, LotteryPack
    from api.Modules.Lottery.Services import day_summary as lottery_day

    active_packs = (
        db.query(LotteryPack)
        .filter_by(store_id=store_id, status="active").count()
    )
    target = today
    if not (
        db.query(LotteryDayCount.id)
        .filter_by(store_id=store_id, report_date=today).first()
    ):
        latest = (
            db.query(LotteryDayCount.report_date)
            .filter_by(store_id=store_id)
            .order_by(LotteryDayCount.report_date.desc())
            .first()
        )
        if latest is None and active_packs == 0:
            return None
        if latest is not None:
            target = latest[0]
    summary = lottery_day(db, store_id, target)
    return {
        "date": target.isoformat(),
        "tickets_sold": summary.total_sold,
        "value": summary.total_value_cents / 100.0,
        "uncounted_active_packs": summary.uncounted_active_packs,
    }


def _sales_block(
    db: Session, store_id: int, today: date,
) -> dict[str, Any]:
    """Store-sales rollup (D-1, generic store dashboard), in dollars,
    over ``_sales_by_day``. ``trend`` is the last 14 calendar days,
    zero-filled, oldest first — feeds the daily-sales line chart."""
    from datetime import timedelta

    month_start = date(today.year, today.month, 1)
    trend_start = today - timedelta(days=13)
    first = min(month_start, today - timedelta(days=29))
    by_day = _sales_by_day(db, store_id, first, today)

    def _sum_between(start: date, end: date) -> float:
        return sum(
            cents for day, cents in by_day.items() if start <= day <= end
        ) / 100.0

    trend = [
        {
            "date": day.isoformat(), "amount": by_day.get(day, 0) / 100.0,
        }
        for day in (trend_start + timedelta(days=i) for i in range(14))
    ]
    return {
        "today": _sum_between(today, today),
        "yesterday": _sum_between(
            today - timedelta(days=1), today - timedelta(days=1),
        ),
        "month_to_date": _sum_between(month_start, today),
        "d7": _sum_between(today - timedelta(days=6), today),
        "d15": _sum_between(today - timedelta(days=14), today),
        "d30": _sum_between(today - timedelta(days=29), today),
        "trend": trend,
        "hourly": _hourly_block(db, store_id),
    }


def _transfers_rollup(
    db: Session, store_id: int, today: date,
) -> dict[str, float]:
    """Money-transfer volume over the same windows the sales and
    purchase blocks use, so the period table can put all three
    side by side.

    Cancelled and rejected transfers are excluded through the
    shared ``EXCLUDED_TRANSFER_STATUSES`` list rather than a literal
    here — money that never moved does not belong in a volume
    figure, and the spelling of "cancelled" is exactly the thing
    that has gone wrong before.
    """
    from datetime import timedelta

    from sqlalchemy import func

    from api.Modules.Transfers.Models import EXCLUDED_TRANSFER_STATUSES
    from api.Modules.Transfers.Models import Transfer

    def _sum_since(start: date) -> float:
        # send_amount is a DollarView property, not a column —
        # SQL has to sum the cents column (P0-3 convention).
        cents = (
            db.query(func.coalesce(
                func.sum(Transfer.send_amount_cents), 0,
            ))
            .filter(
                Transfer.store_id == store_id,
                Transfer.send_date >= start,
                Transfer.send_date <= today,
                Transfer.status.notin_(EXCLUDED_TRANSFER_STATUSES),
                Transfer.is_send,  # a payout is cash out, not volume
            )
            .scalar()
        )
        return float(cents or 0) / 100.0

    return {
        "today": _sum_since(today),
        "d7": _sum_since(today - timedelta(days=6)),
        "d15": _sum_since(today - timedelta(days=14)),
        "d30": _sum_since(today - timedelta(days=29)),
    }


def _hourly_block(db: Session, store_id: int) -> dict[str, Any] | None:
    """Hourly-sales chart data (G-3): the two most recent business
    days with hour buckets — "current" is live for an in-progress
    day (the Gilbarco agent increments buckets per transaction).
    None until the store has any hourly data."""
    from api.Modules.DayClose.Models import HourlySale

    dates = [
        d for (d,) in db.query(HourlySale.report_date)
        .filter_by(store_id=store_id)
        .distinct()
        .order_by(HourlySale.report_date.desc())
        .limit(2)
        .all()
    ]
    if not dates:
        return None
    rows = (
        db.query(HourlySale)
        .filter(
            HourlySale.store_id == store_id,
            HourlySale.report_date.in_(dates),
        )
        .all()
    )

    # A bucket's ``hour`` is its slot from the day's midnight
    # (PosImport reporting_date.hour_slot): -1 is 11 PM the night
    # before, 24 is midnight the next day. The chart runs over every
    # slot either day used, in time order, plus the whole of 0-23.
    current, previous = dates[0], (dates[1] if len(dates) > 1 else None)
    slots = sorted(
        set(range(24))
        | {int(r.hour) for r in rows if r.report_date in (current, previous)},
    )

    def _series(day: date) -> list[float]:
        sums = dict.fromkeys(slots, 0.0)
        for r in rows:
            if r.report_date == day:
                sums[int(r.hour)] += float(r.amount_cents or 0) / 100.0
        return [round(sums[s], 2) for s in slots]

    cur = _series(current)
    prev = _series(previous) if previous else None
    return {
        "current_date": current.isoformat(),
        "previous_date": previous.isoformat() if previous else None,
        "slots": slots,
        "current": cur,
        "previous": prev,
        "current_total": round(sum(cur), 2),
        "previous_total": round(sum(prev), 2) if prev else None,
    }


def _purchases_block(
    db: Session, store_id: int, today: date,
) -> dict[str, Any]:
    """Purchase-invoice rollup (module_price_book). Totals are the
    derived subtotal + tax + other, summed in SQL."""
    from datetime import timedelta

    from sqlalchemy import func

    from api.Modules.Catalog.Models import PurchaseInvoice

    total_expr = func.coalesce(func.sum(
        PurchaseInvoice.subtotal_cents
        + PurchaseInvoice.tax_cents
        + PurchaseInvoice.other_cents,
    ), 0)

    def _sum_since(start: date) -> float:
        cents = (
            db.query(total_expr)
            .filter(
                PurchaseInvoice.store_id == store_id,
                PurchaseInvoice.invoice_date >= start,
                PurchaseInvoice.invoice_date <= today,
            )
            .scalar()
        )
        return float(cents or 0) / 100.0

    open_q = (
        db.query(func.count(PurchaseInvoice.id), total_expr)
        .filter(
            PurchaseInvoice.store_id == store_id,
            PurchaseInvoice.status == "open",
        )
        .one()
    )
    return {
        "today": _sum_since(today),
        "d7": _sum_since(today - timedelta(days=6)),
        "d15": _sum_since(today - timedelta(days=14)),
        "d30": _sum_since(today - timedelta(days=29)),
        "open_count": int(open_q[0] or 0),
        "open_total": float(open_q[1] or 0) / 100.0,
    }


def _clocked_in_block(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Who is on the clock right now — open TimeClockEntry rows
    (clock_out_at IS NULL) joined to the roster for names."""
    from api.Modules.Tenancy.Models import StoreEmployee
    from api.Modules.TimeClock.Models import TimeClockEntry

    rows = (
        db.query(TimeClockEntry, StoreEmployee)
        .join(
            StoreEmployee,
            StoreEmployee.id == TimeClockEntry.store_employee_id,
        )
        .filter(
            TimeClockEntry.store_id == store_id,
            TimeClockEntry.clock_out_at.is_(None),
        )
        .order_by(TimeClockEntry.clock_in_at)
        .all()
    )
    return [
        {
            "name": emp.name or "",
            "clock_in_at": (
                entry.clock_in_at.isoformat()
                if entry.clock_in_at else None
            ),
        }
        for entry, emp in rows
    ]


def _retail_only(modules: list[str]) -> bool:
    return (
        "module_day_close" in modules
        and "module_money_services" not in modules
    )


def _pl_month_block(
    db: Session, store: Any, store_id: int, claims: dict[str, Any],
    today: date, summary: Any, modules: list[str],
) -> dict[str, Any] | None:
    """The dashboard's Monthly P&L tile: this month's live income,
    expenses and net (``summarize_monthly``, so it matches /monthly
    line for line), the days entered, and how many bank rows still
    need a person.

    Only on the store's numbers view (``dashboard_overview.read``)
    and only for someone who also holds the Monthly P&L
    (``monthly.read``); anyone else gets nothing, so the figures
    never leave the server for them. ``to_reconcile`` is None unless the
    person can tag bank rows and the store has bank sync on (the
    bell's bank item asks the same two things).

    A store with no money services has its profit on the Retail P&L (the
    Monthly one knows neither its fuel nor its lottery commission), so
    its tile is that statement: ``retail`` True, ``total_income`` its
    gross profit."""
    from api.Modules.Auth.Services.principal import has_permission
    from api.Modules.Billing.Services.feature_flags import (
        store_feature_enabled,
    )
    from api.Modules.BankSync.Services.reconcile import to_reconcile_count

    if not has_permission(claims, "monthly", "read"):
        return None
    to_reconcile = (
        to_reconcile_count(db, store_id)
        if has_permission(claims, "bank_sync", "update")
        and store_feature_enabled(db, store, "bank_sync")
        else None
    )
    if _retail_only(modules):
        from calendar import monthrange

        from api.Modules.RetailPL.Services import retail_pl
        pl = retail_pl(
            db, store_id, date(today.year, today.month, 1),
            date(today.year, today.month, monthrange(today.year, today.month)[1]),
        )
        return {
            "year": today.year,
            "month": today.month,
            "retail": True,
            "total_income": pl.gross_profit_cents / 100.0,
            "total_expenses": pl.expenses_cents / 100.0,
            "net_profit": pl.net_profit_cents / 100.0,
            "days_entered": pl.days_in_book,
            "to_reconcile": to_reconcile,
        }
    return {
        "year": today.year,
        "month": today.month,
        "retail": False,
        "total_income": summary.total_income if summary else 0.0,
        "total_expenses": summary.total_expenses if summary else 0.0,
        "net_profit": summary.net_profit if summary else 0.0,
        "days_entered": summary.daily.days if summary else 0,
        "to_reconcile": to_reconcile,
    }


def _admin_summary(
    db: Session, store_id: int, claims: dict[str, Any],
) -> dict[str, Any]:
    from api.Modules.BankSync.Models import StripeBankAccount
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.Billing.Services.feature_flags import (
        enabled_module_flags,
    )
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Models import EXCLUDED_TRANSFER_STATUSES
    from api.Modules.Transfers.Models import Transfer
    from api.Modules.Transfers.Services import store_mt_companies
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    # The store's calendar day, not the server's UTC one.
    today = local_today(store.timezone)
    month_start = date(today.year, today.month, 1)

    # The dashboard is module-driven (P1-10): each enabled module
    # contributes its section; disabled modules cost zero queries.
    # R-1 layers permission gates on top: a block renders only when
    # the principal can READ its backing resource, so a user with a
    # custom overlay ("no numbers") gets no financial payloads at
    # all — this is enforcement, not just hidden UI.
    from api.Modules.Auth.Services.principal import has_permission

    def _can(resource: str) -> bool:
        return has_permission(claims, resource, "read")

    modules = enabled_module_flags(db, store)
    money_services = (
        "module_money_services" in modules and _can("transfers")
    )

    total_transfers = today_transfers = pending_ach = 0
    recent_transfers: list[Any] = []
    recent_batches: list[Any] = []
    company_stats: list[dict[str, Any]] = []
    if money_services:
        total_transfers = (
            db.query(Transfer).filter_by(store_id=store_id).count()
        )
        today_transfers = (
            db.query(Transfer)
            .filter_by(store_id=store_id, send_date=today).count()
        )
        # ACH batches are their own box (Batches), not Transfers.
        pending_ach = (
            db.query(ACHBatch)
            .filter_by(store_id=store_id, reconciled=False).count()
        ) if _can("batches") else 0
        recent_transfers = (
            db.query(Transfer).filter_by(store_id=store_id)
            .order_by(Transfer.created_at.desc()).limit(8).all()
        )
        if _can("batches"):
            from api.Modules.Batches.Services import recent_store_batches
            recent_batches = recent_store_batches(db, store_id, 5)

        from sqlalchemy import func
        co_q = (db.query(
            Transfer.company,
            func.count(Transfer.id),
            func.coalesce(func.sum(Transfer.send_amount_cents), 0) / 100.0,
            func.coalesce(func.sum(Transfer.fee_cents), 0) / 100.0,
        ).filter(
            Transfer.store_id == store_id,
            Transfer.send_date >= month_start,
            Transfer.status.notin_(EXCLUDED_TRANSFER_STATUSES),
            Transfer.is_send,  # a payout is cash out, not volume
        ).group_by(Transfer.company).all())
        co_by_name = {co: (int(c or 0), float(t or 0), float(f or 0))
                      for co, c, t, f in co_q}
        for co in store_mt_companies(store):
            count, total, fees = co_by_name.get(co, (0, 0.0, 0.0))
            company_stats.append({
                "company": co, "count": count, "total": total,
                "fees": fees,
            })

    top_departments = (
        _top_departments(db, store_id, today)
        if "module_day_close" in modules and _can("day_close")
        else None
    )
    lottery = (
        _lottery_snapshot(db, store_id, today)
        if "module_lottery" in modules and _can("lottery")
        else None
    )

    # Generic store blocks (D-1): sales-first dashboard. Each block
    # renders only when its module is on AND the principal can read
    # its resource; clocked-in follows time_clock.read (the time
    # clock isn't module-gated).
    sales = (
        _sales_block(db, store_id, today)
        if "module_day_close" in modules and _can("day_close")
        else None
    )
    purchases = (
        _purchases_block(db, store_id, today)
        if "module_price_book" in modules and _can("purchases")
        else None
    )
    clocked_in = (
        _clocked_in_block(db, store_id)
        if _can("time_clock") else []
    )
    # What the register did (D-4). Same gate as the rest of the
    # store-book block — it is the same permission and the same
    # module.
    register = (
        _register_activity(db, store_id, today)
        if "module_day_close" in modules and _can("day_close")
        else None
    )
    recent_receipts = (
        _recent_receipts(db, store_id)
        if "module_day_close" in modules and _can("day_close")
        else []
    )
    transfers_rollup = (
        _transfers_rollup(db, store_id, today)
        if "module_money_services" in modules and _can("transfers")
        else None
    )

    today_report = (
        db.query(DailyReport)
        .filter_by(store_id=store_id, report_date=today).first()
        if _can("daily_book") else None
    )
    # The store's Monthly P&L net (live bank feed included), so the
    # KPI matches /monthly rather than the legacy model property. A
    # retail-only store's tile is its Retail P&L (``_pl_month_block``).
    from api.Modules.Monthly.Services import summarize_monthly
    month_summary = (
        summarize_monthly(db, store_id, today.year, today.month)
        if _can("monthly") and not _retail_only(modules) else None
    )
    pl_month = _pl_month_block(
        db, store, store_id, claims, today, month_summary, modules,
    )
    stripe_accounts = (
        db.query(StripeBankAccount)
        .filter_by(store_id=store_id, enabled=True)
        .order_by(StripeBankAccount.connected_at.desc()).limit(3).all()
        if _can("bank_sync") else []
    )

    return {
        "today": today.isoformat(),
        "modules": modules,
        "top_departments": top_departments,
        "lottery": lottery,
        "sales": sales,
        "purchases": purchases,
        "clocked_in": clocked_in,
        "register": register,
        "recent_receipts": recent_receipts,
        "transfers_rollup": transfers_rollup,
        "pl_month": pl_month,
        "kpis": {
            "total_transfers": total_transfers,
            "today_transfers": today_transfers,
            "pending_ach": pending_ach,
            "today_report_entered": today_report is not None,
        },
        "company_stats": company_stats,
        "recent_transfers": [
            {
                "id": t.id, "send_date": t.send_date.isoformat(),
                "sender_name": t.sender_name, "company": t.company,
                "send_amount": float(t.send_amount or 0),
                "status": t.status,
            }
            for t in recent_transfers
        ],
        "recent_batches": [
            {
                "id": b.batch.id, "ach_date": b.batch.ach_date.isoformat(),
                "company": b.batch.company,
                "ach_amount": float(b.batch.ach_amount or 0),
                "variance": b.variance,
                "status": b.batch.status,
            }
            for b in recent_batches
        ],
        "stripe_accounts": [
            {
                "id": a.id,
                "display_name": a.display_name,
                "institution_name": a.institution_name,
                "last4": a.last4,
                "last_balance": float(a.last_balance or 0),
                "last_balance_as_of": (
                    a.last_balance_as_of.isoformat()
                    if a.last_balance_as_of else None
                ),
            }
            for a in stripe_accounts
        ],
    }


def _employee_summary(
    db: Session, store_id: int, claims: dict[str, Any],
) -> dict[str, Any]:
    from api.Modules.Auth.Services.principal import has_permission
    from api.Modules.Billing.Services.feature_flags import (
        enabled_module_flags,
    )
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Models import Transfer

    def _can(resource: str) -> bool:
        return has_permission(claims, resource, "read")

    store = db.get(Store, store_id)
    today = local_today(store.timezone if store is not None else None)
    modules = enabled_module_flags(db, store)
    rows = []
    if "module_money_services" in modules and _can("transfers"):
        rows = (
            db.query(Transfer)
            .filter_by(store_id=store_id, send_date=today)
            .order_by(Transfer.created_at.desc()).all()
        )
    return {
        "today": today.isoformat(),
        "modules": modules,
        "store_sales": (
            _latest_day_sales(db, store_id, today)
            if "module_day_close" in modules and _can("day_close")
            else None
        ),
        "lottery": (
            _lottery_snapshot(db, store_id, today)
            if "module_lottery" in modules and _can("lottery")
            else None
        ),
        # A cashier gets the register numbers too — the void count
        # on their own shift is exactly what they should be able to
        # see without asking a manager.
        "register": (
            _register_activity(db, store_id, today)
            if "module_day_close" in modules and _can("day_close")
            else None
        ),
        "today_transfers": [
            {
                "id": t.id,
                "created_at": (
                    t.created_at.isoformat() if t.created_at else None
                ),
                "sender_name": t.sender_name,
                "company": t.company,
                "service_type": t.service_type or "Money Transfer",
                "payment_method": t.payment_method or "cash",
                "send_amount": float(t.send_amount or 0),
                "fee": float(t.fee or 0),
                "recipient_name": t.recipient_name,
                "country": t.country,
                "confirm_number": t.confirm_number,
                "status": t.status,
            }
            for t in rows
        ],
        # A payout is cash paid out, so it is not "sent"; it gets its
        # own total (INVARIANTS.md "Payouts").
        "totals": {
            "sent": sum(float(t.send_amount or 0) for t in rows if t.is_send),
            "paid_out": sum(
                float(t.send_amount or 0) for t in rows if t.is_payout
            ),
            "fees": sum(float(t.fee or 0) for t in rows),
            "count": len(rows),
        },
    }


@router.get(
    "/summary", response_model=None,
    responses={200: {"model": DashboardSummaryResponse}},
)
def dashboard_summary(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """The landing payload for /app/dashboard, chosen by box, never
    by the login's role name (owner, 2026-12-08): the store's
    numbers (``dashboard_overview.read``) or "my day"
    (``dashboard.read``). Returns ``{view, ...payload}`` so the SPA
    renders the matching panel without a second round-trip. Each
    section inside is gated on its own box too."""
    from api.Modules.Auth.Services.principal import has_permission
    store_id = claims.get("store_id")
    if not store_id:
        raise HTTPException(
            status_code=400,
            detail="No store context — sign in to a store first.",
        )
    if has_permission(claims, "dashboard_overview", "read"):
        return {
            "view": "overview",
            **_admin_summary(db, int(store_id), claims),
        }
    if has_permission(claims, "dashboard", "read"):
        return {
            "view": "day",
            **_employee_summary(db, int(store_id), claims),
        }
    raise HTTPException(
        status_code=403, detail="Missing permission: dashboard.read",
    )
