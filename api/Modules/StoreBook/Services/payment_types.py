"""StoreBook — the register's payment type numbers (owner, 2026-12-14).

Passport's day close (MSM) gives each way of paying as a NUMBER only:
``sales / MOP / <n>``. The number is the store's own Method-of-Payment
setup in Passport (NAXML: "the Method-of-Payment (MOP) Table"; Petrosoft:
"MOP name as configured in the system"), so 3 can be a card in one store
and a check in the next. Only the tender NAMES in the journal (cash,
creditCards, debitCards …) are fixed by the standard.

A store says what each number is, on the Chart of accounts page:

* ``cash``: the drawer; on no line (Closing cash is what a person
  counted);
* ``card``: inside cards, added to the Cards line;
* ``pump``: pay at the pump, already inside the register's pay-at-pump
  total (``outsideFuelSales``), so on no line of its own;
* ``none``: the store has seen it and leaves it off the sheet;
* ``ebt``: EBT / food stamps, its own line in Out (owner, 2026-12-16,
  P9: "haan EBT ki alag line hogi");
* ``loyalty``: the store's own loyalty reward paid as a tender
  (Cartzie's ``loyaltyOffer``, P7): the store funds it, so it goes on
  its own Out line, Loyalty rewards, or the day looks short by it.

EBT and Loyalty rewards are built-in lines that start off; the first
number a store places on one switches it on (``save_payment_types``),
so a store that never has EBT never sees the line.

There is no starting guess (owner, 2026-12-15: "har store ka MOP alag
hota, map karna parega; jo missing hoga woh apne ko bata de k bhai yeh
set karo"): a number the store never set is not placed, goes on no
line, and the bell says so (``payment_types.unplaced``) once the
register has used it in the last ``LOOK_BACK_DAYS`` store days.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Query, Session

from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.PosImport.Services.movement_ingest import DAY_REPORT_PERIOD
from api.Modules.StoreBook.Models import PAYMENT_PLACES, StorePaymentType
from api.Modules.StoreBook.Services import StoreBookError

CASH, CARD, PUMP, NONE, EBT, LOYALTY = PAYMENT_PLACES
# The Daily book line each line-bound place adds its numbers to.
PLACE_LINES: dict[str, str] = {
    CARD: "cards", EBT: "ebt", LOYALTY: "loyalty_rewards",
}
NAME_MAX = 40
# How far back a number the register used still counts for the bell
# (the same window as an unset department number).
LOOK_BACK_DAYS = 30


def saved_places(db: Session, store_id: int) -> dict[str, StorePaymentType]:
    return {
        str(r.code): r
        for r in db.query(StorePaymentType).filter_by(store_id=store_id)
    }


def place_of(code: str, saved: dict[str, StorePaymentType]) -> str | None:
    """Where a number goes: the store's choice; None = not placed."""
    row = saved.get(code)
    return str(row.place) if row is not None else None


def _sort_key(code: str) -> tuple[int, int, str]:
    return (0, int(code), code) if code.isdigit() else (1, 0, code)


def _mop_rows(db: Session, store_id: int) -> "Query[PosMiscSummaryMovement]":
    """The register's business-day payment rows (``sales / MOP / n``)."""
    return db.query(PosMiscSummaryMovement).filter(
        PosMiscSummaryMovement.store_id == store_id,
        PosMiscSummaryMovement.primary_report_period == DAY_REPORT_PERIOD,
        PosMiscSummaryMovement.summary_code == "sales",
        PosMiscSummaryMovement.summary_sub_code == "MOP",
    )


def _seen(db: Session, store_id: int) -> dict[str, tuple[date, int]]:
    """{number: (latest business day it was on, its amount that day)}
    from the register's business-day reports."""
    q = (
        db.query(
            PosMiscSummaryMovement.summary_sub_code_modifier,
            PosMiscSummaryMovement.book_date,
            func.sum(PosMiscSummaryMovement.summary_amount_cents),
        )
        .filter(
            PosMiscSummaryMovement.store_id == store_id,
            PosMiscSummaryMovement.primary_report_period == DAY_REPORT_PERIOD,
            PosMiscSummaryMovement.summary_code == "sales",
            PosMiscSummaryMovement.summary_sub_code == "MOP",
        )
        .group_by(
            PosMiscSummaryMovement.summary_sub_code_modifier,
            PosMiscSummaryMovement.book_date,
        )
    )
    out: dict[str, tuple[date, int]] = {}
    for code, day, cents in q:
        key = str(code or "").strip()
        if not key:
            continue
        if key not in out or day > out[key][0]:
            out[key] = (day, int(cents or 0))
    return out


def payment_type_rows(db: Session, store_id: int) -> list[dict[str, Any]]:
    """Every number the register has reported or the store has set,
    in number order, with where it goes and what it took last."""
    saved = saved_places(db, store_id)
    seen = _seen(db, store_id)
    rows: list[dict[str, Any]] = []
    for code in sorted(set(saved) | set(seen), key=_sort_key):
        row = saved.get(code)
        last = seen.get(code)
        rows.append({
            "code": code,
            "name": str(row.name or "") if row is not None else "",
            "place": place_of(code, saved),
            "last_date": last[0].isoformat() if last else None,
            "last_amount_cents": last[1] if last else None,
        })
    return rows


def card_numbers(
    db: Session, store_id: int, place: str = CARD,
) -> list[str]:
    """The numbers that go on a place's line (the page's read-only
    list): every number the store placed there (Cards by default)."""
    saved = saved_places(db, store_id)
    return sorted(
        (c for c in saved if place_of(c, saved) == place), key=_sort_key,
    )


def placed_lines(saved: dict[str, StorePaymentType]) -> set[str]:
    """The lines at least one number is placed on (``PLACE_LINES``);
    Cards is always one, a register line for every store."""
    lines = {PLACE_LINES[CARD]}
    for code in saved:
        place = place_of(code, saved)
        if place in PLACE_LINES:
            lines.add(PLACE_LINES[place])
    return lines


def unplaced_summary(
    db: Session, store_id: int, today: date,
) -> tuple[int, date | None]:
    """(how many numbers, the oldest day one was used) — the bell's
    item: numbers the register used (a non-zero amount) in the last
    ``LOOK_BACK_DAYS`` store days that the store has not placed."""
    saved = set(saved_places(db, store_id))
    first: dict[str, date] = {}
    q = _mop_rows(db, store_id).filter(
        PosMiscSummaryMovement.book_date >= today - timedelta(days=LOOK_BACK_DAYS),
        PosMiscSummaryMovement.summary_amount_cents != 0,
    ).with_entities(
        PosMiscSummaryMovement.summary_sub_code_modifier,
        func.min(PosMiscSummaryMovement.book_date),
    ).group_by(PosMiscSummaryMovement.summary_sub_code_modifier)
    for code, day in q:
        key = str(code or "").strip()
        if key and key not in saved:
            first[key] = day
    if not first:
        return 0, None
    return len(first), min(first.values())


def save_payment_types(
    db: Session, store_id: int, items: list[dict[str, Any]], *,
    user_id: int | None,
) -> list[str]:
    """Apply the page's choices: ``{code, place, name}`` each. Returns one short line per number that
    changed, for the audit log; raises ``StoreBookError`` on a bad
    item (the caller rolls back)."""
    saved = saved_places(db, store_id)
    seen: set[str] = set()
    changed: list[str] = []
    switched_on: set[str] = set()
    for item in items:
        code = str(item.get("code") or "").strip()
        if not code:
            raise StoreBookError("A payment type needs its number.")
        if code in seen:
            raise StoreBookError(f"Payment type {code} is in the list twice.")
        seen.add(code)
        place = str(item.get("place") or "")
        if place not in PAYMENT_PLACES:
            raise StoreBookError(f"Unknown place {place!r} for payment type {code}.")
        name = str(item.get("name") or "").strip()[:NAME_MAX]
        row = saved.get(code)
        before = (place_of(code, saved), str(row.name or "") if row else "")
        if row is None:
            db.add(StorePaymentType(
                store_id=store_id, code=code, place=place, name=name,
                updated_by=user_id,
            ))
        else:
            row.place, row.name, row.updated_by = place, name, user_id
        if before != (place, name):
            label = f"{code} ({name})" if name else code
            changed.append(f"payment type {label}: {before[0] or 'not placed'} -> {place}")
        if place in (EBT, LOYALTY) and before[0] != place:
            switched_on.add(PLACE_LINES[place])
    db.flush()
    # A line that starts off (EBT, Loyalty rewards) is switched on by
    # the first number put on it: the register never fills a line that
    # is off, so its money would otherwise go on no line.
    if switched_on:
        # Imported here: ``lines`` reads the Services package too.
        from api.Modules.StoreBook.Services.lines import off_lines, update_line
        off = off_lines(db, store_id)
        for line in sorted(switched_on & off):
            update_line(db, store_id, line, hidden=False, user_id=user_id)
            changed.append(f"daily book line {line}: on")
    return changed


__all__ = [
    "CARD", "CASH", "EBT", "LOOK_BACK_DAYS", "LOYALTY", "NONE",
    "PLACE_LINES", "PUMP",
    "card_numbers", "payment_type_rows", "place_of", "placed_lines",
    "save_payment_types", "saved_places", "unplaced_summary",
]
