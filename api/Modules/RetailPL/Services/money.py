"""RetailPL — money that is not on the Daily book: vendor invoices,
what a person typed on its Expenses tab, and the bank.

**The bank helps, it never decides** (owner, 2026-12-22: not every
store reconciles, and typing must work beside an automatic bank):

* what a person typed always counts;
* a bank row that is the same money (same category and amount, within
  ``SAME_MONEY_DAYS``) is the one left out, each typed amount covering
  one bank row; an expense paid in cash never reaches the bank, so it
  covers none;
* fuel bills count as the cost of fuel only at a store with no fuel
  invoice that month or lately, and lottery commission only in a month
  with none on the lottery's own page or worked out by a Daily book
  line: by month, so the answer never depends on the dates asked for;
* a refund takes back what it refunds: money in on an expense, money out
  on an income.

**The category picked decides the P&L** (owner, 2026-12-30): a bank row
on one of Retail's own names (``rec_``) is on this statement, one on a
money services name on the Monthly P&L. Bank charges are the shared
account's: here only at a store without money services.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLEntry
from api.Modules.RetailPL.Services.expense_categories import (
    BANK_CHARGES, BANK_SLUGS, FUEL, GOODS, INCOME, LOTTERY, PREFIX,
    store_names,
)
from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

# A check clears within days; three weeks never reaches next month's
# rent, which has the same amount.
SAME_MONEY_DAYS = 20
# An invoice's fuel is sold, and its bill paid, in the months after it
# too: this many keep using the invoices.
INVOICE_MONTHS_AFTER = 2
# Paid with money that never goes through the bank account.
CASH = "cash"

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
    # "" for a built-in kind: the page names it.
    name: str
    income: bool


def categories(db: Session, store_id: int) -> dict[str, Category]:
    """Everything money can be on beside goods, fuel and the lottery:
    bank charges and the store's own names, deleted ones too: old money
    keeps its name."""
    return {
        BANK_CHARGES: Category(BANK_CHARGES, "", False),
        **{
            c.slug: Category(c.slug, c.name, c.section == INCOME)
            for c in store_names(db, store_id)
        },
    }


def _bank_query(db: Session, store_id: int, *tags: Any) -> Any:
    """The bank rows on one of ``tags``, by booking day: the Monthly
    P&L's own rule (INVARIANTS "Month-end"), dismissed and void rows
    nowhere. Columns: slug, day, cents (money out is a minus)."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    from api.Modules.BankSync.Services.charges import booking_day_expr
    return db.query(
        Txn.category_slug, booking_day_expr(), Txn.amount_cents,
    ).filter(
        Txn.store_id == store_id, Txn.amount_cents != 0,
        Txn.dismissed_at.is_(None),
        or_(Txn.status.is_(None), Txn.status != "void"),
        or_(*tags),
    )


def _bank_rows(db: Session, store_id: int, *, charges: bool) -> Any:
    """The bank rows that are this statement's. ``charges``: the bank's
    own too, at a store without money services."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    tags = [Txn.category_slug.like(f"{PREFIX[:-1]}#_%", escape="#")]
    if charges:
        tags.append(Txn.category_slug.like("bank#_charge%", escape="#"))
    return _bank_query(db, store_id, *tags)


def _rows(query: Any, names: dict[str, Category]) -> list[tuple[str, date, int]]:
    """Each row's kind or category, day, and what it adds to its line."""
    from api.Modules.BankSync.Services.categories import is_bank_charge_family
    out = []
    for raw, on, cents in query:
        if on is None:
            continue
        slug = BANK_CHARGES if is_bank_charge_family(str(raw)) else str(raw)
        kind = BANK_SLUGS.get(slug, slug)
        cat = names.get(kind)
        earned = kind == LOTTERY or (cat is not None and cat.income)
        out.append((
            kind,
            on if isinstance(on, date) else date.fromisoformat(str(on)[:10]),
            int(cents) if earned else -int(cents),
        ))
    return out


def same_money(
    typed: list[tuple[str, date, int]], bank: list[tuple[str, date, int]],
) -> list[tuple[str, date, int]]:
    """The bank rows a person already typed: same category, same
    amount, within ``SAME_MONEY_DAYS``. One typed amount covers one bank
    row. As many as can be are paired, then the nearest days win (a tie
    goes to the later bank day: money clears after it is paid): a weekly
    payroll that clears ten days late still pairs every week, and one
    typed from December on never takes November's bank rows."""
    waiting: dict[tuple[str, int], list[date]] = defaultdict(list)
    for slug, on, cents in bank:
        waiting[(slug, cents)].append(on)
    said: dict[tuple[str, int], list[date]] = defaultdict(list)
    for slug, on, cents in typed:
        if (slug, cents) in waiting:
            said[(slug, cents)].append(on)
    out: list[tuple[str, date, int]] = []
    for (slug, cents), typed_days in said.items():
        for t_days, b_days in _runs(
            sorted(typed_days), sorted(waiting[(slug, cents)]),
        ):
            out += [(slug, day, cents) for day in _paired(t_days, b_days)]
    return out


def _runs(
    typed: list[date], bank: list[date],
) -> list[tuple[list[date], list[date]]]:
    """The typed days in groups that share no bank day, each with the
    bank days it can reach: a short pairing instead of one of years."""
    window = timedelta(days=SAME_MONEY_DAYS)
    groups: list[list[date]] = []
    for day in typed:
        if groups and day - groups[-1][-1] <= 2 * window:
            groups[-1].append(day)
        else:
            groups.append([day])
    return [
        (days, [
            b for b in bank
            if days[0] - b <= window and b - days[-1] <= window
        ])
        for days in groups
    ]


def _paired(typed: list[date], bank: list[date]) -> list[date]:
    """The bank days covered. Amounts are equal, so days in order pair
    in order: the best of (most pairs, fewest days apart, fewest bank
    days before their typed one), one day more at a time."""
    # best[j]: over the typed days so far and the first j bank days.
    best = [(0, 0, 0)] * (len(bank) + 1)
    # How each step was reached: "typed" or "bank" left alone, or "pair".
    steps: list[list[str]] = []
    for t in typed:
        row, how = [best[0]], ["typed"]
        for j, b in enumerate(bank, 1):
            choices = [(best[j], "typed"), (row[j - 1], "bank")]
            gap = abs((b - t).days)
            if gap <= SAME_MONEY_DAYS:
                pairs, days, early = best[j - 1]
                choices.append(
                    ((pairs - 1, days + gap, early + (b < t)), "pair"),
                )
            chosen = min(choices, key=lambda c: c[0])
            row.append(chosen[0])
            how.append(chosen[1])
        best = row
        steps.append(how)
    out: list[date] = []
    i, j = len(typed), len(bank)
    while i and j:
        step = steps[i - 1][j]
        if step == "pair":
            out.append(bank[j - 1])
        i -= step != "bank"
        j -= step != "typed"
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
    # Typed amounts on a name that is not one of the store's: slug →
    # what it was called.
    strays: dict[str, str]


def _by_day(rows: list[tuple[str, date, int]]) -> Sums:
    out: Sums = {}
    for slug, on, cents in rows:
        days = out.setdefault(slug, {})
        days[on] = days.get(on, 0) + cents
    return out


def read_money(
    db: Session, store_id: int, start: date, end: date, *,
    money_services: bool,
) -> Money:
    """``money_services``: the store does them too, so the bank's own
    charges are on its Monthly P&L."""
    names = categories(db, store_id)
    first, last = whole_months(start, end)
    said = [
        (str(slug), on, int(cents), how)
        for slug, on, cents, how in db.query(
            RetailPLEntry.slug, RetailPLEntry.day,
            RetailPLEntry.amount_cents, RetailPLEntry.paid_by,
        ).filter(RetailPLEntry.store_id == store_id)
    ]
    typed = [r[:3] for r in said if first <= r[1] <= last]
    entries = [r[:3] for r in said if r[3] != CASH]
    query = _bank_rows(db, store_id, charges=not money_services)
    day = query.column_descriptions[1]["expr"]
    bank = _rows(query.filter(day >= first, day <= last), names)
    # Pairs are found over everything ever typed, so which bank row a
    # typed amount covers never depends on the dates asked for.
    twins = [
        r for r in same_money(entries, _twin_candidates(query, entries, names))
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
    strays = {slug for slug, _on, _cents in typed} - {
        GOODS, FUEL, LOTTERY, *names,
    }
    return Money(
        _by_day(typed), sums, _by_day(twins), names, off,
        old_names(db, store_id, strays) if strays else {},
    )


def old_names(db: Session, store_id: int, slugs: Iterable[str]) -> dict[str, str]:
    """What the money services' names in ``slugs`` are called; one nobody
    knows is ""."""
    from api.Modules.BankSync.Services.categories import (
        BANK_PL_CATEGORIES, MONTHLY_BOOK_KINDS, bank_category_label,
    )
    from api.Modules.Monthly.Services.custom_categories import store_categories
    from api.Modules.Monthly.Services.labels import resolved_line_labels
    labels = resolved_line_labels(db, store_id)
    own = {c.slug: str(c.name) for c in store_categories(db, store_id)}
    known = {*BANK_PL_CATEGORIES, *MONTHLY_BOOK_KINDS, "returned_check"}
    return {
        slug: own[slug] if slug in own
        else bank_category_label(slug, labels).removeprefix("P&L · ")
        if slug in known else ""
        for slug in slugs
    }


def left_behind(
    db: Session, store_id: int, start: date, end: date,
) -> list[LeftOut]:
    """The bank rows of a store whose money services were switched off
    that still carry a money services name: on neither P&L until they
    get one of Retail's, so they are named. Ones booked on the MSB daily
    book as an expense too."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    from api.Modules.BankSync.Services.categories import (
        BANK_PL_CATEGORIES, MONTHLY_BOOK_KINDS, monthly_pl_tags,
    )
    from api.Modules.Monthly.Services.custom_categories import store_categories
    from api.Modules.Monthly.Services.labels import MONTHLY_LINE_SECTIONS
    own = {c.slug: c for c in store_categories(db, store_id)}
    sums: dict[str, int] = defaultdict(int)
    query = _bank_query(
        db, store_id, monthly_pl_tags(charges=False),
        Txn.category_slug.in_([*sorted(MONTHLY_BOOK_KINDS), "returned_check"]),
    )
    day = query.column_descriptions[1]["expr"]
    for raw, _on, cents in query.filter(day >= start, day <= end):
        slug = str(raw)
        cat = own.get(slug)
        income = (
            str(cat.section) == INCOME if cat is not None
            else MONTHLY_LINE_SECTIONS.get(
                BANK_PL_CATEGORIES.get(slug, "")) == "Income"
        )
        sums[slug] += int(cents) if income else -int(cents)
    called = old_names(db, store_id, sums) if sums else {}
    return [
        LeftOut(
            key=slug, amount_cents=cents, reason="money_services",
            name=called[slug],
        )
        for slug, cents in sorted(sums.items()) if cents
    ]


def _twin_candidates(
    query: Any, entries: list[tuple[str, date, int]],
    names: dict[str, Category],
) -> list[tuple[str, date, int]]:
    """The bank rows with an amount somebody typed."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    amounts = sorted({cents for _slug, _on, cents in entries})
    found: list[tuple[str, date, int]] = []
    for i in range(0, len(amounts), 200):
        part = amounts[i:i + 200]
        found += _rows(query.filter(func.abs(Txn.amount_cents).in_(part)), names)
    return found


# ── What the store's own pages already hold ────────────────────


def fuel_invoice_months(db: Session, store_id: int) -> set[Month]:
    """The months whose fuel is costed by the invoices: one with a fuel
    invoice, and the two after it. A tank sells last month's delivery and
    the bank pays for it weeks later; counting that payment as this
    month's fuel would charge one delivery twice. An invoice with no
    amount says nothing of the cost."""
    from api.Modules.Fuel.Models import FuelInvoice, FuelInvoiceLine
    from api.Modules.Fuel.Services import fuel_enabled
    if not fuel_enabled(db, store_id):
        return set()
    with_invoice = {
        month_of(day) for (day,) in db.query(FuelInvoice.invoice_date)
        .join(FuelInvoiceLine, FuelInvoiceLine.invoice_id == FuelInvoice.id)
        .filter(
            FuelInvoice.store_id == store_id, FuelInvoiceLine.amount_cents > 0,
        ).distinct()
    }
    return {
        _months_later(year, month, after)
        for year, month in with_invoice
        for after in range(INVOICE_MONTHS_AFTER + 1)
    }


def _months_later(year: int, month: int, after: int) -> Month:
    years, left = divmod(month - 1 + after, 12)
    return year + years, left + 1


@dataclass
class Held:
    fuel_months: set[Month]
    # Months a Daily book line works out a lottery commission: one that
    # comes to nothing holds nothing.
    line_months: set[Month]
    # The store does money services too: the shared account's charges are
    # on its Monthly P&L.
    charges_elsewhere: bool

    def reason(self, kind: str, day: date) -> str | None:
        """Why money of ``kind`` paid on ``day`` is not counted again."""
        if kind == FUEL and month_of(day) in self.fuel_months:
            return "fuel_invoices"
        if kind == LOTTERY and month_of(day) in self.line_months:
            return "lottery_line"
        if kind == BANK_CHARGES and self.charges_elsewhere:
            return "monthly_pl"
        return None


def held_elsewhere(
    db: Session, store_id: int, *, line_months: set[Month],
    money_services: bool,
) -> Held:
    return Held(
        fuel_invoice_months(db, store_id), line_months, money_services,
    )


def paid_months(money: Money, held: Held, kind: str) -> set[Month]:
    """The months money of ``kind`` came in, typed or on the bank: a
    small bank charge alone is not a commission."""
    sums: dict[Month, int] = defaultdict(int)
    for days in (money.typed, {} if kind in money.off else money.bank):
        for day, cents in days.get(kind, {}).items():
            if held.reason(kind, day) is None:
                sums[month_of(day)] += cents
    return {month for month, cents in sums.items() if cents > 0}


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
                reason = (
                    "no_name" if slug in money.strays
                    else held.reason(slug, day)
                )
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
    return cat.name if cat is not None else money.strays.get(slug, "")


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
    "BANK_CHARGES", "CASH", "FUEL", "GOODS", "LOTTERY", "SAME_MONEY_DAYS",
    "Category", "Held", "Money", "add_money", "categories",
    "held_elsewhere", "left_behind", "month_of", "old_names",
    "read_money",
    "rows_without_category", "same_money", "whole_months",
]
