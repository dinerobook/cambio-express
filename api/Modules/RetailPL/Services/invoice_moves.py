"""RetailPL — a figure a person changed, and the invoices that were in it.

A person says what a line comes to for a month. That figure stays,
whatever arrives later. One thing takes money off it: **money that was
in it and counts on another line now** (the invoice was paid from the
register after all, a line of it is for store use, it is another
month's). It must not stay in the figure too.

So the figure keeps what stood on its line when it was given
(``Then``), and is compared with what stands there now:

* "Vendor invoices" and "For store use" are made of invoices: of each,
  what the line lost, as far as other lines got it. A corrected or
  deleted one leaves the figure as it was said.
* "Cash purchases" is made of days, not of invoices: what the register
  rang and what a person typed are in it too, with or without a paper.
  A day that comes to as much as before has lost nothing, whichever
  invoice left it; and a day whose money turns out to be bags has, also
  when the paper came later.

Nothing here asks when something was saved.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.Modules.RetailPL.Services.invoices import (
    CASH, INVOICES, STORE_USE, Stand, counted_on, stands,
)
from api.Modules.StoreBook.Services.cash_purchases import CashDay, cash_days

# The lines an invoice's money may be on, and their part of the statement.
SECTION = {INVOICES: "cost", CASH: "cost", STORE_USE: "expenses"}

# What stood on the line, as JSON. Of INVOICES and STORE_USE:
#   {"papers": {id: [cents on the line, cents on all lines]}}
# Of CASH:
#   {"papers": {id: [day, goods, store use]}, "days": {day: cents}}
Then = dict[str, dict[str, Any]]


class Now:
    """Where the invoices stand now, over the days asked for."""

    def __init__(
        self, db: Session, store_id: int, start: date, end: date,
    ) -> None:
        self.cash: dict[date, CashDay] = cash_days(db, store_id, start, end)
        self.papers = {
            x.id: x for x in stands(db, store_id, start, end, self.cash)
        }
        self.own_on: dict[date, int] = {}
        for x in self.papers.values():
            if x.line == CASH:
                self.own_on[x.day] = self.own_on.get(x.day, 0) + x.own

    def day(self, day: date) -> int:
        """What one day has on Cash purchases."""
        bought = self.cash.get(day)
        return bought.counts - self.own_on.get(day, 0) if bought else 0


def held_then(
    db: Session, store_id: int, key: str, start: date, end: date,
) -> Then | None:
    """What stands on the line ``key`` now: written down with the figure
    a person gives it. None for a line no invoice is ever on."""
    if key not in SECTION:
        return None
    now = Now(db, store_id, start, end)
    if key == CASH:
        return {
            "papers": {
                str(x.id): [x.day.isoformat(), x.goods, x.own]
                for x in now.papers.values() if x.line == CASH
            },
            "days": {
                day.isoformat(): cents for day in now.cash
                if (cents := now.day(day))
            },
        }
    return {"papers": {
        str(x.id): [cents, x.total] for x in now.papers.values()
        if (cents := _on(x, key, start, end))
    }}


def now_for(
    db: Session, store_id: int, rows: list[tuple[date, date, Then]],
) -> Now | None:
    """Where things stand now for these figures (the first and last day
    of the month, and what each held)."""
    from api.Modules.Catalog.Models import PurchaseInvoice as Inv
    if not rows:
        return None
    first, last = db.query(
        func.min(counted_on(Inv)), func.max(counted_on(Inv)),
    ).filter(Inv.store_id == store_id, Inv.id.in_({
        int(number) for _a, _b, then in rows for number in then["papers"]
    })).one()
    return Now(
        db, store_id,
        min([start for start, _end, _then in rows] + ([first] if first else [])),
        max([end for _start, end, _then in rows] + ([last] if last else [])),
    )


def left_since(
    then: Then, now: Now, key: str, start: date, end: date,
) -> int:
    """The money of a figure that counts on another line since."""
    if key == CASH:
        return _left_the_days(then, now, start, end)
    gone = 0
    for number, (here, total) in then["papers"].items():
        found = now.papers.get(int(number))
        here_now = _on(found, key, start, end) if found else 0
        total_now = found.total if found else 0
        gone += _both(
            here, here - here_now, (total_now - here_now) - (total - here))
    return gone


def _on(x: Stand, key: str, start: date, end: date) -> int:
    """What one invoice has on a line, on these days."""
    if not start <= x.day <= end:
        return 0
    if key == STORE_USE:
        return x.own
    return x.goods if x.line == key else 0


def _left_the_days(then: Then, now: Now, start: date, end: date) -> int:
    """Cash purchases, day by day: what the day lost, as far as other
    lines have its invoices' money now."""
    took: dict[str, int] = {}
    for number, (day, goods, own) in then["papers"].items():
        found = now.papers.get(int(number))
        if found is None:
            continue
        # On another day of the month it is on the line still.
        on_it = found.line == CASH and start <= found.day <= end
        got = (found.own if on_it else found.total) - own
        took[day] = took.get(day, 0) + _both(goods, got)
    for x in now.papers.values():
        if x.line == CASH and str(x.id) not in then["papers"]:
            day = x.day.isoformat()
            took[day] = took.get(day, 0) + x.own
    return sum(
        _both(cents, cents - now.day(date.fromisoformat(day)),
              took.get(day, 0))
        for day, cents in then["days"].items()
    )


def _both(*amounts: int) -> int:
    """The part they all have: what was there, what is gone of it, what
    another line got. Nothing when they do not point the same way."""
    if min(amounts) > 0:
        return min(amounts)
    if max(amounts) < 0:
        return max(amounts)
    return 0


__all__ = ["SECTION", "Now", "Then", "held_then", "left_since", "now_for"]
