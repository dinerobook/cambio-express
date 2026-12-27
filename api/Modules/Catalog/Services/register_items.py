"""What the register calls a code the price book does not have.

A store that has sold an item before it is in the price book (every
store on its first days) need not type it again: the register's newest
sale of the code says its name, its department and its price. It only
fills the boxes of a new item; a person sees them and saves. Nothing is
added by the register itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from sqlalchemy.orm import Session

from api.Modules.Catalog.Services.barcodes import (
    short_barcode_in_full, spellings,
)
from api.Modules.Catalog.Services.prices import cost_today
from api.Modules.DayClose.Models import Department

# An older sale says too little about today's price.
_DAYS = 90
# How many codes one IN (...) query carries.
_CHUNK = 500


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


def sold_as(db: Session, store_id: int, code: str) -> SoldAs | None:
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosMerchandiseMap, PosTransactionLine,
    )
    from api.Modules.PosImport.Services.naxml import LINE_STATUS_NORMAL

    since = cost_today(db, store_id) - timedelta(days=_DAYS)
    sale = (
        db.query(PosItemDaySale)
          .filter(
              PosItemDaySale.store_id == store_id,
              PosItemDaySale.business_date >= since,
              PosItemDaySale.pos_code.in_(spellings(code)),
          )
          .order_by(PosItemDaySale.business_date.desc(), PosItemDaySale.id.desc())
          .first()
    )
    if sale is None:
        return None
    department = (
        db.query(Department.id)
          .join(PosMerchandiseMap, PosMerchandiseMap.department_id == Department.id)
          .filter(
              PosMerchandiseMap.store_id == store_id,
              PosMerchandiseMap.merchandise_code == sale.merchandise_code,
              Department.is_active.is_(True),
          )
          .scalar()
    )
    # The shelf price of one, on a sale whose price nobody typed.
    price = (
        db.query(PosTransactionLine.regular_price_cents)
          .filter(
              PosTransactionLine.store_id == store_id,
              PosTransactionLine.reporting_date == sale.business_date,
              PosTransactionLine.pos_code == sale.pos_code,
              PosTransactionLine.status == LINE_STATUS_NORMAL,
              PosTransactionLine.is_fuel.is_(False),
              PosTransactionLine.quantity > 0,
              PosTransactionLine.regular_price_cents > 0,
              PosTransactionLine.price_override_cents.is_(None),
          )
          .order_by(PosTransactionLine.id.desc())
          .limit(1).scalar()
    )
    return SoldAs(
        name=str(sale.description or "").strip(),
        department_id=int(department) if department is not None else None,
        price_cents=int(price) if price is not None else None,
    )


__all__ = ["SoldAs", "sold_as", "sold_as_they_are"]
