"""RetailPL — the commission a store says it keeps, worked out.

A department sold for a commission (Lottery, Lotto, phone cards) has its
whole sale in the Daily book's In column, because all of it is in the
drawer. Only the store's share is income (owner, 2026-12-23): what each
department sold that day × the percent on it
(``Department.commission_rate``), rounded by its day.

**The Daily book's figure decides; the register only splits it.** A line
one percent is on earns its figure × that percent. Where departments
with different percents (or prizes) share a line, or refunds were taken
apart from it, the register's day report says what each one sold: when
that is what the line holds, each department's own net sale counts; when
a person corrected the line, the same share of their figure does. A day
typed by hand takes the lowest percent, so it never says too much.

**It is an estimate and comes last.** The real figure replaces it, never
adds to it:

* a day whose lottery receipt has a commission uses that;
* a month in which a Daily book line of the store's own already holds
  the commission (``own_lines``), or a person typed or the bank paid
  lottery commission, uses that.

A department put on a line that is store sales already has its whole
sale counted, so it earns no commission on top (the page names it,
``pass_through_in_sales``).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

LOTTERY_ESTIMATE = "lottery_estimate"
OTHER_ESTIMATE = "commission_estimate"
# Why an estimate is not counted.
REAL_FIGURE = "real_commission"


@dataclass(frozen=True)
class Seller:
    """One department on a line, and what the store keeps of it."""
    codes: tuple[str, ...]
    rate: Decimal
    key: str                # which of the two estimates
    effect: int = 1         # added to the line, or subtracted
    # Its discounts / refunds go to lines of their own.
    discount_apart: bool = False
    refund_apart: bool = False


@dataclass
class SoldLine:
    """A Daily book line that holds commission departments' sales."""
    sellers: list[Seller]
    # In: its figure is what was sold, whatever sign a department is
    # put on it with. Out: a department taken off it was sold.
    way: int = 1
    # The lines that hold what was given back of these departments
    # alone → what a plus figure on them does to the sale.
    given_back: dict[str, int] = field(default_factory=dict)
    # The departments' and the line's names.
    names: list[str] = field(default_factory=list)

    @property
    def one_rate(self) -> bool:
        return len({(s.rate, s.key) for s in self.sellers}) == 1

    @property
    def needs_register(self) -> bool:
        return not self.one_rate or bool(self.given_back) or any(
            s.discount_apart or s.refund_apart for s in self.sellers
        )


Sellers = dict[str, SoldLine]


def commission_lines(
    db: Session, store_id: int, sales_lines: set[str],
) -> Sellers:
    """The Daily book lines that hold a commission department's sales.
    ``sales_lines``: the lines that are store sales already."""
    from api.Modules.DayClose.Models import Department
    from api.Modules.DayClose.Services import pos_codes_by_department
    from api.Modules.DayClose.Services.department_types import (
        list_types, takes_commission,
    )
    from api.Modules.Lottery.Services.day_sheet import LOTTERY_TYPES
    from api.Modules.StoreBook.Models import line_key
    from api.Modules.StoreBook.Services.accounts import (
        target_columns, targets_for,
    )
    from api.Modules.StoreBook.Services.type_lines import type_lines

    rows = db.query(Department).filter_by(
        store_id=store_id,
    ).order_by(Department.id).all()
    if not any(d.commission_rate for d in rows):
        return {}
    keeps = {str(t.key) for t in list_types(db) if takes_commission(t)}
    codes = pos_codes_by_department(db, store_id)
    columns = target_columns(db, store_id)
    targets = targets_for(db, store_id, rows)

    def estimate(kind: str) -> str:
        return LOTTERY_ESTIMATE if kind in LOTTERY_TYPES else OTHER_ESTIMATE

    # A deleted department speaks for its line only when no other one is
    # on it: the days it sold on keep their commission.
    active: Sellers = {}
    deleted: Sellers = {}
    apart: dict[str, set[str]] = defaultdict(set)
    rates: dict[tuple[str, bool], list[float]] = defaultdict(list)
    for dept in rows:
        target = targets[int(dept.id)]
        kind = str(dept.department_type)
        rate = dept.commission_rate if kind in keeps else None
        if rate:
            rates[(kind, bool(dept.is_active))].append(float(rate))
        if not target.is_line:
            continue
        if dept.is_active:
            for line in {target.discount_line, target.refund_line} - {None}:
                apart[str(line)].add(target.line)
        if target.line in sales_lines:
            continue
        held = active if dept.is_active else deleted
        on_line = held.setdefault(target.line, SoldLine(
            sellers=[],
            way=target.effect if columns.get(target.line) == "tenders" else 1,
        ))
        on_line.sellers.append(Seller(
            codes=tuple(codes.get(int(dept.id), [])),
            rate=Decimal(str(rate or 0)), key=estimate(kind),
            effect=target.effect,
            discount_apart=target.discount_line is not None,
            refund_apart=target.refund_line is not None,
        ))
        on_line.names.append(str(dept.name or ""))
    out: Sellers = {**deleted, **active}
    # A type's own line whose departments were all put on another one
    # still holds the days before that: they keep their commission.
    for kind, own in type_lines(db, store_id).items():
        key = line_key(int(own.id))
        was = rates[(kind, True)] or rates[(kind, False)]
        if was and key not in out and key not in sales_lines:
            out[key] = SoldLine(sellers=[Seller(
                codes=(), rate=Decimal(str(min(was))), key=estimate(kind),
            )])
    out = {
        line: on_it for line, on_it in out.items()
        if any(s.rate for s in on_it.sellers)
    }
    for line, mains in apart.items():
        if len(mains) == 1 and (on_it := out.get(next(iter(mains)))):
            # Given back is a plus figure in Out, a minus one in In.
            on_it.given_back[line] = -1 if columns.get(line) == "tenders" else 1
    return out


# ── The store's own commission lines ───────────────────────────

_COMMISSION = re.compile(r"commis|comisi", re.I)
_LOTTERY = re.compile(r"lott|loter|scratch|raspad", re.I)


def _words(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[^\W\d_]{4,}", text.lower())
        if not _COMMISSION.search(w)
    }


def own_lines(chart: Any, counted: set[str], lines: Sellers) -> dict[str, set[str]]:
    """The Daily book lines that already hold a commission as income:
    line key → the estimates it stands for. One worked out from the
    percent (``COMMISSION(type)``) or from a line the sales are on, or
    one a person types and calls a commission ("Lottery commission").
    ``counted``: the lines that count as earned."""
    from api.Modules.Lottery.Services.day_sheet import LOTTERY_TYPES
    from api.Modules.StoreBook.Services.formulas import codes_in, types_in
    if not lines:
        return {}
    on_line = {key: {s.key for s in x.sellers if s.rate} for key, x in lines.items()}
    # code → the estimates its figure is made of.
    made: dict[str, set[str]] = {
        a.code: set(on_line.get(a.key, ())) for a in chart.accounts
    }
    out: dict[str, set[str]] = {}
    for account in chart.order:
        kinds = types_in(account.tree)
        found = {
            LOTTERY_ESTIMATE if kind in LOTTERY_TYPES else OTHER_ESTIMATE
            for kind in kinds
        }.union(*(made.get(code, set()) for code in codes_in(account.tree)))
        made[account.code] = found
        if account.key in counted and found:
            out[account.key] = found
    names = {
        key: set().union(*(
            _words(name) for x in lines.values() for name in x.names
            if any(s.key == key and s.rate for s in x.sellers)
        ))
        for key in (LOTTERY_ESTIMATE, OTHER_ESTIMATE)
    }
    for account in chart.accounts:
        if (
            account.source != "entry" or account.key not in counted
            or not _COMMISSION.search(account.name)
        ):
            continue
        if _LOTTERY.search(account.name):
            out[account.key] = {LOTTERY_ESTIMATE}
        else:
            said = {
                key for key, words in names.items() if words & _words(account.name)
            }
            if said:
                out[account.key] = said
    return out


# ── A day ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Sale:
    """A register number's day, as the register signs it."""
    net: int = 0
    discount: int = 0
    refund: int = 0


def _sold(
    db: Session, store_id: int, start: date, end: date,
) -> dict[date, dict[str, Sale]]:
    """day → register number → what the register's day report says it
    sold."""
    from api.Modules.PosImport.Models import (
        PosMerchandiseCodeMovement as Mcm, PosMiscSummaryMovement as Msm,
    )
    from api.Modules.PosImport.Services.movement_ingest import is_day_report
    from api.Modules.StoreBook.Services.accounts import (
        department_amounts, mcm_reports_net,
    )

    def by_day(model: Any, *more: Any) -> dict[date, list[Any]]:
        rows: dict[date, list[Any]] = defaultdict(list)
        for row in db.query(model).filter(
            model.store_id == store_id, is_day_report(model),
            model.book_date >= start, model.book_date <= end, *more,
        ).order_by(model.id):
            rows[row.book_date].append(row)
        return rows

    totals = by_day(Msm, Msm.summary_code == "totalizer")
    out: dict[date, dict[str, Sale]] = {}
    for day, rows in by_day(Mcm).items():
        net_mcm = mcm_reports_net(rows, totals.get(day, []))
        sums: dict[str, list[int]] = {}
        for row in rows:
            x = department_amounts(row, net_mcm=net_mcm)
            held = sums.setdefault(str(row.merchandise_code), [0, 0, 0])
            for i, cents in enumerate((x.net_cents, x.discount_cents, x.refund_cents)):
                held[i] += cents
        out[day] = {code: Sale(*x) for code, x in sums.items()}
    return out


def _cents(amount: Decimal) -> int:
    return int(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def day_commissions(
    line: SoldLine, cents: int, sold: dict[str, Sale] | None = None,
    given_back: int = 0,
) -> dict[str, int]:
    """What the store keeps of one line's day, by estimate. ``cents``:
    the line's figure; ``sold``: the register's day, None when it sent
    none; ``given_back``: what the lines beside it take off the sale."""
    exact: dict[str, Decimal] = defaultdict(Decimal)
    explained = 0
    parts: list[int] = []
    for seller in line.sellers:
        sales = [(sold or {}).get(code, Sale()) for code in seller.codes]
        net = sum(x.net for x in sales)
        part = seller.effect * (
            net - (sum(x.discount for x in sales) if seller.discount_apart else 0)
            - (sum(x.refund for x in sales) if seller.refund_apart else 0)
        )
        parts.append(part)
        explained += part
        exact[seller.key] += Decimal(net * seller.effect * line.way) * seller.rate
    if sold and any(parts) and explained == cents:
        out = dict(exact)               # what the register sent
    elif sold and explained and all(part >= 0 for part in parts):
        # A person corrected the line: the same share of their figure.
        out = {
            key: amount * cents / explained for key, amount in exact.items()
        }
    else:
        rate = min(s.rate for s in line.sellers)
        out = {line.sellers[0].key: Decimal(cents * line.way + given_back) * rate}
    return {key: got for key, amount in out.items() if (got := _cents(amount))}


@dataclass
class Real:
    """Where an estimate's real figure is known."""
    # Days with a lottery receipt.
    days: set[date]
    # estimate → its months.
    months: dict[str, set[tuple[int, int]]]

    def has(self, key: str, day: date) -> bool:
        return (day.year, day.month) in self.months.get(key, set()) or (
            key == LOTTERY_ESTIMATE and day in self.days
        )


def add_estimates(
    db: Session, store_id: int, out: RetailPL, lines: Sellers,
    held: list[tuple[date, dict[str, int]]], real: Real,
) -> None:
    """Put the two estimates on the statement. ``held``: each day's
    figure of every Daily book line."""
    if not lines:
        return
    sold = _sold(db, store_id, out.d_from, out.d_to) if any(
        x.needs_register for x in lines.values()
    ) else {}
    counted: dict[str, int] = defaultdict(int)
    left: dict[str, int] = defaultdict(int)
    for day, figures in held:
        for line, on_it in lines.items():
            back = sum(
                figures.get(key, 0) * sign for key, sign in on_it.given_back.items()
            )
            for key, cents in day_commissions(
                on_it, figures.get(line, 0),
                sold.get(day) if on_it.needs_register else None, back,
            ).items():
                replaced = real.has(key, day)
                (left if replaced else counted)[key] += cents
                if key == LOTTERY_ESTIMATE:
                    was = out.lottery_days.get(day, (0, False))[0]
                    out.lottery_days[day] = (was + cents, replaced)
    for key in (LOTTERY_ESTIMATE, OTHER_ESTIMATE):
        if counted[key]:
            out.other_income.append(Line(
                key=key, name="", amount_cents=counted[key], source="estimate",
            ))
        if left[key]:
            out.left_out.append(LeftOut(
                key=key, name="", amount_cents=left[key], reason=REAL_FIGURE,
            ))


__all__ = [
    "LOTTERY_ESTIMATE", "OTHER_ESTIMATE", "REAL_FIGURE", "Real", "Sale",
    "Seller", "Sellers", "SoldLine", "add_estimates", "commission_lines",
    "day_commissions", "own_lines",
]
