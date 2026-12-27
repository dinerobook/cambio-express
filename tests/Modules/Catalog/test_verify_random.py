"""Purchases against a hand count: random stores through the real
services, checked after every step.

``Paper`` is what a person would keep on paper: which goods came, which
invoices were compared with the paper, what was counted and what was
typed. It shares no code with the app. ``VERIFY_SEEDS`` runs more
stores (``VERIFY_SEEDS=200-400``).
"""
from __future__ import annotations

import os
import random
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests._app import db, db_session

TEXAS = ZoneInfo("America/Chicago")
# Singles in one of each item: 1 is a single, 2 its carton, 3 alone.
HOLDS = {1: 1, 2: 10, 3: 1}
SHELF = {1: 1, 2: 1, 3: 3}


def _seeds() -> range:
    first, _, last = os.environ.get("VERIFY_SEEDS", "0-25").partition("-")
    return range(int(first), int(last))


class Clock:
    """The computer's clock, which the test moves."""

    def __init__(self) -> None:
        self.now = datetime(2026, 11, 28, 16)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now

    @property
    def today(self) -> date:
        utc = self.now.replace(tzinfo=ZoneInfo("UTC"))
        return utc.astimezone(TEXAS).date()


@dataclass
class Bill:
    id: int
    day: date
    vendor: int
    lines: list[dict]
    tax: int = 0
    total_typed: int | None = None
    paid: str = ""                      # "", cash, register, check
    verified: bool = False
    first: datetime | None = None       # when it first counted
    first_day: date | None = None
    # Item → when the person said its goods came after the count (None:
    # they were on the shelf). An item not here was never asked about.
    said: dict[int, datetime | None] = field(default_factory=dict)

    @property
    def newness(self) -> tuple[date, date, int]:
        return min(self.day, self.first_day), self.day, self.id

    @property
    def cents(self) -> int:
        if self.total_typed is not None:
            return self.total_typed
        return self.tax + sum(
            -x["cents"] if x["back"] else x["cents"] for x in self.lines)

    def came(self, shelf: int) -> int:
        return sum(
            (-1 if x["back"] else 1) * x["n"] * x["case"] * HOLDS[x["item"]]
            for x in self.lines if SHELF[x["item"]] == shelf
        )


class Paper:
    """The hand count."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.bills: dict[int, Bill] = {}
        self.counts: dict[int, tuple[int, date, datetime]] = {}
        # Shelf → every cost typed of one single, and when.
        self.typed: dict[int, list[tuple[float, date, datetime]]] = {}
        # Item → the case typed (holds, price, discount), and when.
        self.case: dict[int, tuple[tuple, datetime]] = {}

    def on_hand(self, shelf: int) -> int | None:
        if shelf not in self.counts:
            return None
        left, counted_on, counted_at = self.counts[shelf]
        for bill in self.bills.values():
            if not bill.verified or bill.day > self.clock.today:
                continue
            came = [v for i, v in bill.said.items() if SHELF[i] == shelf]
            after = came and came[0] is not None and came[0] >= counted_at
            if bill.day > counted_on or (bill.day == counted_on and after):
                left += bill.came(shelf)
        return left

    def cost(self, item: int, day: date) -> set[int]:
        """What it cost on a day: the newest invoice's by then, unless a
        person had typed one since that was verified. One dated ahead
        brought its goods the day it was verified. One typed in late
        costs from its own date, but takes over from a cost typed after
        that date only on the day it was verified."""
        shelf, best = SHELF[item], None
        for bill in self.bills.values():
            got = [x for x in bill.lines
                   if SHELF[x["item"]] == shelf and not x["back"]]
            cents = sum(x["cents"] for x in got)
            units = sum(x["n"] * x["case"] * HOLDS[x["item"]] for x in got)
            if bill.verified and cents > 0 and bill.newness[0] <= day and (
                best is None or bill.newness > best[0].newness
            ):
                best = (bill, cents, units)
        typed = next((
            one for one in reversed(self.typed.get(shelf, [])) if one[1] <= day
        ), None)
        if best is not None and (typed is None or best[0].newness[0] > typed[1] or (
            best[0].first > typed[2]
            and (best[0].first_day <= day or best[0].newness[0] == typed[1])
        )):
            return {int(best[1] * HOLDS[item] / best[2] + 0.5)}
        if typed is None:
            return {0}
        # Typed on the carton, the single's is rounded, or the other way.
        exact = typed[0] * HOLDS[item]
        return {int(exact), int(exact) + 1}

    def case_is(self, item: int) -> tuple[int | None, int | None, int | None]:
        """What a case of it holds, its price and the discount: as on the
        newest invoice that has one, unless typed since that was first
        verified."""
        typed, at = self.case.get(item, ((None, None, None), None))
        for bill in sorted(self.bills.values(), reverse=True, key=lambda b: (
            b.newness if b.verified else (date.min, date.min, 0)
        )):
            got = [x for x in bill.lines
                   if SHELF[x["item"]] == SHELF[item] and not x["back"]]
            cents = sum(x["cents"] for x in got)
            of_it = [x for x in got if x["item"] == item and x["case"] > 1 and x["each"]]
            if not bill.verified or not cents or not of_it:
                continue
            if at is not None and at > bill.first:
                break
            size, each = of_it[-1]["case"], of_it[-1]["each"]
            units = sum(x["n"] * x["case"] * HOLDS[x["item"]] for x in got)
            paid = int(cents * size * HOLDS[item] / units + 0.5)
            return size, max(paid, each), each - paid if paid < each else None
        return typed

    def goods_cost(self) -> int:
        return sum(b.cents for b in self.bills.values()
                   if b.verified and b.paid != "register")

    def waits(self) -> int:
        return sum(b.cents for b in self.bills.values()
                   if not b.verified and b.paid != "register")

    def owed(self) -> int:
        return sum(b.cents for b in self.bills.values() if not b.paid)

    # What a save does to it.
    def verify(self, bill: Bill, moved: bool, came_after: bool) -> bool:
        """Was the person asked about a count?"""
        if moved:
            bill.said = {}
        now, asked = self.clock.now, False
        known = {SHELF[i]: v for i, v in bill.said.items()}
        for item in {x["item"] for x in bill.lines}:
            shelf = SHELF[item]
            if shelf in known:
                bill.said[item] = known[shelf]
                continue
            count = self.counts.get(shelf)
            ask = count is not None and count[1] == bill.day
            asked = asked or ask
            bill.said[item] = now if ask and came_after else None
        bill.verified = True
        if bill.first is None:
            bill.first, bill.first_day = now, self.clock.today
        return asked


@pytest.fixture
def clock(monkeypatch):
    """Every ``utc_now`` the app imported, on the test's own clock."""
    import api.Core.Clock as real
    was, mine = real.utc_now, Clock()
    for module in list(sys.modules.values()):
        if (getattr(module, "__name__", "") or "").startswith("api.") and (
            getattr(module, "utc_now", None) is was
        ):
            monkeypatch.setattr(module, "utc_now", mine)
    # The store's own "today" is read off the computer's clock.
    monkeypatch.setattr(real, "local_today", lambda _zone: mine.today)
    return mine


def _setup(seed):
    from api.Modules.Catalog.Models import Vendor
    from api.Modules.Catalog.Services.items import create_item, update_item
    from api.Modules.Tenancy.Models import Store
    store = Store(name=f"R{seed}", slug=f"r{seed}", plan="basic",
                  business_type="cstore", timezone="America/Chicago")
    db.session.add(store)
    db.session.flush()
    vendors = [Vendor(store_id=store.id, name=n) for n in ("Frio", "Zeta")]
    db.session.add_all(vendors)
    items = {
        n: create_item(db.session, store.id, {
            "pos_code": f"00{n}", "name": f"Item {n}", "price": 5,
        }) for n in HOLDS
    }
    update_item(db.session, store.id, items[2].id, {
        "pack_of_item_id": items[1].id, "pack_units": HOLDS[2],
    })
    db.session.commit()
    return store.id, [v.id for v in vendors], {n: i.id for n, i in items.items()}


def _lines(dice, ids):
    """A line as the page sends it, and as the paper has it."""
    ours, paper = [], []
    for _ in range(dice.randint(0, 4)):
        n = dice.choice(list(HOLDS))
        case = dice.choice([1, 1, 6, 24])
        quantity = dice.randint(1, 9)
        cents = dice.choice([0, dice.randint(1, 5000)]) if dice.random() < .3 \
            else dice.randint(20, 5000)
        printed = dice.choice([None, quantity * cents - dice.randint(0, 9)])
        if printed is not None and printed < 0:
            printed = None
        back = dice.random() < .2
        ours.append({
            "item_id": ids[n], "quantity": quantity, "unit_cost": cents / 100,
            "line_total": printed / 100 if printed is not None else None,
            "buy_unit": "case" if case > 1 else "each",
            "units_per_case": case if case > 1 else None, "is_return": back,
        })
        paper.append({"item": n, "n": quantity, "case": case, "back": back, "each": cents,
                      "cents": printed if printed is not None else quantity * cents})
    return ours, paper


def _run(seed: int, clock: Clock, steps: int = 16) -> None:
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.errors import CountQuestion
    from api.Modules.Catalog.Services.invoice_payments import (
        owed_by_vendor, pay_invoices, unpay_invoices,
    )
    from api.Modules.Catalog.Services.invoices import (
        create_invoice, delete_invoice, update_invoice,
    )
    from api.Modules.Catalog.Services.item_costs import cost_in_force
    from api.Modules.Catalog.Services.items import update_item
    from api.Modules.Catalog.Services.stock import count_item, stock_of
    from api.Modules.RetailPL.Services import automatic_pl

    dice = random.Random(seed)
    sid, vendors, ids = _setup(seed)
    paper = Paper(clock)
    done: list[str] = []

    def save(write, **fields):
        """Save; asked about a count, answer. → (saved, asked, said)"""
        said = dice.random() < .5
        try:
            saved = write(fields)
            db.session.commit()
            return saved, False, said
        except CountQuestion:
            db.session.rollback()
            saved = write({**fields, "came_after_count": said})
            db.session.commit()
            return saved, True, said

    for step in range(steps):
        clock.now += timedelta(minutes=dice.choice([1, 30, 300, 1500]))
        do = dice.choice(["new", "new", "change", "change", "verify", "verify",
                          "undo", "delete", "count", "count", "typed", "pay"])
        bills = list(paper.bills.values())
        bill = dice.choice(bills) if bills else None
        if do == "new" or (bill is None and do not in ("count", "typed")):
            ours, theirs = _lines(dice, ids)
            day = clock.today - timedelta(days=dice.choice([0, 0, 0, 1, 2, 5, -1, -4]))
            tax = dice.choice([0, 125])
            typed = dice.choice([None, None, dice.randint(-900, 90_000)])
            paid = dice.choice(["", "", "cash", "register"])
            verify = dice.random() < .5
            vendor = dice.choice(vendors)
            saved, asked, said = save(
                lambda f: create_invoice(db.session, sid, f, created_by=None),
                vendor_id=vendor, invoice_number=str(step), invoice_date=day,
                lines=ours, tax=tax / 100, verify=verify,
                paper_total=typed / 100 if typed is not None else None,
                status="paid" if paid else "open", paid_on=day if paid else None,
                paid_how="cash" if paid else None,
                paid_from_register=paid == "register",
            )
            bill = Bill(saved.invoice.id, day, vendor, theirs, tax, typed, paid)
            paper.bills[bill.id] = bill
            if verify:
                assert paper.verify(bill, False, said) == asked, (seed, done)
        elif do == "change":
            before = (bill.day, bill.cents, bill.tax, _sorted(bill.lines))
            fields: dict = {}
            moved = False
            if dice.random() < .7:
                ours, bill_lines = _lines(dice, ids)
                fields["lines"] = ours
                bill.lines = bill_lines
                here = {x["item"] for x in bill_lines}
                bill.said = {i: v for i, v in bill.said.items() if i in here}
            if dice.random() < .3:
                day = clock.today - timedelta(days=dice.choice([0, 1, 3, -2]))
                moved = day != bill.day
                fields["invoice_date"] = bill.day = day
            if dice.random() < .3:
                bill.total_typed = dice.choice([None, dice.randint(0, 9000)])
                fields["paper_total"] = (
                    bill.total_typed / 100 if bill.total_typed is not None else None)
            verify = dice.choice([None, True])
            saved, asked, said = save(
                lambda f: update_invoice(db.session, sid, bill.id, f),
                verify=verify, **fields,
            )
            changed = before != (bill.day, bill.cents, bill.tax, _sorted(bill.lines))
            if verify and (changed or not bill.verified):
                assert paper.verify(bill, moved, said) == asked, (seed, done)
            elif changed:
                bill.verified = False
            if moved and not bill.verified:
                bill.said = {}
        elif do == "verify":
            was = bill.verified
            _saved, asked, said = save(
                lambda f: update_invoice(db.session, sid, bill.id, f), verify=True)
            if not was:
                assert paper.verify(bill, False, said) == asked, (seed, done)
        elif do == "undo":
            # Undo is offered right after Verify; pressed later, it only
            # takes the last Verify back.
            row = update_invoice(db.session, sid, bill.id, {"verify": False})
            db.session.commit()
            if bill.verified and row.invoice.first_verified_at is None:
                bill.first, bill.said = None, {}
            bill.verified = False
        elif do == "delete":
            delete_invoice(db.session, sid, bill.id)
            db.session.commit()
            del paper.bills[bill.id]
        elif do == "count":
            n, left = dice.choice(list(HOLDS)), dice.randint(0, 90)
            count_item(db.session, db.session.get(PriceBookItem, ids[n]), left,
                       by_name="Sam")
            db.session.commit()
            paper.counts[SHELF[n]] = (left, clock.today, clock.now)
        elif do == "typed":
            n, cents = dice.choice(list(HOLDS)), dice.randint(50, 900)
            costs = db.session.get(PriceBookItem, ids[n]).cost_cents
            is_now = case = paper.case_is(n)
            if dice.random() < .3:
                case = (dice.choice([12, 24]), *case[1:])
            if dice.random() < .2:
                case = (case[0], dice.choice([1200, 2600]), dice.choice([None, 200]))
            update_item(db.session, sid, ids[n], {
                "cost": cents / 100, "case_size": case[0],
                "case_cost": case[1] / 100 if case[1] is not None else None,
                "case_discount": case[2] / 100 if case[2] is not None else None,
            })
            db.session.commit()
            if case != is_now:
                paper.case[n] = (case, clock.now)
            if cents != costs:           # the same again is nothing typed
                paper.typed.setdefault(SHELF[n], []).append(
                    (cents / HOLDS[n], clock.today, clock.now))
        elif do == "pay":
            if bill.paid:
                unpay_invoices(db.session, sid, [bill.id])
                bill.paid = ""
            else:
                together = [b for b in bills if not b.paid and b.vendor == bill.vendor]
                pay_invoices(db.session, sid, [b.id for b in together], {
                    "paid_how": "check", "check_number": "9",
                    "paid_on": clock.today, "paid_from_register": False,
                })
                for b in together:
                    b.paid = "check"
            db.session.commit()
        done.append(f"{do}@{clock.now:%m-%d %H:%M}")

        db.session.expire_all()
        where = (seed, step, done)
        for n in HOLDS:
            item = db.session.get(PriceBookItem, ids[n])
            assert int(item.cost_cents or 0) in paper.cost(n, clock.today), (
                "cost", n, where)
            for back in range(8):
                day = clock.today - timedelta(days=back)
                held = cost_in_force(db.session, ids[n], day)
                assert (held.cost_cents if held else 0) in paper.cost(n, day), (
                    "cost that day", n, day, where)
            assert (
                item.case_size, item.case_cost_cents, item.case_discount_cents,
            ) == paper.case_is(n), ("case", n, where)
            stock = stock_of(db.session, sid, item)
            assert (stock and stock.on_hand) == paper.on_hand(SHELF[n]), (
                "stock", n, where)
        owed = sum(row.total_cents for row in owed_by_vendor(db.session, sid))
        assert owed == paper.owed(), ("owed", where)
        pl = automatic_pl(db.session, sid, date(2026, 1, 1), date(2027, 12, 31))
        assert pl.cost_cents == paper.goods_cost(), ("P&L", where)
        assert sum(
            x.amount_cents for x in pl.left_out if x.reason == "to_verify"
        ) == paper.waits(), ("P&L waits", where)


def _sorted(lines):
    return sorted(tuple(sorted(line.items())) for line in lines)


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_store_is_what_the_paper_says(seed, clock):
    with db_session():
        _run(seed, clock)
