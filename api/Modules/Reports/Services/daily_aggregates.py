"""Daily aggregate report services.

Drops and check deposits aggregate identically — group by
`report_date`, sum amount + count, sort newest-first, plus an
average-per-day total; each day carries its own entries so the
report can open a day line by line. Sharing a helper keeps the two services
behaviourally locked.

Both read `DailyLineItem` by kind — the ONLY write path since the
legacy `DailyDrop` / `CheckDeposit` tables were retired (DailyBook
INVARIANTS "Data model"). History is covered too:
`Bootstrap.migrate_legacy_line_item_tables()` copied every legacy
row into `daily_line_item` at boot, so querying the line items
alone is complete — and UNIONing the legacy tables back in would
double-count all pre-conversion rows.

Pure DB read — no commits, no side-effects.
"""
from datetime import date

from sqlalchemy.orm import Session
from typing import Any


def _line_items_by_report_date(
    db: Session,
    kinds: tuple[str, ...],
    store_ids: list[int],
    d_from: date,
    d_to: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Group `DailyLineItem` rows of the given `kinds` by `report_date`: per
    day the count, the amount and the day's own entries (time, store,
    note, amount), so a day can be opened and read line by line
    against the bank statement (owner, 2026-12-12)."""
    from api.Modules.DailyBook.Models import DailyLineItem
    from api.Modules.Tenancy.Models import Store

    items = (
        db.query(
            DailyLineItem.id,
            DailyLineItem.kind,
            DailyLineItem.report_date,
            DailyLineItem.at_time,
            DailyLineItem.amount_cents,
            DailyLineItem.note,
            DailyLineItem.store_id,
            Store.name,
        )
        .join(Store, Store.id == DailyLineItem.store_id)
        .filter(
            DailyLineItem.store_id.in_(store_ids),
            DailyLineItem.kind.in_(kinds),
            DailyLineItem.report_date >= d_from,
            DailyLineItem.report_date <= d_to,
        )
        .all()
    )
    days: dict[date, dict[str, Any]] = {}
    cents: dict[date, int] = {}
    for item_id, kind, d, at, amount_cents, note, store_id, store_name in items:
        day = days.setdefault(d, {"date": d, "count": 0, "amount": 0.0,
                                  "entries": []})
        day["count"] += 1
        cents[d] = cents.get(d, 0) + int(amount_cents or 0)
        day["entries"].append({
            "id":         item_id,
            "time":       at.strftime("%H:%M") if at else None,
            "store_id":   store_id,
            "store_name": store_name or "",
            "note":       note or "",
            # Checks cashed on an earlier day and held, deposited
            # this day (`held_check_deposit`): the bank sees them as
            # a deposit like any other (owner, 2026-12-12).
            "from_hold":  kind == "held_check_deposit",
            "amount":     int(amount_cents or 0) / 100.0,
        })
    rows = list(days.values())
    for r in rows:
        r["amount"] = cents[r["date"]] / 100.0
        # The day's entries in the order they happened: timed ones by
        # time, untimed ones after them, then as they were typed.
        r["entries"].sort(key=lambda e: (e["time"] is None,
                                         e["time"] or "", e["id"]))
    rows.sort(key=lambda r: r["date"], reverse=True)
    totals = {
        "count":  sum(r["count"]  for r in rows),
        "amount": sum(r["amount"] for r in rows),
    }
    totals["avg_per_day"] = (
        totals["amount"] / len(rows) if rows else 0.0
    )
    return rows, totals


def daily_drops(
    db: Session,
    store_ids: list[int],
    d_from: date,
    d_to: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Aggregate drop line items (`kind='drop'`) in the period,
    grouped by date."""
    return _line_items_by_report_date(db, ("drop",), store_ids, d_from, d_to)


def check_deposits(
    db: Session,
    store_ids: list[int],
    d_from: date,
    d_to: date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every check that went to the bank in the period, grouped by
    date: same-day check deposits (`check_deposit`) and deposits of
    checks held from an earlier day (`held_check_deposit`, owner
    2026-12-12, so a day matches the bank statement). A held check
    counts here on the day it is deposited, never on the day of the
    hold (`check_hold` is not a deposit)."""
    return _line_items_by_report_date(
        db, ("check_deposit", "held_check_deposit"),
        store_ids, d_from, d_to,
    )
