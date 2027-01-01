"""Dashboard module — Controllers (FastAPI router).

Mounts at `/api/v2/dashboard/*`:

    GET /dashboard/summary        → the store's Dashboard
    GET /dashboard/profit-months  → the past months of a profit card
    PUT /dashboard/cards          → the person's own choice of cards

One Dashboard for everybody (owner, 2026-12-30: "jis k pass role k
ander permission hongi usko dikhenga ... subka dashboard same"). Either
of its two boxes opens it, and each card is there for whoever holds the
card's own box, never by the role's name and never by which other box
the person has. The table of cards, boxes and modules is
``api/Modules/Dashboard/SCENARIOS.md``.

A platform login (superadmin, staff, support) has no store here: its
dashboard is ``GET /superadmin/dashboard``.
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from api.Core.Clock import local_today
from api.Core.Database import get_db
from api.Modules.Auth.Controllers import get_principal
from api.Modules.Dashboard.Requests import (
    DashboardCards, DashboardSummaryResponse, ProfitMonthsResponse,
)
from api.Modules.Dashboard.Services.cards import read_cards, save_cards
from api.Modules.Dashboard.Services.profit_months import profit_months
from api.Modules.Dashboard.Services.transfers import rollup, transfer_days
from typing import Any, Literal


router = APIRouter()


def _sales_by_day(
    db: Session, store_id: int, first: date, today: date,
) -> dict[date, int]:
    """Day → its sales in cents: the Daily book's, the same figure the
    Retail P&L counts, so a store that types its book by hand sees its
    sales too; a day with none on the book takes its register closes'.
    Never both. Every sales card reads this one."""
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
    """The store sales of someone without the store's numbers: today's,
    else the last day that has any (30 days back), so the tile shows a
    real number first thing in the morning."""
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
    from api.Modules.DayClose.Services import department_totals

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
            t for t in department_totals(db, store_id, latest[0])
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
    """What the register itself did on the latest day it sent
    transactions of (D-4): ticket count, voids, refunds, and fuel.
    They come in one by one, so on an open day it is that day so far.

    Every competitor's dashboard leads with these because they are
    the numbers a manager scans for trouble — a void count that
    jumps, a refund that should not be there. We have had the data
    since transactions were persisted; this surfaces it.

    ``None`` until the register has sent a transaction, so a store
    that keys its book by hand never sees an empty block.

    Fuel gallons deliberately exclude cancelled lines, like every
    other total in this codebase: a voided pump sale did not move
    fuel.

    Receipts, total rung, refunds and fuel count sales and refunds
    only (``counts_toward_sales``). A void keeps the grand total of
    a ticket nobody paid for, and Passport writes most of a void's
    lines as normal, so filtering on line status alone lets it in;
    register opens and financial events are not receipts. All by the
    register day (``reporting_date``): the Transactions page the tiles
    link to lists by each sale's own date, so it can differ by what was
    rung after a close (``PosImport/SCENARIOS.md``, "Known").
    """
    from sqlalchemy import func

    from api.Modules.PosImport.Models import (
        PosTransaction, PosTransactionLine,
    )
    from api.Modules.PosImport.Services.transactions import (
        counts_toward_sales,
    )

    # The day the books show it on (one date for a register day). A sale
    # rung after tonight's close carries tomorrow's: it does not take
    # today's figures off the page.
    latest = db.query(PosTransaction.reporting_date).filter(
        PosTransaction.store_id == store_id,
        PosTransaction.reporting_date.isnot(None),
    ).order_by(PosTransaction.reporting_date.desc())
    target = (
        latest.filter(PosTransaction.reporting_date <= today).limit(1).scalar()
        or latest.limit(1).scalar()
    )
    if target is None:
        return None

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
        cashier_names, counts_toward_sales, register_clock,
    )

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
            "ended_at": register_clock(t.ended_at or t.started_at),
            "business_date": (t.reporting_date or t.business_date).isoformat(),
            "total": int(t.grand_total_cents or 0) / 100.0,
            "has_voided_line": bool(t.has_voided_line),
        }
        for t in rows
    ]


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
    derived subtotal + tax + other, summed in SQL. What was bought
    counts once it is verified, as in the Retail P&L; what is owed is
    owed before that too."""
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
                PurchaseInvoice.verified_at.is_not(None),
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
            PurchaseInvoice.is_to_pay,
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


def _to_reconcile(db: Session, store: Any, claims: dict[str, Any]) -> int | None:
    """How many bank rows still need a person. None unless this person
    can tag bank rows and the store has bank sync on (the bell's bank
    item asks the same two things)."""
    from api.Modules.Auth.Services.principal import has_permission
    from api.Modules.BankSync.Services.reconcile import to_reconcile_count
    from api.Modules.Billing.Services.feature_flags import (
        store_feature_enabled,
    )
    if not (
        has_permission(claims, "bank_sync", "update")
        and store_feature_enabled(db, store, "bank_sync")
    ):
        return None
    return to_reconcile_count(db, int(store.id))


def _pl_cards(
    db: Session, store: Any, today: date,
    *, monthly: bool, retail: bool, to_reconcile: int | None,
) -> dict[str, Any]:
    """The two profit cards: the Monthly P&L's, and the Retail P&L's. A
    store that does both businesses has both statements, and no money is
    on the two (owner, 2026-12-30: "dono alag module"). The bank rows
    still to reconcile are the store's, so they are said once, on the
    first card there is."""
    cards = {
        "pl_month": (
            _pl_month_block(db, int(store.id), today) if monthly else None),
        "retail_pl_month": (
            _retail_pl_month_block(db, int(store.id), today) if retail else None),
    }
    first = next((card for card in cards.values() if card is not None), None)
    if first is not None:
        first["to_reconcile"] = to_reconcile
    return cards


def _pl_month_block(db: Session, store_id: int, today: date) -> dict[str, Any]:
    """The Monthly P&L card: this month's live income, expenses and net
    (``summarize_monthly``, so it matches /monthly line for line) and
    the days entered."""
    from api.Modules.Monthly.Services import summarize_monthly
    summary = summarize_monthly(db, store_id, today.year, today.month)
    return {
        "year": today.year,
        "month": today.month,
        "total_income": summary.total_income if summary else 0.0,
        "total_expenses": summary.total_expenses if summary else 0.0,
        "net_profit": summary.net_profit if summary else 0.0,
        "days_entered": summary.daily.days if summary else 0,
        "to_reconcile": None,
    }


def _retail_pl_month_block(
    db: Session, store_id: int, today: date,
) -> dict[str, Any]:
    """The Retail P&L card: that statement for this month, its gross
    profit as the income."""
    from calendar import monthrange

    from api.Modules.RetailPL.Services import retail_pl
    pl = retail_pl(
        db, store_id, today.replace(day=1),
        today.replace(day=monthrange(today.year, today.month)[1]),
    )
    return {
        "year": today.year,
        "month": today.month,
        "total_income": pl.gross_profit_cents / 100.0,
        "total_expenses": pl.expenses_cents / 100.0,
        "net_profit": pl.net_profit_cents / 100.0,
        "days_entered": pl.days_in_book,
        "to_reconcile": None,
    }


def _month_by_company(
    db: Session, store: Any, store_id: int, today: date,
) -> list[dict[str, Any]]:
    """This month's sends by company, every company the store works
    with, sent or not."""
    from sqlalchemy import func

    from api.Modules.Transfers.Models import EXCLUDED_TRANSFER_STATUSES
    from api.Modules.Transfers.Models import Transfer
    from api.Modules.Transfers.Services import store_mt_companies

    rows = (db.query(
        Transfer.company,
        func.count(Transfer.id),
        func.coalesce(func.sum(Transfer.send_amount_cents), 0) / 100.0,
        func.coalesce(func.sum(Transfer.fee_cents), 0) / 100.0,
    ).filter(
        Transfer.store_id == store_id,
        Transfer.send_date >= date(today.year, today.month, 1),
        Transfer.status.notin_(EXCLUDED_TRANSFER_STATUSES),
        Transfer.is_send,  # a payout is cash out, not volume
    ).group_by(Transfer.company).all())
    by_name = {co: (int(c or 0), float(t or 0), float(f or 0))
               for co, c, t, f in rows}
    stats = []
    for co in store_mt_companies(store):
        count, total, fees = by_name.get(co, (0, 0.0, 0.0))
        stats.append({"company": co, "count": count, "total": total, "fees": fees})
    return stats


def _recent_transfers(db: Session, store_id: int) -> list[dict[str, Any]]:
    from api.Modules.Transfers.Models import Transfer
    rows = (
        db.query(Transfer).filter_by(store_id=store_id)
        .order_by(Transfer.created_at.desc()).limit(8).all()
    )
    return [
        {
            "id": t.id, "send_date": t.send_date.isoformat(),
            "sender_name": t.sender_name, "company": t.company,
            "send_amount": float(t.send_amount or 0),
            "status": t.status,
        }
        for t in rows
    ]


def _todays_transfers(
    db: Session, store_id: int, today: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every transfer of the day, newest first, and their totals."""
    from api.Modules.Transfers.Models import Transfer
    rows = (
        db.query(Transfer)
        .filter_by(store_id=store_id, send_date=today)
        .order_by(Transfer.created_at.desc()).all()
    )
    return [
        {
            "id": t.id,
            "created_at": t.created_at.isoformat() if t.created_at else None,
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
    ], {
        # A payout is cash paid out, so it is not "sent"; it gets its
        # own total (INVARIANTS.md "Payouts").
        "sent": sum(float(t.send_amount or 0) for t in rows if t.is_send),
        "paid_out": sum(float(t.send_amount or 0) for t in rows if t.is_payout),
        "fees": sum(float(t.fee or 0) for t in rows),
        "count": len(rows),
    }


def _recent_batches(db: Session, store_id: int) -> list[dict[str, Any]]:
    from api.Modules.Batches.Services import recent_store_batches
    return [
        {
            "id": b.batch.id, "ach_date": b.batch.ach_date.isoformat(),
            "company": b.batch.company,
            "ach_amount": float(b.batch.ach_amount or 0),
            "variance": b.variance,
            "status": b.batch.status,
        }
        for b in recent_store_batches(db, store_id, 5)
    ]


def _bank_accounts(db: Session, store_id: int) -> list[dict[str, Any]]:
    from api.Modules.BankSync.Models import StripeBankAccount
    rows = (
        db.query(StripeBankAccount)
        .filter_by(store_id=store_id, enabled=True)
        .order_by(StripeBankAccount.connected_at.desc()).limit(3).all()
    )
    return [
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
        for a in rows
    ]


def _for_an_old_page(summary: dict[str, Any]) -> dict[str, Any]:
    """The same answer for a page opened before the one Dashboard went
    live (2026-12-30): it reads these without asking whether they are
    there, so a null would crash it. Goes in the next release, with
    ``view`` and ``one`` (BACKLOG)."""
    empty: dict[str, Any] = {
        "recent_receipts": [], "clocked_in": [], "stripe_accounts": [],
        "company_stats": [], "recent_transfers": [], "recent_batches": [],
        "today_transfers": [],
        "totals": {"sent": 0.0, "paid_out": 0.0, "fees": 0.0, "count": 0},
    }
    kpis = {"total_transfers": 0, "today_transfers": 0, "pending_ach": 0}
    return {
        **summary,
        **{k: v for k, v in empty.items() if summary[k] is None},
        "kpis": {
            k: kpis.get(k) if v is None else v
            for k, v in summary["kpis"].items()
        },
    }


def _person(db: Session, claims: dict[str, Any]) -> Any:
    """The login this Dashboard is for."""
    from api.Modules.Tenancy.Models import User
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


def _dashboard_store(claims: dict[str, Any]) -> int:
    """The signed-in person's store, for whoever holds one of the two
    boxes that open the Dashboard."""
    from api.Modules.Auth.Services.principal import has_permission
    store_id = claims.get("store_id")
    if not store_id:
        raise HTTPException(
            status_code=400,
            detail="No store context — sign in to a store first.",
        )
    if not (
        has_permission(claims, "dashboard", "read")
        or has_permission(claims, "dashboard_overview", "read")
    ):
        raise HTTPException(
            status_code=403, detail="Missing permission: dashboard.read",
        )
    return int(store_id)


def _summary(
    db: Session, store_id: int, claims: dict[str, Any],
) -> dict[str, Any]:
    """Every card of the Dashboard, null where it is not this person's.

    A card shows by its module and its own box. The areas nearly every
    login holds to do their work (the Daily book, transfers, the time
    clock) say two things here: today's work (``dashboard.read``) and
    the store's totals (``dashboard_overview.read``), so those cards ask
    that box too. A card not shown costs no query."""
    from api.Modules.Auth.Services.principal import has_permission
    from api.Modules.Batches.Models import ACHBatch
    from api.Modules.Billing.Services.feature_flags import (
        enabled_module_flags, store_feature_enabled,
    )
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.Tenancy.Models import Store
    from api.Modules.Transfers.Models import Transfer

    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found.")

    def _can(resource: str) -> bool:
        return has_permission(claims, resource, "read")

    # The store's calendar day, not the server's UTC one.
    today = local_today(store.timezone)
    modules = enabled_module_flags(db, store)
    my_day, numbers = _can("dashboard"), _can("dashboard_overview")
    money_services = "module_money_services" in modules
    register = "module_day_close" in modules and _can("day_close")
    transfers = money_services and _can("transfers")
    batches = money_services and _can("batches")

    sales = _sales_block(db, store_id, today) if register and numbers else None
    todays, totals = (
        _todays_transfers(db, store_id, today)
        if transfers and my_day else (None, None)
    )
    days = transfer_days(db, store_id, today) if transfers and numbers else None
    waiting = _to_reconcile(db, store, claims)
    return {
        "view": "overview" if numbers else "day",
        "today": today.isoformat(),
        "modules": modules,
        **_pl_cards(
            db, store, today, to_reconcile=waiting,
            monthly=money_services and _can("monthly"),
            retail="module_day_close" in modules and _can("retail_pl"),
        ),
        "sales": sales,
        # The same money as ``sales``, so never beside it.
        "store_sales": (
            _latest_day_sales(db, store_id, today)
            if register and sales is None else None
        ),
        "top_departments": (
            _top_departments(db, store_id, today)
            if register and numbers else None
        ),
        # A cashier gets the register's numbers too: the void count on
        # their own shift is what they should see without a manager.
        "register": _register_activity(db, store_id, today) if register else None,
        "recent_receipts": (
            _recent_receipts(db, store_id) if register and numbers else None
        ),
        "purchases": (
            _purchases_block(db, store_id, today)
            if "module_price_book" in modules and _can("purchases") else None
        ),
        # The time clock's box is every employee's, to punch with: who
        # else is in is the store's numbers.
        "clocked_in": (
            _clocked_in_block(db, store_id)
            if numbers and _can("time_clock") else None
        ),
        "stripe_accounts": (
            _bank_accounts(db, store_id)
            if _can("bank_sync")
            and store_feature_enabled(db, store, "bank_sync") else None
        ),
        "transfers_rollup": None if days is None else rollup(days, today),
        "transfer_days": days,
        "to_reconcile": waiting,
        "kpis": {
            "total_transfers": (
                db.query(Transfer).filter_by(store_id=store_id).count()
                if transfers and numbers else None
            ),
            "today_transfers": (
                None if not transfers
                else totals["count"] if totals is not None
                else db.query(Transfer)
                .filter_by(store_id=store_id, send_date=today).count()
            ),
            "pending_ach": (
                db.query(ACHBatch)
                .filter_by(store_id=store_id, reconciled=False).count()
                if batches else None
            ),
            "today_report_entered": (
                db.query(DailyReport)
                .filter_by(store_id=store_id, report_date=today)
                .first() is not None
                if money_services and numbers and _can("daily_book") else None
            ),
        },
        "company_stats": (
            _month_by_company(db, store, store_id, today)
            if transfers and numbers else None
        ),
        "recent_transfers": (
            _recent_transfers(db, store_id) if transfers and numbers else None
        ),
        "recent_batches": _recent_batches(db, store_id) if batches else None,
        "today_transfers": todays,
        "totals": totals,
        "cards": read_cards(_person(db, claims).dashboard_cards),
    }


@router.get(
    "/summary", response_model=None,
    responses={200: {"model": DashboardSummaryResponse}},
)
def dashboard_summary(
    one: bool = False,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """The store's Dashboard, the one page every login opens. Either of
    its boxes opens it (``dashboard.read``, today's work, or
    ``dashboard_overview.read``, the store's numbers); each card inside
    asks its own (``_summary``), never the login's role name (owner,
    2026-12-08 and 2026-12-30). ``one`` is how today's page asks; a page
    opened before it existed does not (``_for_an_old_page``)."""
    summary = _summary(db, _dashboard_store(claims), claims)
    return summary if one else _for_an_old_page(summary)


@router.get("/profit-months", response_model=ProfitMonthsResponse)
def dashboard_profit_months(
    statement: Literal["monthly", "retail"],
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """The finished months for the bars of a profit card. Asked only by
    a page that shows the card: each month is a whole P&L. The same box
    and module as the card itself."""
    from api.Modules.Auth.Services.principal import has_permission
    from api.Modules.Billing.Services.feature_flags import enabled_module_flags
    from api.Modules.Tenancy.Models import Store

    store_id = _dashboard_store(claims)
    box, module = {
        "monthly": ("monthly", "module_money_services"),
        "retail": ("retail_pl", "module_day_close"),
    }[statement]
    if not has_permission(claims, box, "read"):
        raise HTTPException(
            status_code=403, detail=f"Missing permission: {box}.read",
        )
    store = db.get(Store, store_id)
    if store is None or module not in enabled_module_flags(db, store):
        raise HTTPException(status_code=404, detail="Not on for this store.")
    return {"months": profit_months(
        db, store_id, statement, local_today(store.timezone),
    )}


@router.put("/cards", response_model=DashboardCards)
def save_dashboard_cards(
    body: DashboardCards,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
):
    """A person's own choice of cards, on their own login only. It says
    what to draw; what may be seen stays with each card's box."""
    _dashboard_store(claims)
    return save_cards(db, _person(db, claims), body)
