"""RetailPL — what a vendor's invoice counts as.

**Every invoice is on the statement once** (owner, 2026-12-29):

* Paid any other way, or not yet: from its first Verify, on its invoice
  date. What a person marked "For store use" (bags, cleaning) is an
  expense, everything else on it the cost of the goods.
* Paid from the register's cash: on the day it was paid, verified or
  not, inside the Daily book's Cash Purchases. The same split comes off
  that line, never on top of it.

What Cash Purchases comes to on a day is ``cash_days``' to say. A locked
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
    day: date
    from_register: bool
    goods: int
    own: int


def _papers(
    db: Session, store_id: int, start: date, end: date,
) -> list[_Paper]:
    """The invoices that count on these days."""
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
    day = case(
        (Inv.paid_from_register.is_(True),
         func.coalesce(Inv.paid_on, Inv.invoice_date)),
        else_=Inv.invoice_date,
    )
    return [
        _Paper(
            day=on, from_register=bool(from_register),
            goods=int(total or 0) - int(used or 0), own=int(used or 0),
        )
        for on, from_register, total, used in db.query(
            day, Inv.paid_from_register, Inv.total_cents, own.c.cents,
        ).outerjoin(own, own.c.invoice_id == Inv.id).filter(
            Inv.store_id == store_id, day >= start, day <= end,
            Inv.paid_from_register.is_(True) | Inv.verified_at.isnot(None),
        )
    ]


def _used_of(bought: CashDay | None, them: list[_Paper]) -> int:
    """What of a day's Cash Purchases the store used itself. A day that
    comes to its invoices or more holds the whole of each. Of a day that
    comes to less, the goods are first: a person who typed only the goods
    has the bags somewhere else."""
    # None: saved while this page was read, so not here yet.
    if bought is None or bought.off:
        return 0
    goods, own = sum(x.goods for x in them), sum(x.own for x in them)
    if bought.counts >= goods + own:
        return own
    return max(bought.counts - goods, min(own, 0))


def add_invoices(
    db: Session, store_id: int, out: RetailPL, cash: dict[date, CashDay],
) -> None:
    """Retail → Purchases on the statement. ``cash``: the days' Cash
    Purchases; their line is on it already (``book.add_book``) and gives
    up what the store used itself."""
    goods: list[int] = []
    own: list[int] = []
    drawer: dict[date, list[_Paper]] = defaultdict(list)
    for paper in _papers(db, store_id, out.d_from, out.d_to):
        if paper.from_register:
            drawer[paper.day].append(paper)
            continue
        goods.append(paper.goods)
        own.append(paper.own)
    papers = len([cents for cents in own if cents])
    used = 0
    for day, them in drawer.items():
        if part := _used_of(cash.get(day), them):
            used += part
            papers += len([x for x in them if x.own])
    _name_the_others(db, store_id, out)
    if sum(goods):
        out.cost.append(Line(
            key=INVOICES, name="", amount_cents=sum(goods), source="invoices",
            count=len([cents for cents in goods if cents]),
        ))
    if sum(own) + used:
        out.expenses.append(Line(
            key=STORE_USE, name="", amount_cents=sum(own) + used,
            source="invoices", count=papers,
        ))
    for book in [x for x in out.cost if x.key == CASH]:
        book.amount_cents -= used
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


__all__ = ["CASH", "INVOICES", "STORE_USE", "add_invoices"]
