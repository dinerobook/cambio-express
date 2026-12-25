"""PosImport — price-book warm start (P2-3).

The register journal already carries everything a starter price
book needs: every ItemLine has the scan code (UPC digits or keyed
PLU), the description, the site's merchandise code, and the shelf
price at the time of sale. This module harvests the distinct items
out of what the register sent and seeds the Catalog
module's price book from them — the "your price book built itself"
moment vs. keying hundreds of items by hand.

Rules:
* Newest sale wins — description + price come from the latest
  business date an item was seen (price changes track forward).
* Fuel lines and code-less items are skipped (fuel is not a shelf
  item; a missing POSCode can't be looked up later).
* Departments map through the operator's existing PosMerchandiseMap
  (merchandise code → Department) — unmapped codes seed with no
  department, never a guess.
* Seeding NEVER overwrites: scan codes already in the price book
  are skipped, so operator edits always survive a re-seed.

The booked days are read from their stored tickets; only the days still
waiting to be booked are read from their files.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.Catalog.Services import create_item
from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import PosMerchandiseMap, PosTransactionLine
from api.Modules.PosImport.Services.agent import (
    booked_days, journal_dates, staged_events_for_day,
)
from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL

SEED_SOURCE = "gilbarco"
UNBOOKED_DAYS = 7


@dataclass
class HarvestedItem:
    pos_code: str
    pos_code_format: str
    description: str
    merchandise_code: str
    department_id: int | None
    department_name: str
    price_cents: int
    last_seen: date
    seen_count: int
    already_in_price_book: bool


def harvest_price_book(
    db: Session, store_id: int,
) -> list[HarvestedItem]:
    """Distinct sellable items the store's register sold: the stored
    tickets of booked days and the files of the days still waiting.
    Newest sale wins, sorted by description."""
    by_code: dict[str, HarvestedItem] = {}

    def saw(
        code: str, code_format: str, description: str, merchandise: str,
        price_cents: int, day: date, times: int,
    ) -> None:
        seen = by_code.get(code)
        if seen is None:
            by_code[code] = HarvestedItem(
                pos_code=code,
                pos_code_format=(
                    code_format if code_format in ("upc", "plu") else "upc"
                ),
                description=description,
                merchandise_code=merchandise,
                department_id=None,
                department_name="",
                price_cents=price_cents,
                last_seen=day,
                seen_count=times,
                already_in_price_book=False,
            )
            return
        seen.seen_count += times
        if day >= seen.last_seen:
            seen.last_seen = day
            seen.description = description or seen.description
            seen.price_cents = price_cents or seen.price_cents
            seen.merchandise_code = merchandise or seen.merchandise_code

    # Cancelled lines are stored too (the viewer shows voided items),
    # but they never seed the price book: the sale didn't happen, so
    # its price is the least trustworthy reading we have.
    line = PosTransactionLine
    what = (
        line.pos_code, line.pos_code_format, line.description,
        line.merchandise_code, line.regular_price_cents,
    )
    for code, code_format, description, merchandise, price, day, times in (
        db.query(*what, func.max(line.business_date), func.count(line.id))
        .filter(
            line.store_id == store_id,
            line.status == LINE_STATUS_NORMAL,
            line.is_fuel.is_(False),
            line.pos_code != "",
        )
        .group_by(*what)
        .order_by(func.max(line.business_date), func.max(line.id))
    ):
        saw(
            str(code).strip(), str(code_format), str(description),
            str(merchandise), int(price or 0), day, int(times),
        )
    # The days not booked yet, from their files: today's, and the
    # newest of a backlog (reading every file ever sent took minutes).
    dates = journal_dates(store_id)
    staged = [d for (d,) in db.query(dates.c.business_date).distinct()]
    waiting = sorted(set(staged) - booked_days(db, store_id, staged))
    for day in waiting[-UNBOOKED_DAYS:]:
        for event in staged_events_for_day(db, store_id, day):
            for item in event.items:
                code = item.pos_code.strip()
                if item.status == LINE_STATUS_NORMAL and code \
                        and not item.is_fuel:
                    saw(
                        code, item.pos_code_format, item.description,
                        item.merchandise_code, item.regular_price_cents,
                        day, 1,
                    )

    if not by_code:
        return []

    # Merchandise code → operator department (only mapped codes).
    dept_by_code: dict[str, tuple[int, str]] = {
        m.merchandise_code: (int(m.department_id), m.department.name or "")
        for m in (
            db.query(PosMerchandiseMap)
            .join(Department, Department.id == PosMerchandiseMap.department_id)
            .filter(PosMerchandiseMap.store_id == store_id)
            .all()
        )
    }
    # code -> still on the price book. One the store deleted is not
    # offered again: a person adds it by hand to bring it back.
    known = {
        str(code): bool(active) for code, active in
        db.query(PriceBookItem.pos_code, PriceBookItem.is_active)
          .filter_by(store_id=store_id)
          .all()
    }
    by_code = {
        code: h for code, h in by_code.items() if known.get(h.pos_code, True)
    }
    for h in by_code.values():
        mapped = dept_by_code.get(h.merchandise_code)
        if mapped is not None:
            h.department_id, h.department_name = mapped
        h.already_in_price_book = h.pos_code in known

    return sorted(
        by_code.values(),
        key=lambda h: (h.description.lower(), h.pos_code),
    )


@dataclass
class SeedResult:
    created: int
    skipped_existing: int


def seed_price_book(
    db: Session, store_id: int,
) -> SeedResult:
    """Create price-book items for every harvested item whose scan
    code isn't already in the catalog. Idempotent — a second run
    creates nothing new. Items land with source="gilbarco" and stay
    fully editable like any manual entry."""
    created = 0
    skipped = 0
    for h in harvest_price_book(db, store_id):
        if h.already_in_price_book:
            skipped += 1
            continue
        create_item(
            db, store_id,
            {
                "pos_code": h.pos_code,
                "pos_code_format": h.pos_code_format,
                "name": h.description or f"Item {h.pos_code}",
                "department_id": h.department_id,
                "price": h.price_cents / 100.0,
            },
            source=SEED_SOURCE,
            share_name=bool(h.description),
        )
        created += 1
    return SeedResult(created=created, skipped_existing=skipped)


__all__ = [
    "HarvestedItem", "SEED_SOURCE", "SeedResult",
    "harvest_price_book", "seed_price_book",
]
