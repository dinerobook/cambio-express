"""What the register calls a code the price book does not have.

A store that has sold an item before it is in the price book (every
store on its first days) need not type it again: the register's newest
sale of the code says its name, its department and its price. It only
fills the boxes of a new item; a person sees them and saves. Nothing is
added by the register itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import PriceBookItem
from api.Modules.Catalog.Services.barcodes import (
    short_barcode_in_full, spellings, whose_sales,
)
from api.Modules.Catalog.Services.prices import cost_today
from api.Modules.DayClose.Models import Department

# An older sale says too little about today's price.
_DAYS = 90
# How many codes one IN (...) query carries, and from how many on the
# whole price book is read once instead.
_CHUNK = 500
_MANY = 5000


@dataclass(frozen=True)
class SoldAs:
    name: str
    department_id: int | None
    price_cents: int | None


def sold_as_they_are(db: Session, store_id: int, codes: Iterable[str]) -> set[str]:
    """Those of these codes that read like a short barcode, but that the
    register sold something under lately: codes the store made. (It
    sends a real one's 12 digits.)"""
    from api.Modules.PosImport.Models import PosItemDaySale

    short = sorted({code for code in codes if short_barcode_in_full(code)})
    if not short:
        return set()
    since = cost_today(db, store_id) - timedelta(days=_DAYS)
    return {
        str(code)
        for i in range(0, len(short), _CHUNK)
        for (code,) in db.query(PosItemDaySale.pos_code).filter(
            PosItemDaySale.store_id == store_id,
            PosItemDaySale.business_date >= since,
            PosItemDaySale.pos_code.in_(short[i:i + _CHUNK]),
        ).distinct()
    }


def items_sold(
    db: Session, store_id: int, codes: Iterable[str], *, live: bool = True,
) -> dict[str, PriceBookItem]:
    """The store's item each of these codes of the register is a sale
    of, by the rule of its stock (``whose_sales``). ``live=False``: the
    deleted ones too."""
    codes = {code for code in codes if code}
    ways = sorted({way for code in codes for way in spellings(code)})
    items = db.query(PriceBookItem).filter(PriceBookItem.store_id == store_id)
    there: dict[str, PriceBookItem] = {}
    for part in (
        [items] if len(ways) > _MANY else [
            items.filter(PriceBookItem.pos_code.in_(ways[i:i + _CHUNK]))
            for i in range(0, len(ways), _CHUNK)
        ]
    ):
        there.update((str(item.pos_code), item) for item in part)
    oldest = sorted(there, key=lambda code: int(there[code].id))
    whose = whose_sales(
        [code for code in oldest if there[code].is_active],
        [code for code in oldest if not there[code].is_active],
    )
    return {
        code: there[whose[code]] for code in codes
        if code in whose and (there[whose[code]].is_active or not live)
    }


def sold_as(db: Session, store_id: int, codes: Iterable[str]) -> dict[str, SoldAs]:
    """What the register's newest sale says of each of these codes, by
    the code as it was given; one it did not sell is not there. A handful
    of queries, however many codes there are."""
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosMerchandiseMap, PosTransactionLine,
    )
    from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL

    ways = {code: spellings(code) for code in codes}
    every = sorted({way for both in ways.values() for way in both})
    since = cost_today(db, store_id) - timedelta(days=_DAYS)
    newest: dict[str, PosItemDaySale] = {}
    for i in range(0, len(every), _CHUNK):
        last = (
            db.query(
                PosItemDaySale.pos_code,
                func.max(PosItemDaySale.business_date).label("day"),
            )
              .filter(
                  PosItemDaySale.store_id == store_id,
                  PosItemDaySale.business_date >= since,
                  PosItemDaySale.pos_code.in_(every[i:i + _CHUNK]),
              )
              .group_by(PosItemDaySale.pos_code)
              .subquery()
        )
        for sale in db.query(PosItemDaySale).join(last, and_(
            PosItemDaySale.pos_code == last.c.pos_code,
            PosItemDaySale.business_date == last.c.day,
        )).filter(PosItemDaySale.store_id == store_id):
            newest[str(sale.pos_code)] = sale
    # Of a code the register wrote in two ways, the newer one.
    sales = {
        code: max(sold, key=lambda sale: (sale.business_date, sale.id))
        for code, both in ways.items()
        if (sold := [newest[way] for way in both if way in newest])
    }
    if not sales:
        return {}
    departments = {
        str(number): int(department) for number, department in
        db.query(PosMerchandiseMap.merchandise_code, Department.id)
          .join(Department, PosMerchandiseMap.department_id == Department.id)
          .filter(
              PosMerchandiseMap.store_id == store_id,
              Department.is_active.is_(True),
          )
    }
    # The shelf price of one, on the last sale of that day whose price
    # nobody typed.
    prices: dict[tuple[date, str], int] = {}
    asked = sorted({str(sale.pos_code) for sale in sales.values()})
    days = {sale.business_date for sale in sales.values()}
    for i in range(0, len(asked), _CHUNK):
        lines = (
            db.query(func.max(PosTransactionLine.id))
              .filter(
                  PosTransactionLine.store_id == store_id,
                  PosTransactionLine.reporting_date.in_(days),
                  PosTransactionLine.pos_code.in_(asked[i:i + _CHUNK]),
                  PosTransactionLine.status == LINE_STATUS_NORMAL,
                  PosTransactionLine.is_fuel.is_(False),
                  PosTransactionLine.quantity > 0,
                  PosTransactionLine.regular_price_cents > 0,
                  PosTransactionLine.price_override_cents.is_(None),
              )
              .group_by(PosTransactionLine.reporting_date, PosTransactionLine.pos_code)
        )
        for day, code, price in db.query(
            PosTransactionLine.reporting_date, PosTransactionLine.pos_code,
            PosTransactionLine.regular_price_cents,
        ).filter(PosTransactionLine.id.in_(lines.scalar_subquery())):
            prices[day, str(code)] = int(price)
    return {
        code: SoldAs(
            name=str(sale.description or "").strip(),
            department_id=departments.get(str(sale.merchandise_code)),
            price_cents=prices.get((sale.business_date, str(sale.pos_code))),
        )
        for code, sale in sales.items()
    }


__all__ = ["SoldAs", "items_sold", "sold_as", "sold_as_they_are"]
