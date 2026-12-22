"""RetailPL — money that is not on the Daily book: vendor invoices,
what a person typed on the page, and the bank.

**The bank helps, it never decides** (owner, 2026-12-22: not every
store reconciles, and typing must work beside an automatic bank):

* what a person typed always counts;
* a bank row that is the same money (same category and amount, within
  ``SAME_MONEY_DAYS``) is the one left out, each typed amount covering
  one bank row;
* fuel bills count as the cost of fuel only in a month with no fuel
  invoice, and lottery commission only in a month with none on the
  lottery's own page: by month, so the answer never depends on the
  dates asked for.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLEntry
from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

# The page's own three kinds, beside the store's P&L categories.
GOODS = "goods"
FUEL = "fuel"
LOTTERY = "lottery"
BANK_CHARGES = "bank_charges"
# A category the starting lists hold (System → Starting categories)
# that means one of them, by its name.
MEANS = {"fuel purchases": FUEL, "lottery commission": LOTTERY}

# A check clears within days; three weeks never reaches next month's
# rent, which has the same amount.
SAME_MONEY_DAYS = 20

Month = tuple[int, int]
# kind or category → day → cents
Sums = dict[str, dict[date, int]]


def month_of(day: date) -> Month:
    return day.year, day.month


def whole_months(start: date, end: date) -> tuple[date, date]:
    last = calendar.monthrange(end.year, end.month)[1]
    return start.replace(day=1), end.replace(day=last)


@dataclass
class Category:
    slug: str
    name: str
    income: bool


def categories(db: Session, store_id: int) -> dict[str, Category]:
    """Every P&L category there is, under the store's names (Setup →
    Categories), archived ones too: old money keeps its name."""
    from api.Modules.BankSync.Services.categories import BANK_PL_CATEGORIES
    from api.Modules.Monthly.Services.custom_categories import (
        option_name, store_categories,
    )
    from api.Modules.Monthly.Services.labels import (
        MONTHLY_LINE_SECTIONS, line_label, resolved_line_labels,
    )
    labels = resolved_line_labels(db, store_id)
    out = {
        slug: Category(
            slug, line_label(labels, line),
            MONTHLY_LINE_SECTIONS.get(line) == "Income",
        )
        for slug, line in BANK_PL_CATEGORIES.items()
    }
    out[BANK_CHARGES] = Category(
        BANK_CHARGES, line_label(labels, "bank_charges_total"), False,
    )
    cats = store_categories(db, store_id)
    for c in cats:
        out[str(c.slug)] = Category(
            str(c.slug), option_name(db, store_id, c, cats),
            str(c.section) == "income",
        )
    return out


def meaning(cat: Category | None, slug: str) -> str:
    """``fuel`` or ``lottery`` for a category of that name, else the
    slug itself. A sub-category reads "Fuel › Fuel purchases"."""
    if cat is None:
        return slug
    return MEANS.get(cat.name.split("›")[-1].strip().casefold(), slug)


def _bank_rows(db: Session, store_id: int) -> Any:
    """The bank rows that are P&L money, by booking day: the Monthly
    P&L's own rule (INVARIANTS "Month-end"), dismissed and void rows
    nowhere. Columns: slug, day, |cents|."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    from api.Modules.BankSync.Services.categories import BANK_PL_CATEGORIES
    from api.Modules.BankSync.Services.charges import booking_day_expr
    day = booking_day_expr()
    return db.query(
        Txn.category_slug, day, func.abs(Txn.amount_cents),
    ).filter(
        Txn.store_id == store_id, Txn.amount_cents != 0,
        Txn.dismissed_at.is_(None),
        or_(Txn.status.is_(None), Txn.status != "void"),
        or_(
            Txn.category_slug.in_(list(BANK_PL_CATEGORIES)),
            Txn.category_slug.like("plc#_%", escape="#"),
            Txn.category_slug.like("bank#_charge%", escape="#"),
        ),
    )


def _rows(query: Any) -> list[tuple[str, date, int]]:
    from api.Modules.BankSync.Services.categories import is_bank_charge_family
    return [
        (
            BANK_CHARGES if is_bank_charge_family(str(slug)) else str(slug),
            on if isinstance(on, date) else date.fromisoformat(str(on)[:10]),
            int(cents),
        )
        for slug, on, cents in query if on is not None
    ]


def same_money(
    typed: list[tuple[str, date, int]], bank: list[tuple[str, date, int]],
) -> list[tuple[str, date, int]]:
    """The bank rows a person already typed: same category, same
    amount, within ``SAME_MONEY_DAYS``. One typed amount covers one bank
    row, the nearest days first (a tie goes to the later bank day: money
    clears after it is paid), so a payroll typed every week from
    December on never takes November's bank rows."""
    waiting: dict[tuple[str, int], list[date]] = defaultdict(list)
    for slug, on, cents in sorted(bank, key=lambda r: r[1]):
        waiting[(slug, cents)].append(on)
    window = timedelta(days=SAME_MONEY_DAYS)
    said: dict[tuple[str, int], list[date]] = defaultdict(list)
    for slug, on, cents in typed:
        said[(slug, cents)].append(on)
    out: list[tuple[str, date, int]] = []
    for (slug, cents), typed_days in said.items():
        bank_days = waiting.get((slug, cents), [])
        pairs = sorted(
            (abs(b - t), b < t, t, b, ti, bi)
            for ti, t in enumerate(typed_days)
            for bi, b in enumerate(bank_days)
            if abs(b - t) <= window
        )
        used_typed: set[int] = set()
        used_bank: set[int] = set()
        for _gap, _before, _t, b, ti, bi in pairs:
            if ti in used_typed or bi in used_bank:
                continue
            used_typed.add(ti)
            used_bank.add(bi)
            out.append((slug, b, cents))
    return out


@dataclass
class Money:
    """Typed and bank money by kind or category and day, over the whole
    months the dates touch."""
    typed: Sums
    bank: Sums
    # Bank rows left out because a person typed them.
    twins: Sums
    names: dict[str, Category]
    # Categories the store took off the statement (bank rows only).
    off: set[str]


def _by_day(rows: list[tuple[str, date, int]]) -> Sums:
    out: Sums = {}
    for slug, on, cents in rows:
        days = out.setdefault(slug, {})
        days[on] = days.get(on, 0) + cents
    return out


def read_money(
    db: Session, store_id: int, start: date, end: date, *, with_bank: bool,
) -> Money:
    names = categories(db, store_id)
    first, last = whole_months(start, end)

    def kind(slug: str) -> str:
        return meaning(names.get(slug), slug)

    entries = [
        (kind(str(slug)), on, int(cents))
        for slug, on, cents in db.query(
            RetailPLEntry.slug, RetailPLEntry.day, RetailPLEntry.amount_cents,
        ).filter(RetailPLEntry.store_id == store_id)
    ]
    typed = [r for r in entries if first <= r[1] <= last]
    if not with_bank:
        return Money(_by_day(typed), {}, {}, names, set())
    query = _bank_rows(db, store_id)
    day = query.column_descriptions[1]["expr"]
    bank = [
        (kind(slug), on, cents)
        for slug, on, cents in _rows(query.filter(day >= first, day <= last))
    ]
    # Pairs are found over everything ever typed, so which bank row a
    # typed amount covers never depends on the dates asked for.
    twins = [
        r for r in same_money(entries, _twin_candidates(query, entries, kind))
        if first <= r[1] <= last
    ] if entries else []
    sums = _by_day(bank)
    for slug, on, cents in twins:
        sums[slug][on] -= cents
    off = {
        str(slug) for (slug,) in db.query(RetailPLBankLine.slug).filter(
            RetailPLBankLine.store_id == store_id,
            RetailPLBankLine.counted.is_(False),
        )
    }
    return Money(_by_day(typed), sums, _by_day(twins), names, off)


def _twin_candidates(
    query: Any, entries: list[tuple[str, date, int]], kind: Any,
) -> list[tuple[str, date, int]]:
    """The bank rows with an amount somebody typed."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    amounts = sorted({cents for _slug, _on, cents in entries})
    found: list[tuple[str, date, int]] = []
    for i in range(0, len(amounts), 200):
        part = amounts[i:i + 200]
        found += _rows(query.filter(func.abs(Txn.amount_cents).in_(part)))
    return [(kind(slug), on, cents) for slug, on, cents in found]


# ── What the store's own pages already hold ────────────────────


def fuel_invoice_months(db: Session, store_id: int) -> set[Month]:
    """The months with a fuel invoice: there the invoices give the cost
    of the fuel sold, and money paid for fuel would repeat it."""
    from api.Modules.Fuel.Models import FuelInvoice
    from api.Modules.Fuel.Services import fuel_enabled
    if not fuel_enabled(db, store_id):
        return set()
    return {
        month_of(day) for (day,) in db.query(FuelInvoice.invoice_date)
        .filter(FuelInvoice.store_id == store_id).distinct()
    }


def lottery_sheet_months(db: Session, store_id: int) -> set[Month]:
    from api.Modules.Lottery.Models import LotteryDaySheet
    return {
        month_of(day) for (day,) in db.query(LotteryDaySheet.day).filter(
            LotteryDaySheet.store_id == store_id,
            LotteryDaySheet.commissions_cents != 0,
        ).distinct()
    }


@dataclass
class Held:
    fuel_months: set[Month]
    lottery_months: set[Month]
    # A Daily book line works the lottery commission out by itself.
    lottery_line: bool

    def reason(self, kind: str, day: date) -> str | None:
        """Why money of ``kind`` paid on ``day`` is not counted again."""
        if kind == FUEL and month_of(day) in self.fuel_months:
            return "fuel_invoices"
        if kind == LOTTERY and month_of(day) in self.lottery_months:
            return "lottery_sheet"
        if kind == LOTTERY and self.lottery_line:
            return "lottery_line"
        return None


def held_elsewhere(db: Session, store_id: int, *, lottery_line: bool) -> Held:
    return Held(
        fuel_invoice_months(db, store_id),
        lottery_sheet_months(db, store_id), lottery_line,
    )


# ── Onto the statement ─────────────────────────────────────────


def add_money(out: RetailPL, money: Money, held: Held) -> dict[date, int]:
    """Put the typed and bank money on their lines. Returns what was
    paid for fuel, day by day over the whole months: the fuel part
    (``fuel.py``) sets it against the fuel sales."""
    bought: dict[date, int] = defaultdict(int)
    left: dict[tuple[str, str], int] = defaultdict(int)
    for source, sums in (("typed", money.typed), ("bank", money.bank)):
        for slug, days in sums.items():
            counted = 0
            for day, cents in days.items():
                if not cents:
                    continue
                reason = held.reason(slug, day)
                if reason is None and source == "bank" and slug in money.off:
                    reason = "choice"
                inside = out.d_from <= day <= out.d_to
                if reason is not None:
                    left[(slug, reason)] += cents if inside else 0
                elif slug == FUEL:
                    bought[day] += cents
                elif inside:
                    counted += cents
            if counted:
                _group(out, money, slug).append(Line(
                    key=slug, name=_name(money, slug), amount_cents=counted,
                    source=source,
                ))
    for slug, days in money.twins.items():
        left[(slug, "typed")] += sum(
            c for d, c in days.items() if out.d_from <= d <= out.d_to
        )
    out.left_out += [
        LeftOut(
            key=slug, name=_name(money, slug), amount_cents=cents,
            reason=reason, bank=reason == "choice",
        )
        for (slug, reason), cents in left.items() if cents
    ]
    return dict(bought)


def _group(out: RetailPL, money: Money, slug: str) -> list[Line]:
    if slug == GOODS:
        return out.cost
    if slug == LOTTERY:
        return out.other_income
    cat = money.names.get(slug)
    return out.other_income if cat is not None and cat.income else out.expenses


def _name(money: Money, slug: str) -> str:
    cat = money.names.get(slug)
    return cat.name if cat is not None else ""


def add_invoices(db: Session, store_id: int, out: RetailPL) -> None:
    """Retail → Purchases, by invoice date, paid or not. One paid from
    the register's cash is already in the Daily book's Purchases."""
    from api.Modules.Catalog.Models import PurchaseInvoice as Inv
    for ticked, total, count in (
        db.query(
            Inv.paid_from_register,
            func.sum(Inv.subtotal_cents + Inv.tax_cents + Inv.other_cents),
            func.count(Inv.id),
        )
        .filter(
            Inv.store_id == store_id,
            Inv.invoice_date >= out.d_from, Inv.invoice_date <= out.d_to,
        )
        .group_by(Inv.paid_from_register)
    ):
        cents = int(total or 0)
        if not cents:
            continue
        if ticked:
            out.left_out.append(LeftOut(
                key="invoices", name="", amount_cents=cents,
                reason="paid_from_register",
            ))
        else:
            out.cost.append(Line(
                key="invoices", name="", amount_cents=cents,
                source="invoices", count=int(count),
            ))


def rows_without_category(
    db: Session, store_id: int, start: date, end: date,
) -> int:
    """Bank rows nobody (and no rule) gave a category yet."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    from api.Modules.BankSync.Services.charges import booking_day_expr
    day = booking_day_expr()
    return int(db.query(func.count(Txn.id)).filter(
        Txn.store_id == store_id, day >= start, day <= end,
        Txn.dismissed_at.is_(None),
        or_(Txn.status.is_(None), Txn.status != "void"),
        or_(Txn.category_slug.is_(None), Txn.category_slug == ""),
        Txn.daily_line_item_id.is_(None),
    ).scalar() or 0)


__all__ = [
    "BANK_CHARGES", "FUEL", "GOODS", "LOTTERY", "SAME_MONEY_DAYS",
    "Category", "Held", "Money", "add_invoices", "add_money", "categories",
    "held_elsewhere", "meaning", "month_of", "read_money",
    "rows_without_category", "same_money", "whole_months",
]
