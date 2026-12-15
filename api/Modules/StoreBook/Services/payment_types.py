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
* ``none``: the store has seen it and leaves it off the sheet.

A number the store never set keeps the starting guess, so nothing
changes for a store until it chooses (``default_place``): 1 is cash
(the safe loan row proves it), 3 and 4 inside cards, 200 and up pay at
the pump — read off one store's three days (5-7 Dec 2025). Any other
number with no choice is reported as not placed, as before.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.PosImport.Services.movement_ingest import DAY_REPORT_PERIOD
from api.Modules.StoreBook.Models import PAYMENT_PLACES, StorePaymentType
from api.Modules.StoreBook.Services import StoreBookError

CASH, CARD, PUMP, NONE = PAYMENT_PLACES
OUTSIDE_PAYMENT_FLOOR = 200
NAME_MAX = 40


def default_place(code: str) -> str | None:
    """The starting guess for a number the store never set."""
    if code == "1":
        return CASH
    if code in ("3", "4"):
        return CARD
    if code.isdigit() and int(code) >= OUTSIDE_PAYMENT_FLOOR:
        return PUMP
    return None


def saved_places(db: Session, store_id: int) -> dict[str, StorePaymentType]:
    return {
        str(r.code): r
        for r in db.query(StorePaymentType).filter_by(store_id=store_id)
    }


def place_of(code: str, saved: dict[str, StorePaymentType]) -> str | None:
    """Where a number goes: the store's choice, else the guess."""
    row = saved.get(code)
    return str(row.place) if row is not None else default_place(code)


def _sort_key(code: str) -> tuple[int, int, str]:
    return (0, int(code), code) if code.isdigit() else (1, 0, code)


def _seen(db: Session, store_id: int) -> dict[str, tuple[date, int]]:
    """{number: (latest business day it was on, its amount that day)}
    from the register's business-day reports."""
    q = (
        db.query(
            PosMiscSummaryMovement.summary_sub_code_modifier,
            PosMiscSummaryMovement.business_date,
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
            PosMiscSummaryMovement.business_date,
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
            "default_place": default_place(code),
            "is_set": row is not None,
            "last_date": last[0].isoformat() if last else None,
            "last_amount_cents": last[1] if last else None,
        })
    return rows


def card_numbers(db: Session, store_id: int) -> list[str]:
    """The numbers that go on the Cards line (the page's read-only
    list): every reported or set number placed as a card, plus the
    guessed card numbers the store has not moved."""
    saved = saved_places(db, store_id)
    codes = set(saved) | set(_seen(db, store_id)) | {"3", "4"}
    return sorted(
        (c for c in codes if place_of(c, saved) == CARD), key=_sort_key,
    )


def save_payment_types(
    db: Session, store_id: int, items: list[dict[str, Any]], *,
    user_id: int | None,
) -> list[str]:
    """Apply the page's choices: ``{code, place, name}`` each. A choice
    equal to the guess with no name is stored as no row, so the number
    keeps following the guess. Returns one short line per number that
    changed, for the audit log; raises ``StoreBookError`` on a bad
    item (the caller rolls back)."""
    saved = saved_places(db, store_id)
    seen: set[str] = set()
    changed: list[str] = []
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
        if place == default_place(code) and not name:
            if row is not None:
                db.delete(row)
        elif row is None:
            db.add(StorePaymentType(
                store_id=store_id, code=code, place=place, name=name,
                updated_by=user_id,
            ))
        else:
            row.place, row.name, row.updated_by = place, name, user_id
        if before != (place, name):
            label = f"{code} ({name})" if name else code
            changed.append(f"payment type {label}: {before[0] or 'not placed'} -> {place}")
    db.flush()
    return changed


__all__ = [
    "CARD", "CASH", "NONE", "OUTSIDE_PAYMENT_FLOOR", "PUMP",
    "card_numbers", "default_place", "payment_type_rows", "place_of",
    "save_payment_types", "saved_places",
]
