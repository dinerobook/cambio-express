"""RetailPL — what a vendor's invoice counts as.

**Every invoice is on the statement once** (owner, 2026-12-29), and one
function says where: ``places``. Everything else here adds up what it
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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.shapes import LeftOut, Line, RetailPL
from api.Modules.StoreBook.Services.cash_purchases import (
    LINE as CASH, CashDay, cash_days,
)

INVOICES = "invoices"
STORE_USE = "store_use"
# The lines an invoice's money may be on.
INVOICE_LINES = (INVOICES, CASH, STORE_USE)


@dataclass(frozen=True)
class _Paper:
    """One invoice: the day it counts on and what it is made of."""
    id: int
    day: date
    from_register: bool
    goods: int
    own: int


@dataclass(frozen=True)
class Place:
    """Money of one invoice on one line of the statement."""
    invoice: int
    day: date
    line: str
    cents: int
    from_register: bool = False


def _counted_on(invoice: Any) -> Any:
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
    day = _counted_on(Inv)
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


def places(
    db: Session, store_id: int, start: date, end: date,
    cash: dict[date, CashDay] | None = None,
) -> list[Place]:
    """Where every invoice of these days counts. A day whose Cash
    purchases come to its invoices or more holds the whole of each. Of a
    day that comes to less, the goods are first: a person who typed only
    the goods has the bags somewhere else."""
    papers = _papers(db, store_id, start, end)
    out: list[Place] = []
    drawer: dict[date, list[_Paper]] = defaultdict(list)
    for paper in papers:
        if paper.from_register:
            drawer[paper.day].append(paper)
            continue
        out += [
            Place(paper.id, paper.day, INVOICES, paper.goods),
            Place(paper.id, paper.day, STORE_USE, paper.own),
        ]
    if drawer and cash is None:
        cash = cash_days(db, store_id, start, end)
    for day, them in drawer.items():
        bought = (cash or {})[day]
        if bought.off:
            continue
        goods, own = [p.goods for p in them], [p.own for p in them]
        goods_part, own_part = sum(goods), sum(own)
        if bought.counts < goods_part + own_part:
            own_part = _between(bought.counts - goods_part, own_part)
            goods_part = _between(bought.counts - own_part, goods_part)
        for paper, a, b in zip(
            them, _shares(goods, goods_part), _shares(own, own_part),
        ):
            out += [
                Place(paper.id, day, CASH, a, from_register=True),
                Place(paper.id, day, STORE_USE, b, from_register=True),
            ]
    return [place for place in out if place.cents]


def add_invoices(
    db: Session, store_id: int, out: RetailPL, cash: dict[date, CashDay],
) -> None:
    """Retail → Purchases on the statement. ``cash``: the days' Cash
    purchases; their line is on it already (``book.add_book``) and gives
    up what the store used itself."""
    there = places(db, store_id, out.d_from, out.d_to, cash)
    _name_the_others(db, store_id, out)

    def line(key: str) -> Line:
        mine = [p for p in there if p.line == key]
        return Line(
            key=key, name="", amount_cents=sum(p.cents for p in mine),
            source="invoices", count=len({p.invoice for p in mine}),
        )

    goods, own = line(INVOICES), line(STORE_USE)
    if goods.amount_cents:
        out.cost.append(goods)
    if own.amount_cents:
        out.expenses.append(own)
    for book in [x for x in out.cost if x.key == CASH]:
        book.amount_cents -= sum(
            p.cents for p in there if p.line == STORE_USE and p.from_register
        )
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


# ── A figure a person changed ──────────────────────────────────

# invoice id → [its cents on the changed line, its cents on the others]
Then = dict[str, list[int]]


def held_then(
    db: Session, store_id: int, key: str, start: date, end: date,
) -> Then | None:
    """What each invoice has on the line ``key`` now, and on the other
    lines: written down with the figure a person gives that line."""
    if key not in INVOICE_LINES:
        return None
    here: Then = {}
    for place in places(db, store_id, start, end):
        cents = here.setdefault(str(place.invoice), [0, 0])
        cents[0 if place.line == key else 1] += place.cents
    return {number: cents for number, cents in here.items() if cents[0]}


def places_of(
    db: Session, store_id: int, numbers: Iterable[str],
) -> dict[str, list[Place]]:
    """Where these invoices count now, in whatever month."""
    from api.Modules.Catalog.Models import PurchaseInvoice as Inv
    wanted = {int(n) for n in numbers}
    if not wanted:
        return {}
    first, last = db.query(
        func.min(_counted_on(Inv)), func.max(_counted_on(Inv)),
    ).filter(Inv.store_id == store_id, Inv.id.in_(wanted)).one()
    out: dict[str, list[Place]] = defaultdict(list)
    if first is not None:
        for place in places(db, store_id, first, last):
            if place.invoice in wanted:
                out[str(place.invoice)].append(place)
    return out


def left_since(
    then: Then, now: dict[str, list[Place]], key: str, start: date, end: date,
) -> int:
    """The money that was on the line when its figure was given and
    counts on another line now, invoice by invoice. A corrected or
    deleted invoice is on no other line, so it takes nothing off; one
    that came later was never in the figure."""
    gone = 0
    for number, (here_then, others_then) in then.items():
        found = now.get(number, [])
        here = sum(
            p.cents for p in found if p.line == key and start <= p.day <= end
        )
        others = sum(p.cents for p in found) - here
        sign = -1 if here_then < 0 else 1
        gone += sign * max(min(
            sign * (here_then - here), sign * (others - others_then),
        ), 0)
    return gone


__all__ = [
    "INVOICES", "INVOICE_LINES", "STORE_USE", "Place", "add_invoices",
    "held_then", "left_since", "places", "places_of",
]
