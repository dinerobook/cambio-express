"""RetailPL — money that is not on the Daily book: vendor invoices,
what a person typed on the page, and the bank.

**The bank helps, it never decides** (owner, 2026-12-22: not every
store reconciles, and typing must work beside an automatic bank):

* what a person typed always counts;
* a bank row that is the same money (same category and amount, within
  ``SAME_MONEY_DAYS``) is the one left out, each typed amount covering
  one bank row;
* fuel bills count as the cost of fuel only at a store with no fuel
  invoice that month or lately, and lottery commission only in a month
  with none on the lottery's own page or worked out by a Daily book
  line: by month, so the answer never depends on the dates asked for;
* a refund takes back what it refunds: money in on an expense, money out
  on an income.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Models import RetailPLBankLine, RetailPLEntry
from api.Modules.RetailPL.Services.commission import is_lottery_commission
from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

# The page's own three kinds, beside the store's P&L categories.
GOODS = "goods"
FUEL = "fuel"
LOTTERY = "lottery"
BANK_CHARGES = "bank_charges"
# The Expenses line of what a person marked "For store use" on an
# invoice.
STORE_USE = "store_use"
# A category the starting lists hold (System → Starting categories)
# that means one of them, by its name.
MEANS = {"fuel purchases": FUEL, "lottery commission": LOTTERY}

# A check clears within days; three weeks never reaches next month's
# rent, which has the same amount.
SAME_MONEY_DAYS = 20
# An invoice's fuel is sold, and its bill paid, in the months after it
# too: this many keep using the invoices.
INVOICE_MONTHS_AFTER = 2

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
    """``fuel`` or ``lottery`` for a category of that name ("Lotto
    commission", "Comisión de lotería"), else the slug itself. A
    sub-category reads "Fuel › Fuel purchases"."""
    if cat is None:
        return slug
    kind = MEANS.get(cat.name.split("›")[-1].strip().casefold())
    if kind is None and cat.income and is_lottery_commission(cat.name):
        return LOTTERY
    return kind or slug


def _bank_rows(db: Session, store_id: int) -> Any:
    """The bank rows that are P&L money, by booking day: the Monthly
    P&L's own rule (INVARIANTS "Month-end"), dismissed and void rows
    nowhere. Columns: slug, day, cents (money out is a minus)."""
    from api.Modules.BankSync.Models import BankTransaction as Txn
    from api.Modules.BankSync.Services.categories import BANK_PL_CATEGORIES
    from api.Modules.BankSync.Services.charges import booking_day_expr
    day = booking_day_expr()
    return db.query(
        Txn.category_slug, day, Txn.amount_cents,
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


def _rows(query: Any, names: dict[str, Category]) -> list[tuple[str, date, int]]:
    """Each row's kind or category, day, and what it adds to its line."""
    from api.Modules.BankSync.Services.categories import is_bank_charge_family
    out = []
    for raw, on, cents in query:
        if on is None:
            continue
        slug = BANK_CHARGES if is_bank_charge_family(str(raw)) else str(raw)
        cat = names.get(slug)
        kind = meaning(cat, slug)
        earned = kind == LOTTERY or (
            kind != FUEL and cat is not None and cat.income
        )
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
        (days, [b for b in bank if days[0] - window <= b <= days[-1] + window])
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
    return Money(_by_day(typed), sums, _by_day(twins), names, off)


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

    def reason(self, kind: str, day: date) -> str | None:
        """Why money of ``kind`` paid on ``day`` is not counted again."""
        if kind == FUEL and month_of(day) in self.fuel_months:
            return "fuel_invoices"
        if kind == LOTTERY and month_of(day) in self.line_months:
            return "lottery_line"
        return None


def held_elsewhere(
    db: Session, store_id: int, *, line_months: set[Month],
) -> Held:
    return Held(fuel_invoice_months(db, store_id), line_months)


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


def add_invoices(
    db: Session, store_id: int, out: RetailPL,
    held_by_day: list[tuple[date, dict[str, int]]],
) -> None:
    """Retail → Purchases, by invoice date, paid or not, once verified.
    One paid from the register's cash is already in the Daily book's
    Cash purchases, verified or not.

    What a person marked "For store use" on an invoice (bags, cleaning)
    is an expense, everything else on it the cost of the goods; the two
    are always the invoice's whole money (owner, 2026-12-29)."""
    from api.Modules.Catalog.Models import (
        PurchaseInvoice as Inv, PurchaseInvoiceLine as InvLine,
    )
    why = case(
        (Inv.paid_from_register.is_(True), "paid_from_register"),
        (Inv.verified_at.is_(None), "to_verify"),
        else_="",
    )
    shown = (
        Inv.store_id == store_id,
        Inv.invoice_date >= out.d_from, Inv.invoice_date <= out.d_to,
    )
    # A line of an invoice counts from its first Verify; marked later, it
    # waits to be verified again, and is no new money.
    marked = [
        (since, int(cents or 0)) for since, cents in
        db.query(
            func.coalesce(Inv.first_verified_at, Inv.created_at),
            func.sum(_signed(InvLine)),
        )
        .join(InvLine, InvLine.invoice_id == Inv.id)
        .filter(*shown, why == "", InvLine.store_use.is_(True))
        .group_by(Inv.id, Inv.first_verified_at, Inv.created_at)
    ]
    used = sum(cents for _since, cents in marked)
    out.to_store_use["invoices"] = marked
    for reason, total, count in (
        db.query(why, func.sum(Inv.total_cents), func.count(Inv.id))
        .filter(*shown).group_by(why).order_by(why)
    ):
        cents = int(total or 0)
        if reason and cents:
            out.left_out.append(LeftOut(
                key="invoices", name="", amount_cents=cents, reason=reason,
            ))
        elif not reason and cents != used:
            out.cost.append(Line(
                key="invoices", name="", amount_cents=cents - used,
                source="invoices", count=int(count),
            ))
    cash_used, cash_papers = _cash_store_use(db, store_id, out, held_by_day)
    if used + cash_used:
        out.expenses.append(Line(
            key=STORE_USE, name="", amount_cents=used + cash_used,
            source="invoices", count=len(marked) + cash_papers,
        ))


def _signed(line: Any) -> Any:
    """A line's money on its invoice: minus for what went back."""
    return case(
        (line.is_return.is_(True), -line.line_total_cents),
        else_=line.line_total_cents,
    )


def _cash_store_use(
    db: Session, store_id: int, out: RetailPL,
    held_by_day: list[tuple[date, dict[str, int]]],
) -> tuple[int, int]:
    """What the store used itself of the invoices paid from the
    register's cash comes off the Daily book's Cash purchases, day by
    day; the two together stay what the book says. Of a day whose box
    holds less than its invoices, the goods come first: a person who
    typed only the goods has the bags somewhere else. Returns the money
    and how many invoices it is of."""
    from api.Modules.Catalog.Models import (
        PurchaseInvoice as Inv, PurchaseInvoiceLine as InvLine,
    )
    from api.Modules.StoreBook.Services.cash_purchases import (
        LINE, cash_invoices,
    )
    line = next((x for x in out.cost if x.key == LINE), None)
    if line is None:
        return 0, 0
    paid = func.coalesce(Inv.paid_on, Inv.invoice_date)
    marked: dict[date, list[tuple[datetime, int]]] = defaultdict(list)
    for day, since, cents in (
        db.query(paid, Inv.created_at, func.sum(_signed(InvLine)))
        .join(InvLine, InvLine.invoice_id == Inv.id)
        .filter(
            Inv.store_id == store_id, Inv.paid_from_register.is_(True),
            paid >= out.d_from, paid <= out.d_to,
            InvLine.store_use.is_(True),
        ).group_by(Inv.id, paid, Inv.created_at)
        .order_by(Inv.created_at, Inv.id)
    ):
        marked[day].append((since, int(cents or 0)))
    whole = cash_invoices(db, store_id, out.d_from, out.d_to) if marked else {}
    moved: list[tuple[datetime, int]] = []
    papers = 0
    for day, held in held_by_day:
        used = sum(cents for _since, cents in marked.get(day, ()))
        if not used or not held[LINE]:
            continue
        least, most = min(used, 0), max(used, 0)
        part = min(max(held[LINE] - (whole[day][0] - used), least), most)
        if part:
            moved += _share(marked[day], part)
            papers += len(marked[day])
    line.amount_cents -= sum(cents for _since, cents in moved)
    if not line.amount_cents:
        out.cost.remove(line)
    out.to_store_use[LINE] = moved
    return sum(cents for _since, cents in moved), papers


def _share(
    marked: list[tuple[datetime, int]], part: int,
) -> list[tuple[datetime, int]]:
    """``part`` of a day's store use, to its invoices, the oldest first."""
    shares, whole, given = [], 0, 0
    for since, cents in marked:
        whole += cents
        now = min(max(whole, min(part, 0)), max(part, 0))
        shares.append((since, now - given))
        given = now
    return shares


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
    "STORE_USE",
    "Category", "Held", "Money", "add_invoices", "add_money", "categories",
    "held_elsewhere", "meaning", "month_of", "read_money",
    "rows_without_category", "same_money", "whole_months",
]
