"""StoreBook — what the day's transactions say beside the day close.

The Daily book's register figures come from the day close (MSM / TLM /
MCM). The register's journal (each transaction, PosImport) tells three
more things the day close cannot, all read here and never written onto
the sheet (owner, 2026-12-16):

* **S4 — does the day add up?** The pre-tax sales of the day's
  transactions that count toward sales (``counts_toward_sales``) on
  their REPORTING date, beside the day close's own sales figure for the
  same date (MSM ``totalizer / sales / sales``: every sale the register
  rang, pre-tax). The month calendar marks each day ✓ or ✗; shown only
  when both sides exist.
* **P5 — cards by brand.** A card tender's brand is only in the journal
  (``Authorization/ProviderID``, stored as ``card_brand``): the day
  close gives payment types as numbers. Inside card tenders are listed
  under Cards, pay-at-the-pump ones (``outside*``) under Gas POS Cards,
  so each list is compared with the line its money is on. The register
  names a brand its own way ("MASTERCARD", "WEX FLEET"):
  ``brand_of`` makes one name of each; an unknown one is shown as sent.
* **P8 — Chevron Rewards owed back.** Chevron pays the store back the
  Chevron Rewards fuel discount ("haan wapis deta hai"): the line
  promotions with reason ``loyaltyDiscount`` on the day's counted
  transactions, shown as a plus figure in no total. How it settles
  (jobber statement or bank) is still the owner's to say, so it is
  connected to nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from api.Modules.PosImport.Models import (
    PosMiscSummaryMovement, PosTransaction, PosTransactionLine,
    PosTransactionTender,
)
from api.Modules.PosImport.Services.movement_ingest import is_day_report
from api.Modules.PosImport.Services.naxml import (
    CARD_TENDER_CODES, LINE_STATUS_NORMAL,
)
from api.Modules.PosImport.Services.transactions import counts_toward_sales
from api.Modules.StoreBook.Services.accounts import totalizer_sales_cents

# The line promotion Chevron pays back (PromotionReason).
LOYALTY_DISCOUNT = "loyaltyDiscount"

# The Daily book line a card tender's money is on: pay at the pump
# (``outsideCredit``, ``outsideDebit``, ``outsideMobile*``) in Gas POS
# Cards, every other card in Cards.
CARDS_LINE = "cards"
PUMP_CARDS_LINE = "gas_pos_cards"
DEBIT_TENDERS = frozenset({"debitCards", "outsideDebit", "outsideMobileDebit"})

# Brand groups, in the order the list shows them.
GROUPS: tuple[str, ...] = (
    "visa", "mastercard", "discover", "amex", "debit", "fleet", "ebt",
    "gift", "other", "unknown",
)

# The register's name for a brand (upper case, single spaces) → (group,
# the name shown). Seen in two real stores' journals: VISA, MASTERCARD,
# AMEX, DISCOVER, Debit, WEX FLEET, VOYAGER, FUELMAN, MCFLEET, VISAEFLT,
# VISAEFLT2, FLEETWIDE, GIFT CARD; the rest are the common spellings.
# A name not here (CHEVRON/GE, P97, CT ACCESS…) is shown as sent.
_BRANDS: dict[str, tuple[str, str]] = {
    "VISA": ("visa", "Visa"),
    "MASTERCARD": ("mastercard", "Mastercard"),
    "MASTER CARD": ("mastercard", "Mastercard"),
    "MC": ("mastercard", "Mastercard"),
    "DISCOVER": ("discover", "Discover"),
    "DISC": ("discover", "Discover"),
    "AMEX": ("amex", "AMEX"),
    "AMERICAN EXPRESS": ("amex", "AMEX"),
    "DEBIT": ("debit", "Debit"),
    "EBT": ("ebt", "EBT"),
    "EBT FOOD": ("ebt", "EBT"),
    "EBT CASH": ("ebt", "EBT"),
    "FOOD STAMPS": ("ebt", "EBT"),
    "SNAP": ("ebt", "EBT"),
    "GIFT CARD": ("gift", "Gift card"),
    "GIFTCARD": ("gift", "Gift card"),
    "WEX": ("fleet", "WEX"),
    "WEX FLEET": ("fleet", "WEX"),
    "VOYAGER": ("fleet", "Voyager"),
    "FUELMAN": ("fleet", "Fuelman"),
    "COMDATA": ("fleet", "Comdata"),
    "FLEETWIDE": ("fleet", "FleetWide"),
    "FLEET ONE": ("fleet", "Fleet One"),
    "FLEETONE": ("fleet", "Fleet One"),
    "MCFLEET": ("fleet", "Mastercard Fleet"),
    "MC FLEET": ("fleet", "Mastercard Fleet"),
    "MASTERCARD FLEET": ("fleet", "Mastercard Fleet"),
    "VISAEFLT": ("fleet", "Visa Fleet"),
    "VISAEFLT2": ("fleet", "Visa Fleet"),
    "VISA FLEET": ("fleet", "Visa Fleet"),
}


def brand_of(provider: str | None, tender_code: str) -> tuple[str, str]:
    """(group, name) for a card tender: one name per brand, whatever
    the register's spelling. A debit tender with no brand is Debit; any
    other card with none is ``unknown`` ("No brand sent"); a brand the
    table does not know is ``other``, shown as the register sent it."""
    raw = " ".join(str(provider or "").split())
    if not raw:
        if tender_code in DEBIT_TENDERS:
            return _BRANDS["DEBIT"]
        return ("unknown", "")
    return _BRANDS.get(raw.upper(), ("other", raw))


@dataclass
class BrandRow:
    group: str
    name: str
    amount_cents: int = 0
    count: int = 0


@dataclass
class BrandList:
    """One Daily book line's cards, by brand."""
    line: str
    rows: list[BrandRow] = field(default_factory=list)

    @property
    def total_cents(self) -> int:
        return sum(r.amount_cents for r in self.rows)


def _shown_date() -> Any:
    """The date the books show a transaction on (its reporting date,
    else Passport's BusinessDate for a row booked before it existed)."""
    return func.coalesce(PosTransaction.reporting_date, PosTransaction.business_date)


def _booked_between(start: date, end: date) -> Any:
    """``_shown_date()`` within [start, end], written so each half can
    use its index (store + reporting date, business date). Booked
    transactions only: one that just came in is listed at once, and is
    no figure of the books before its day is booked (PosImport
    ``arrivals.py``)."""
    return and_(PosTransaction.unbooked.is_(False), or_(
        and_(
            PosTransaction.reporting_date >= start,
            PosTransaction.reporting_date <= end,
        ),
        and_(
            PosTransaction.reporting_date.is_(None),
            PosTransaction.business_date >= start,
            PosTransaction.business_date <= end,
        ),
    ))


def transaction_sales_by_day(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """{reporting date: pre-tax sales of its counted transactions}
    (``net − tax``, what a transaction sold before tax), for the days
    that have any."""
    shown = _shown_date()
    rows = (
        db.query(
            shown,
            func.sum(PosTransaction.net_cents - PosTransaction.tax_cents),
        )
        .filter(
            PosTransaction.store_id == store_id,
            _booked_between(start, end),
            counts_toward_sales(),
        )
        .group_by(shown)
        .all()
    )
    return {_as_date(day): int(cents or 0) for day, cents in rows}


def register_sales_by_day(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, int]:
    """{book date: the day close's sales figure} (MSM ``totalizer /
    sales / sales``, each report's first, added over the day's reports),
    for the days whose day close has it."""
    rows = (
        db.query(PosMiscSummaryMovement)
        .filter(
            PosMiscSummaryMovement.store_id == store_id,
            is_day_report(PosMiscSummaryMovement),
            PosMiscSummaryMovement.book_date >= start,
            PosMiscSummaryMovement.book_date <= end,
            PosMiscSummaryMovement.summary_code == "totalizer",
            PosMiscSummaryMovement.summary_sub_code == "sales",
            PosMiscSummaryMovement.summary_sub_code_modifier == "sales",
        )
        .order_by(
            PosMiscSummaryMovement.book_date,
            PosMiscSummaryMovement.begin_date,
            PosMiscSummaryMovement.begin_time,
            PosMiscSummaryMovement.detail_seq,
        )
        .all()
    )
    by_day: dict[date, list[Any]] = {}
    for r in rows:
        by_day.setdefault(_as_date(r.book_date), []).append(r)
    out: dict[date, int] = {}
    for day, day_rows in by_day.items():
        total = totalizer_sales_cents(day_rows)
        if total is not None:
            out[day] = total
    return out


def sales_checks(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, tuple[int, int]]:
    """{day: (transactions, day close)} for every day in the range that
    has both: the month calendar's ✓ / ✗."""
    mine = transaction_sales_by_day(db, store_id, start, end)
    theirs = register_sales_by_day(db, store_id, start, end)
    return {day: (mine[day], theirs[day]) for day in mine if day in theirs}


def card_brands(db: Session, store_id: int, day: date) -> list[BrandList]:
    """The day's card tenders by brand, one list per Daily book line
    (Cards, Gas POS Cards), each in ``GROUPS`` order then by name.
    Lines with no card tender are left out."""
    rows = (
        db.query(
            PosTransactionTender.code,
            PosTransactionTender.card_brand,
            func.sum(PosTransactionTender.amount_cents),
            func.count(PosTransactionTender.id),
        )
        .join(
            PosTransaction,
            PosTransaction.id == PosTransactionTender.transaction_id,
        )
        .filter(
            PosTransaction.store_id == store_id,
            _booked_between(day, day),
            counts_toward_sales(),
            PosTransactionTender.status == LINE_STATUS_NORMAL,
            PosTransactionTender.code.in_(CARD_TENDER_CODES),
        )
        .group_by(PosTransactionTender.code, PosTransactionTender.card_brand)
        .all()
    )
    lists: dict[str, dict[tuple[str, str], BrandRow]] = {}
    for code, provider, cents, count in rows:
        line = PUMP_CARDS_LINE if str(code).startswith("outside") else CARDS_LINE
        group, name = brand_of(provider, str(code))
        row = lists.setdefault(line, {}).setdefault(
            (group, name), BrandRow(group=group, name=name),
        )
        row.amount_cents += int(cents or 0)
        row.count += int(count or 0)
    out: list[BrandList] = []
    for line in (CARDS_LINE, PUMP_CARDS_LINE):
        if line not in lists:
            continue
        out.append(BrandList(line=line, rows=sorted(
            lists[line].values(),
            key=lambda r: (GROUPS.index(r.group), r.name.lower()),
        )))
    return out


def chevron_rewards_cents(db: Session, store_id: int, day: date) -> int:
    """The Chevron Rewards discount on the day's counted transactions,
    as a plus figure (what Chevron owes back): the line promotions with
    reason ``loyaltyDiscount``, which the register writes as minus
    amounts."""
    cents = (
        db.query(func.sum(PosTransactionLine.promotion_cents))
        .join(
            PosTransaction,
            PosTransaction.id == PosTransactionLine.transaction_id,
        )
        .filter(
            PosTransaction.store_id == store_id,
            _booked_between(day, day),
            counts_toward_sales(),
            PosTransactionLine.status == LINE_STATUS_NORMAL,
            PosTransactionLine.promotion_reason == LOYALTY_DISCOUNT,
        )
        .scalar()
    )
    return -int(cents or 0)


def _as_date(value: Any) -> date:
    """SQLite hands a ``coalesce`` of dates back as text."""
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


__all__ = [
    "BrandList", "BrandRow", "CARDS_LINE", "GROUPS", "LOYALTY_DISCOUNT",
    "PUMP_CARDS_LINE", "brand_of", "card_brands", "chevron_rewards_cents",
    "register_sales_by_day", "sales_checks", "transaction_sales_by_day",
]
