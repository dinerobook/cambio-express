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
a person corrected the line, the same share of their figure does (what
the register sold, where prizes come off the same line). A day typed by
hand takes the lowest percent, so it never says too much.

**A day is worked out with the departments that were on the line then.**
A department that moved, left, or got another register number wrote its
old place down (``DepartmentPastLine``); one that arrived later says
nothing of the days before it. Days before everybody (a book typed for
the months before the departments were made) go by the first ones.

**It is an estimate and comes last.** The real figure replaces it, never
adds to it:

* a day whose lottery receipt has a commission uses that;
* a month in which a Daily book line of the store's own already holds
  the commission (``own_lines``), or a person typed or the bank paid
  it under its name, uses that, for the departments it is of
  ("Phone card commission" says nothing of the bill payments).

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
from typing import Any, cast

from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL

LOTTERY_ESTIMATE = "lottery_estimate"
OTHER_ESTIMATE = "commission_estimate"
# Why an estimate is not counted.
REAL_FIGURE = "real_commission"

# A Daily book line and which of the two estimates on it.
Pair = tuple[str, str]


@dataclass(frozen=True)
class Seller:
    """One department on a line, and what the store keeps of it."""
    codes: tuple[str, ...]
    rate: Decimal
    key: str                # which of the two estimates
    effect: int = 1         # added to the line, or subtracted
    # Lines of their own its discounts / refunds go to.
    discount_line: str | None = None
    refund_line: str | None = None
    # Its type, and whether it is money paid out (prizes).
    kind: str = ""
    paid_out: bool = False
    # Its first and last day on the line (None: always, still).
    since: date | None = None
    until: date | None = None

    @property
    def beside(self) -> set[str]:
        """The lines that hold what was given back of it."""
        return {x for x in (self.discount_line, self.refund_line) if x}


@dataclass
class SoldLine:
    """A Daily book line that holds commission departments' sales."""
    sellers: list[Seller]
    # In: its figure is what was sold, whatever sign a department is
    # put on it with. Out: a department taken off it was sold.
    way: int = 1
    # The lines beside it (``Seller.beside``) → what a plus figure on
    # them does to the sale.
    back_sign: dict[str, int] = field(default_factory=dict)
    # The same → lines with no commission that give back on them too.
    others: dict[str, set[str]] = field(default_factory=dict)
    # The departments' names, by estimate.
    names: dict[str, set[str]] = field(default_factory=dict)
    # Places departments had on it before (``until`` is their last day).
    past: list[Seller] = field(default_factory=list)

    @property
    def everyone(self) -> list[Seller]:
        return [*self.sellers, *self.past]

    def on(self, day: date | None) -> list[Seller]:
        """Who was on the line that day; before everybody the first
        ones, in a gap the last who left."""
        if day is None:
            return self.sellers
        there = [
            s for s in self.everyone
            if (s.since is None or s.since <= day)
            and (s.until is None or day <= s.until)
        ]
        if there or not self.everyone:
            return there
        gone = [s.until for s in self.everyone if s.until and s.until < day]
        if gone:
            return [s for s in self.everyone if s.until == max(gone)]
        first = min(s.since for s in self.everyone if s.since)
        return [s for s in self.everyone if s.since == first]

    @property
    def needs_register(self) -> bool:
        return (
            len({(s.rate, s.key) for s in self.sellers}) > 1
            or bool(self.past) or any(s.beside for s in self.sellers)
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
    from api.Modules.StoreBook.Models import DepartmentPastLine, line_key
    from api.Modules.StoreBook.Services.accounts import (
        arrival, target_columns, targets_for,
    )
    from api.Modules.StoreBook.Services.lines import off_lines
    from api.Modules.StoreBook.Services.type_lines import type_lines

    rows = db.query(Department).filter_by(
        store_id=store_id,
    ).order_by(Department.id).all()
    was_there = db.query(DepartmentPastLine).filter_by(
        store_id=store_id,
    ).order_by(DepartmentPastLine.until, DepartmentPastLine.id).all()
    if not any(d.commission_rate for d in rows) and not any(
        r.commission_rate for r in was_there
    ):
        return {}
    types = list_types(db)
    keeps = {str(t.key) for t in types if takes_commission(t)}
    pays_out = {str(t.key) for t in types if t.book_side == "out"}
    codes = pos_codes_by_department(db, store_id)
    columns = target_columns(db, store_id)
    targets = targets_for(db, store_id, rows)
    off = off_lines(db, store_id)
    by_id = {int(d.id): d for d in rows}
    left = {int(r.department_id): r for r in was_there}     # its last one

    def estimate(kind: str) -> str:
        return LOTTERY_ESTIMATE if kind in LOTTERY_TYPES else OTHER_ESTIMATE

    def on(line: Any) -> str | None:
        """A line that is switched off holds nothing: what was given
        back stays in the sales (StoreBook ``register_day``)."""
        return str(line) if line and str(line) not in off else None

    def line_of(held: Sellers, key: str, effect: int) -> SoldLine:
        return held.setdefault(key, SoldLine(
            sellers=[], way=effect if columns.get(key) == "tenders" else 1,
        ))

    # A department deleted before its place was written down speaks for
    # its line only when no other one is on it.
    active: Sellers = {}
    deleted: Sellers = {}
    apart: dict[str, set[str]] = defaultdict(set)
    rates: dict[tuple[str, bool], list[float]] = defaultdict(list)
    for dept in rows:
        dept_id = int(dept.id)
        target = targets[dept_id]
        kind = str(dept.department_type)
        rate = dept.commission_rate if kind in keeps else None
        if rate:
            rates[(kind, bool(dept.is_active))].append(float(rate))
        if dept.is_active:
            for line in (on(target.discount_line), on(target.refund_line)):
                if line is not None:
                    apart[line].add(target.line)
        if not target.is_line or dept_id in left and not dept.is_active:
            continue
        if target.line in sales_lines:
            continue
        on_line = line_of(
            active if dept.is_active else deleted, target.line, target.effect,
        )
        on_line.sellers.append(Seller(
            codes=tuple(codes.get(dept_id, [])),
            rate=Decimal(str(rate or 0)), key=estimate(kind),
            effect=target.effect,
            discount_line=on(target.discount_line),
            refund_line=on(target.refund_line), kind=kind,
            paid_out=kind in pays_out or bool(dept.is_negative_sales),
            since=arrival(dept, left.get(dept_id)) if dept.is_active else None,
        ))
        on_line.names.setdefault(estimate(kind), set()).add(str(dept.name or ""))
    out: Sellers = {**deleted, **active}
    for row in was_there:
        if row.line in sales_lines:
            continue
        kind = str(row.department_type)
        now = by_id.get(int(row.department_id))
        # A new percent is a department's for all its days.
        rate = now.commission_rate if (
            now is not None and now.is_active and now.department_type == kind
        ) else row.commission_rate
        effect = int(row.effect or 1)
        on_line = line_of(out, str(row.line), effect)
        on_line.past.append(Seller(
            codes=tuple(x for x in str(row.pos_codes or "").split(",") if x),
            rate=Decimal(str((rate if kind in keeps else 0) or 0)),
            key=estimate(kind), effect=effect,
            discount_line=on(row.discount_line),
            refund_line=on(row.refund_line), kind=kind,
            paid_out=kind in pays_out, since=cast("date | None", row.since),
            until=cast(date, row.until),
        ))
        on_line.names.setdefault(estimate(kind), set()).add(str(row.name or ""))
    # A type's own line whose departments were all put on another one
    # still holds the days before that: they keep their commission.
    for kind, own in type_lines(db, store_id).items():
        key = line_key(int(own.id))
        was = rates[(kind, True)] or rates[(kind, False)]
        if was and key not in out and key not in sales_lines:
            out[key] = SoldLine(sellers=[Seller(
                codes=(), rate=Decimal(str(min(was))), key=estimate(kind),
                kind=kind,
            )], names={estimate(kind): {str(own.name or "")}})
    out = {
        line: on_it for line, on_it in out.items()
        if any(s.rate for s in on_it.everyone)
    }
    for on_it in out.values():
        for line in set[str]().union(*(s.beside for s in on_it.everyone)):
            # Given back is a plus figure in Out, a minus one in In.
            on_it.back_sign[line] = -1 if columns.get(line) == "tenders" else 1
            on_it.others[line] = apart[line] - set(out)
    return out


# ── The store's own commission figures ─────────────────────────

_COMMISSION = re.compile(r"commis|comisi", re.I)
_LOTTERY = re.compile(r"lott|loter|scratch|raspad", re.I)
# "Lottery" is all of it; "Lotto" or "Scratch" may be one department.
_ANY_LOTTERY = re.compile(r"lottery|loter", re.I)
# In too many names to tell two departments apart.
_WEAK = {"card", "sale", "sold", "fee", "money", "tarjeta", "venta"}


def is_lottery_commission(name: str) -> bool:
    """A name a person gives the lottery's commission."""
    return bool(_COMMISSION.search(name) and _LOTTERY.search(name))


def _words(text: str) -> set[str]:
    return {
        w.rstrip("s") for w in re.findall(r"[^\W\d_]{3,}", text.lower())
        if not _COMMISSION.search(w)
    }


def pairs_in(lines: Sellers, key: str | None = None) -> set[Pair]:
    """Every line that earns an estimate (of ``key``)."""
    return {
        (line, s.key) for line, x in lines.items() for s in x.everyone
        if s.rate and key in (None, s.key)
    }


def named(text: str, lines: Sellers) -> set[Pair]:
    """The estimates a figure called ``text`` is the real one of:
    "Lottery commission" all the lottery's, "Phone card commission" the
    line phone cards are on, and "Commission" the only one there is."""
    if not _COMMISSION.search(text):
        return set()
    lottery = bool(_LOTTERY.search(text))
    among = pairs_in(lines, LOTTERY_ESTIMATE if lottery else None)
    if _ANY_LOTTERY.search(text):
        return among
    said = _words(text)
    if not said:
        keys = {key for _line, key in among}
        return among if len(keys) == 1 else set()
    said = said - _WEAK or said
    found = {
        (line, key) for line, key in among
        if any(said & _words(n) for n in lines[line].names.get(key, ()))
    }
    return found or (among if lottery else set())


def own_lines(chart: Any, plan: Any, lines: Sellers) -> dict[str, set[Pair]]:
    """The Daily book lines that already hold a commission as income:
    line key → the estimates it stands for. One worked out from the
    percent (``COMMISSION(type)``) or from a line the sales are on, or
    one a person types and calls a commission ("Lottery commission").

    The lottery's own ones join ``plan.commission``: its receipt, a
    typed statement and the bank's payment are the same money."""
    from api.Modules.Lottery.Services.day_sheet import LOTTERY_TYPES
    from api.Modules.StoreBook.Services.formulas import codes_in, types_in
    earned = {
        key for key, (group, _sign) in plan.counted.items() if group == "sales"
    }
    pairs = pairs_in(lines)
    # code → the estimates its figure is made of.
    made: dict[str, set[Pair]] = {
        a.code: {p for p in pairs if p[0] == a.key} for a in chart.accounts
    }
    out: dict[str, set[Pair]] = {}
    for account in chart.order:
        kinds = types_in(account.tree)
        found = {
            (line, s.key) for line, x in lines.items() for s in x.everyone
            if s.rate and s.kind in kinds
        }.union(*(made.get(code, set()) for code in codes_in(account.tree)))
        if not found and kinds & set(LOTTERY_TYPES):
            found = {p for p in pairs if p[1] == LOTTERY_ESTIMATE}
        made[account.code] = found
        if account.key in earned and found:
            out[account.key] = found
            if {key for _line, key in found} == {LOTTERY_ESTIMATE}:
                plan.commission.add(account.key)
    for account in chart.accounts:
        if account.source != "entry" or account.key not in earned:
            continue
        # A line departments are on holds their sales, whatever its name.
        if account.key in lines:
            continue
        if is_lottery_commission(account.name):
            plan.commission.add(account.key)
        if said := named(account.name, lines):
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
    given_back: int = 0, day: date | None = None, *, back_known: bool = False,
) -> dict[str, int]:
    """What the store keeps of one line's day, by estimate. ``cents``:
    the line's figure; ``sold``: the register's day, None when it sent
    none; ``given_back``: what the lines beside it take off the sale
    (``back_known``: of this line alone, so a person's figure on them
    stands over the register's). Where several could have been on the
    line that day, the register's figures say who it is made of."""
    there = line.on(day)
    past = [s for s in line.past if day is None or day <= (s.until or day)]
    crews = [there, line.sellers, [*line.sellers, *past], past]
    for crew in crews if sold else ():
        exact, parts, back = _by_seller(line, crew, sold)
        if any(parts) and sum(parts) == cents:
            # What the register sent.
            if back_known and crew is there:
                _correct_back(exact, crew, given_back - back)
            return _rounded(exact)
    if not there:
        return {}
    exact, parts, back = _by_seller(line, there, sold)
    earners = [s for s in there if not s.paid_out] or there
    if sold and cents and any(parts):
        if all(part >= 0 for part in parts):
            # A person corrected the line: the same share of their figure.
            exact = {
                key: amount * cents / sum(parts) for key, amount in exact.items()
            }
        # Prizes came off it: the tickets are what the register sold.
        _correct_back(exact, there, given_back - back if back_known else 0)
        return _rounded(exact)
    kept = Decimal(cents * line.way + given_back) * min(s.rate for s in earners)
    if len(earners) < len(there):
        kept = max(kept, Decimal(0))        # more prizes than tickets
    return _rounded({earners[0].key: kept})


def _correct_back(
    exact: dict[str, Decimal], crew: list[Seller], more: int,
) -> None:
    """A person put the line of what was given back right: ``more`` than
    the register said, at the lowest percent it can be of."""
    gives = [s for s in crew if s.beside]
    if more and gives:
        low = min(gives, key=lambda s: s.rate)
        exact[low.key] = exact.get(low.key, Decimal(0)) + more * low.rate


def _rounded(amounts: dict[str, Decimal]) -> dict[str, int]:
    return {key: got for key, amount in amounts.items() if (got := _cents(amount))}


def _by_seller(
    line: SoldLine, sellers: list[Seller], sold: dict[str, Sale] | None,
) -> tuple[dict[str, Decimal], list[int], int]:
    """What the store keeps of each seller's day, by estimate, what each
    put on the line, and what the lines beside it took off."""
    exact: dict[str, Decimal] = defaultdict(Decimal)
    parts: list[int] = []
    back = 0
    for seller in sellers:
        sales = [(sold or {}).get(code, Sale()) for code in seller.codes]
        net = sum(x.net for x in sales)
        apart = (
            sum(x.discount for x in sales) if seller.discount_line else 0
        ) + (sum(x.refund for x in sales) if seller.refund_line else 0)
        parts.append(seller.effect * (net - apart))
        back += seller.effect * line.way * apart
        exact[seller.key] += Decimal(net * seller.effect * line.way) * seller.rate
    return exact, parts, back


@dataclass
class Real:
    """Where an estimate's real figure is known."""
    # Days with a lottery receipt.
    days: set[date]
    # A line's estimate → its months.
    months: dict[Pair, set[tuple[int, int]]]

    def has(self, line: str, key: str, day: date) -> bool:
        return (day.year, day.month) in self.months.get((line, key), set()) or (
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
        beside = {
            line: set[str]().union(*(s.beside for s in on_it.on(day)))
            for line, on_it in lines.items()
        }
        for line, on_it in lines.items():
            back, back_known = _given_back(line, lines, beside, figures)
            for key, cents in day_commissions(
                on_it, figures.get(line, 0),
                sold.get(day) if on_it.needs_register else None,
                back, day, back_known=back_known,
            ).items():
                replaced = real.has(line, key, day)
                (left if replaced else counted)[key] += cents
                if key == LOTTERY_ESTIMATE:
                    was = out.lottery_days.get(day, (0, 0))
                    out.lottery_days[day] = (
                        was[0] + cents, was[1] + (cents if replaced else 0),
                    )
    for key in (LOTTERY_ESTIMATE, OTHER_ESTIMATE):
        if counted[key]:
            out.other_income.append(Line(
                key=key, name="", amount_cents=counted[key], source="estimate",
            ))
        if left[key]:
            out.left_out.append(LeftOut(
                key=key, name="", amount_cents=left[key], reason=REAL_FIGURE,
            ))


def _given_back(
    line: str, lines: Sellers, beside: dict[str, set[str]],
    figures: dict[str, int],
) -> tuple[int, bool]:
    """What the lines beside ``line`` that day take off its sale: its
    share, by the day's sales, of one that other lines give back on too.
    And whether that is all its own, so it can be held against what the
    register gave back."""
    total, own = 0, bool(beside[line])
    for key in beside[line]:
        mains = {
            other for other, keys in beside.items() if key in keys
        } | lines[line].others.get(key, set())
        cents = figures.get(key, 0) * lines[line].back_sign[key]
        if len(mains) > 1:
            sales = {main: abs(_sales_of(main, figures)) for main in mains}
            cents = _cents(
                Decimal(cents) * sales[line] / (sum(sales.values()) or 1),
            )
        own = own and len(mains) == 1 and key in figures
        total += cents
    return total, own


def _sales_of(main: str, figures: dict[str, int]) -> int:
    """A line's sales; the tax report's two for a department left on
    them."""
    if main == "merchandise":
        return figures.get("taxable_sales", 0) + figures.get("non_taxable_sales", 0)
    return figures.get(main, 0)


__all__ = [
    "LOTTERY_ESTIMATE", "OTHER_ESTIMATE", "REAL_FIGURE", "Real", "Sale",
    "Seller", "Sellers", "SoldLine", "add_estimates", "commission_lines",
    "day_commissions", "is_lottery_commission", "named", "own_lines",
    "pairs_in",
]
