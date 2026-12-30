"""RetailPL — what a vendor's invoice counts as.

**Every invoice is on the statement once** (owner, 2026-12-29), and one
function says where: ``stands``. Everything else here adds up what it
says.

* Paid any other way, or not yet: from its first Verify, on its invoice
  date. What a person marked "For store use" (bags, cleaning) is an
  expense, everything else on it the cost of the goods.
* Paid from the register's cash: on the day it was paid, verified or
  not, inside the Daily book's Cash purchases. The same split comes off
  that line, never on top of it.

What Cash purchases comes to on a day is ``cash_days``' to say. A locked
day cannot take an invoice that came later; the statement still counts
it, or the money would be nowhere (or twice, when it left the day).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL
from api.Modules.StoreBook.Services.cash_purchases import (
    LINE as CASH, CashDay,
)

INVOICES = "invoices"
STORE_USE = "store_use"


@dataclass(frozen=True)
class _Paper:
    """One invoice: the day it counts on and what it is made of."""
    id: int
    day: date
    from_register: bool
    goods: int
    own: int


@dataclass(frozen=True)
class Stand:
    """Where one invoice counts: its goods on ``line`` (INVOICES or
    CASH), what the store uses itself on STORE_USE."""
    id: int
    day: date
    line: str
    goods: int
    own: int

    @property
    def total(self) -> int:
        return self.goods + self.own


def counted_on(invoice: Any) -> Any:
    """The day an invoice counts on."""
    return case(
        (invoice.paid_from_register.is_(True),
         func.coalesce(invoice.paid_on, invoice.invoice_date)),
        else_=invoice.invoice_date,
    )


def _papers(
    db: Session, store_id: int, start: date, end: date,
) -> list[_Paper]:
    """The invoices that count on these days, the oldest first."""
    from api.Modules.Catalog.Models import (
        PurchaseInvoice as Inv, PurchaseInvoiceLine as InvLine,
    )
    own = (
        db.query(InvLine.invoice_id, func.sum(case(
            (InvLine.is_return.is_(True), -InvLine.line_total_cents),
            else_=InvLine.line_total_cents,
        )).label("cents"))
        .filter(InvLine.store_id == store_id, InvLine.store_use.is_(True))
        .group_by(InvLine.invoice_id).subquery()
    )
    day = counted_on(Inv)
    return [
        _Paper(
            id=int(number), day=on, from_register=bool(from_register),
            goods=int(total or 0) - int(used or 0), own=int(used or 0),
        )
        for number, on, from_register, total, used in db.query(
            Inv.id, day, Inv.paid_from_register, Inv.total_cents, own.c.cents,
        ).outerjoin(own, own.c.invoice_id == Inv.id).filter(
            Inv.store_id == store_id, day >= start, day <= end,
            Inv.paid_from_register.is_(True) | Inv.verified_at.isnot(None),
        ).order_by(Inv.id)
    ]


def _between(cents: int, whole: int) -> int:
    """``cents``, held between nothing and ``whole``."""
    return min(max(cents, min(whole, 0)), max(whole, 0))


def _shares(wholes: list[int], part: int) -> list[int]:
    """``part`` of what the papers of a day come to, to each paper: all
    of its own when all of it counts, else the oldest first."""
    if part == sum(wholes):
        return wholes
    out, so_far, given = [], 0, 0
    for whole in wholes:
        so_far += whole
        now = _between(so_far, part)
        out.append(now - given)
        given = now
    return out


def stands(
    db: Session, store_id: int, start: date, end: date,
    cash: dict[date, CashDay],
) -> list[Stand]:
    """Where every invoice of these days counts. A day whose Cash
    purchases (``cash``) come to its invoices or more holds the whole of
    each. Of a day that comes to less, the goods are first: a person who
    typed only the goods has the bags somewhere else."""
    out: list[Stand] = []
    drawer: dict[date, list[_Paper]] = defaultdict(list)
    for paper in _papers(db, store_id, start, end):
        if paper.from_register:
            drawer[paper.day].append(paper)
            continue
        out.append(Stand(
            paper.id, paper.day, INVOICES, paper.goods, paper.own))
    for day, them in drawer.items():
        bought = cash.get(day)
        # None: saved while this page was read, so not here yet.
        if bought is None or bought.off:
            continue
        goods, own = [p.goods for p in them], [p.own for p in them]
        goods_part, own_part = sum(goods), sum(own)
        if bought.counts < goods_part + own_part:
            own_part = _between(bought.counts - goods_part, own_part)
            goods_part = _between(bought.counts - own_part, goods_part)
        out += [
            Stand(paper.id, day, CASH, a, b)
            for paper, a, b in zip(
                them, _shares(goods, goods_part), _shares(own, own_part),
            )
        ]
    return out


def add_invoices(
    db: Session, store_id: int, out: RetailPL, cash: dict[date, CashDay],
) -> None:
    """Retail → Purchases on the statement. ``cash``: the days' Cash
    purchases; their line is on it already (``book.add_book``) and gives
    up what the store used itself."""
    them = stands(db, store_id, out.d_from, out.d_to, cash)
    _name_the_others(db, store_id, out)

    def line(key: str, amounts: list[int]) -> Line:
        found = [cents for cents in amounts if cents]
        return Line(
            key=key, name="", amount_cents=sum(found), source="invoices",
            count=len(found),
        )

    goods = line(INVOICES, [x.goods for x in them if x.line == INVOICES])
    own = line(STORE_USE, [x.own for x in them])
    if goods.amount_cents:
        out.cost.append(goods)
    if own.amount_cents:
        out.expenses.append(own)
    for book in [x for x in out.cost if x.key == CASH]:
        book.amount_cents -= sum(x.own for x in them if x.line == CASH)
        if not book.amount_cents:
            out.cost.remove(book)


def _name_the_others(db: Session, store_id: int, out: RetailPL) -> None:
    """The invoices dated on these days that are not on the "Vendor
    invoices" line, and why."""
    from api.Modules.Catalog.Models import PurchaseInvoice as Inv
    why = case(
        (Inv.paid_from_register.is_(True), "paid_from_register"),
        else_="to_verify",
    )
    out.left_out += [
        LeftOut(key=INVOICES, name="", amount_cents=int(cents), reason=reason)
        for reason, cents in (
            db.query(why, func.sum(Inv.total_cents)).filter(
                Inv.store_id == store_id,
                Inv.invoice_date >= out.d_from, Inv.invoice_date <= out.d_to,
                Inv.paid_from_register.is_(True) | Inv.verified_at.is_(None),
            ).group_by(why).order_by(why)
        ) if cents
    ]


__all__ = [
    "CASH", "INVOICES", "STORE_USE", "Stand", "add_invoices", "counted_on",
    "stands",
]
