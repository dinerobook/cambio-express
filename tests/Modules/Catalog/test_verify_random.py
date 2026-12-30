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
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event

from tests._app import db, db_session
from tests.Modules.Catalog._costs import cost_on

TEXAS = ZoneInfo("America/Chicago")
# Singles in one of each item: 1 is a single, 2 its carton, 3 alone.
HOLDS = {1: 1, 2: 10, 3: 1}
SHELF = {1: 1, 2: 1, 3: 3}
# In every other store these two are one price group.
GROUP = (1, 3)
DAYS = 9        # how far back the days are compared


def _seeds() -> range:
    first, _, last = os.environ.get("VERIFY_SEEDS", "0-25").partition("-")
    return range(int(first), int(last))


def _day(at: datetime) -> date:
    return at.replace(tzinfo=ZoneInfo("UTC")).astimezone(TEXAS).date()


class Clock:
    """The computer's clock, which the test moves."""

    def __init__(self) -> None:
        self.now = datetime(2026, 11, 28, 16)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now

    @property
    def today(self) -> date:
        return _day(self.now)


@dataclass
class Word:
    """One thing said of what an item costs."""
    since: date
    nth: int
    cents: int
    bill: int | None        # the invoice that says it; None: the store


class Said:
    """Everything said of what an item costs, in the order it was said: by
    a person from that day on, by an invoice once and from its own date
    on. A day costs what was said last of the newest day before it."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.words: dict[int, list[Word]] = {}

    def on(self, item: int, day: date) -> int:
        words = sorted(self.words.get(item, []), key=lambda w: (w.since, w.nth))
        by_then = [w for w in words if w.since <= day]
        return by_then[-1].cents if by_then else words[0].cents if words else 0

    def say(self, item: int, since: date, cents: int, bill: int | None = None) -> None:
        nth = sum(map(len, self.words.values()))
        self.words.setdefault(item, []).append(Word(since, nth, cents, bill))

    def type(self, item: int, cents: int, again: bool = False) -> None:
        """The same as it was is nothing said, but of an item that is
        added ``again``."""
        if again or cents != self.on(item, self.clock.today):
            self.say(item, self.clock.today, cents)

    def invoice(
        self, bill: int, day: date, about: set[int], family: dict[int, int],
    ) -> dict[int, bool]:
        """A paper was compared: what its goods that go in the stock now
        say of a single and its cartons. Whose cost of today it is now: a
        newer paper ``about`` the single or what is on this one was there
        or not. One of another carton, from before it was one, holds
        nobody back."""
        today, since = self.clock.today, min(day, self.clock.today)
        newer = any(w.since > since and w.bill not in (None, bill)
                    for n in about for w in self.words.get(n, []))
        leads = {}
        for item, cents in family.items():
            if not cents:
                continue
            was = self.on(item, today)
            leads[item] = not was or not newer
            later = any(w.since > since for w in self.words.get(item, []))
            self.say(item, since, cents, bill)
            if leads[item] and later:
                self.say(item, today, cents)
            if not leads[item] and not later:
                self.say(item, today, was)
        return leads

    def again(self, item: int) -> None:
        """Deleted and added again: a new one, so no invoice of before
        holds one of now back."""
        for word in self.words.get(item, []):
            word.bill = None

    def forget(self, bill: int) -> None:
        """Deleted: what it said is the store's own now."""
        for words in self.words.values():
            for word in words:
                if word.bill == bill:
                    word.bill = None

    def days(self, item: int) -> list[int]:
        """Today first."""
        return [self.on(item, self.clock.today - timedelta(days=n)) for n in range(DAYS)]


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
    put_away: set[int] = field(default_factory=set)     # items in the stock

    @property
    def cents(self) -> int:
        if self.total_typed is not None:
            return self.total_typed
        return self.tax + sum(
            -x["cents"] if x["back"] else x["cents"] for x in self.lines)

    def came(self, item: int) -> int:
        return sum(
            (-1 if x["back"] else 1) * x["n"] * x["case"] * HOLDS[item]
            for x in self.lines if x["item"] == item
        )


class Paper:
    """The hand count."""

    def __init__(self, clock: Clock, grouped: bool = False) -> None:
        self.clock = clock
        self.bills: dict[int, Bill] = {}
        # Item → what the customer pays.
        self.price = dict.fromkeys(HOLDS, 500)
        self.grouped = grouped
        # Shelf → how many are on it, and the day it was counted. Once an
        # invoice brought something, nothing it does moves this.
        self.shelf: dict[int, int] = {}
        self.counted: dict[int, date] = {}
        self.said = Said(clock)
        # Item → its case (holds, price, discount).
        self.case: dict[int, tuple] = {n: (None, None, None) for n in HOLDS}
        # Item → what it cost when somebody last looked at its price. 0:
        # its price was never one to make money at.
        self.beside = dict.fromkeys(HOLDS, 0)

    def of_one_price(self, item: int) -> tuple[int, ...]:
        return GROUP if self.grouped and item in GROUP else (item,)

    def cost(self, item: int) -> int:
        return self.said.on(item, self.clock.today)

    def to_check(self, item: int) -> bool:
        """It costs more since somebody looked: a point of its price, or
        all of it."""
        more = self.cost(item) - self.beside[item]
        return more > 0 and (self.cost(item) >= self.price[item] or (
            self.beside[item] > 0 and more * 100 >= self.price[item]))

    def first_cost(self) -> None:
        """Nobody has to look at an item for the first cost it has, if
        its price is over it."""
        for n in HOLDS:
            if not self.beside[n] and self.cost(n) < self.price[n]:
                self.beside[n] = self.cost(n)

    def type_price(self, item: int, cents: int) -> None:
        """On the item's page: whoever types it sees what all of its
        price cost."""
        for n in self.of_one_price(item):
            if cents != self.price[n]:
                self.price[n], self.beside[n] = cents, self.cost(n)

    def price_on_paper(self, item: int, cents: int, told: dict[int, int]) -> None:
        """Typed beside the cost on the paper (``told``). What only shares
        the price, or came all free, nobody looked at: did it wait, it
        waits until it makes the part of its price it made; is it
        cheaper, a loss is worth a look."""
        for n in self.of_one_price(item):
            was, waited = self.price[n], self.to_check(n)
            self.price[n] = cents
            if n in told:
                self.beside[n] = min(self.cost(n), told[n])
            elif waited and self.beside[n]:
                may = int(self.beside[n] * cents / was + 0.5)
                more = self.cost(n) - may
                if more <= 0 or (self.cost(n) < cents and more * 100 < cents):
                    self.beside[n] = self.cost(n)
            elif cents < was:
                self.beside[n] = 0 if self.cost(n) >= cents else self.cost(n)
        self.first_cost()

    def type_cost(self, item: int, cents: int) -> None:
        """A person types a cost: its carton or single costs as much for
        one."""
        for n in HOLDS:
            if SHELF[n] == SHELF[item]:
                self.said.type(n, int(cents * HOLDS[n] / HOLDS[item] + 0.5))
        self.beside[item] = self.cost(item)
        self.first_cost()

    def costs(self, bill: Bill, fresh: set[int]) -> dict[int, int]:
        """What goes in the stock now (``fresh``) says its cost. A single
        and its carton always go together, the case too. What one of each
        item on it came to."""
        told: dict[int, int] = {}
        for shelf in set(SHELF.values()):
            here = [n for n in HOLDS if SHELF[n] == shelf]
            got = [x for x in bill.lines if x["item"] in fresh
                   and SHELF[x["item"]] == shelf and not x["back"]]
            cents = sum(x["cents"] for x in got)
            units = sum(x["n"] * x["case"] * HOLDS[x["item"]] for x in got)
            if not cents or not units:
                continue
            told |= {x["item"]: int(cents * HOLDS[x["item"]] / units + 0.5)
                          for x in got}
            leads = self.said.invoice(bill.id, bill.day, {shelf, *(x["item"] for x in got)}, {
                n: int(cents * HOLDS[n] / units + 0.5) for n in here})
            for n, todays in leads.items():
                cased = [x for x in got if x["item"] == n and x["case"] > 1 and x["each"]]
                if cased and (todays or self.case[n][0] is None):
                    size, each = cased[-1]["case"], cased[-1]["each"]
                    paid = int(cents * size * HOLDS[n] / units + 0.5)
                    self.case[n] = (
                        size, max(paid, each), each - paid if paid < each else None)
        self.first_cost()
        return told

    def goods_cost(self) -> int:
        """From the register's cash it is in the Daily book the day it
        was paid, verified or not."""
        return sum(b.cents for b in self.bills.values()
                   if b.verified or b.paid == "register")

    def waits(self) -> int:
        return sum(b.cents for b in self.bills.values()
                   if not b.verified and b.paid != "register")

    def owed(self) -> int:
        return sum(b.cents for b in self.bills.values() if not b.paid)

    # What a save does to it.
    def verify(self, bill: Bill, came_after: bool) -> bool:
        """Was the person asked about a count?"""
        asked, day = False, min(bill.day, self.clock.today)
        fresh = {x["item"] for x in bill.lines} - bill.put_away
        for item in fresh:
            shelf = SHELF[item]
            bill.put_away.add(item)
            if shelf not in self.counted:
                continue
            that_day = self.counted[shelf] == day
            asked = asked or that_day
            if self.counted[shelf] < day or (that_day and came_after):
                self.shelf[shelf] += bill.came(item)
        bill.verified = True
        told = self.costs(bill, fresh)
        # Of two lines with one price the last one says it.
        for item, cents in {
            self.of_one_price(x["item"]): x["price"] for x in bill.lines
            if x["item"] in fresh and x["price"] and not x["back"]
        }.items():
            self.price_on_paper(item[0], cents, told)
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
        # What the paper asks, and what it takes off that.
        off = dice.choice([0, 0, dice.randint(1, 900)])
        price = dice.choice([None, None, dice.randint(1, 9000)])
        printed = dice.choice([None, quantity * cents - dice.randint(0, 9)])
        if printed is not None and printed < 0:
            printed = None
        back = dice.random() < .2
        ours.append({
            "item_id": ids[n], "quantity": quantity,
            "unit_cost": (cents + off) / 100, "discount": off / 100,
            "new_price": price / 100 if price else None,
            "line_total": printed / 100 if printed is not None else None,
            "buy_unit": "case" if case > 1 else "each",
            "units_per_case": case if case > 1 else None, "is_return": back,
        })
        paper.append({"item": n, "n": quantity, "case": case, "back": back,
                      "each": cents + off, "price": price,
                      "cents": printed if printed is not None else quantity * cents})
    return ours, paper


def _run(seed: int, clock: Clock, steps: int = 16) -> None:
    from api.Modules.Catalog.Models import (
        PriceBookItem, PriceGroup, PurchaseInvoice,
    )
    from api.Modules.Catalog.Services.errors import CountQuestion
    from api.Modules.Catalog.Services.invoice_payments import (
        owed_by_vendor, pay_invoices, unpay_invoices,
    )
    from api.Modules.Catalog.Services.invoices import (
        create_invoice, delete_invoice, update_invoice,
    )
    from api.Modules.Catalog.Services.items import update_item
    from api.Modules.Catalog.Services.price_checks import look_at
    from api.Modules.Catalog.Services.stock import count_item, stock_of
    from api.Modules.RetailPL.Services import automatic_pl

    dice = random.Random(seed)
    sid, vendors, ids = _setup(seed)
    paper = Paper(clock, grouped=seed % 2 == 1)
    if paper.grouped:
        group = PriceGroup(store_id=sid, name="One price")
        db.session.add(group)
        db.session.flush()
        for n in GROUP:
            db.session.get(PriceBookItem, ids[n]).price_group_id = group.id
        db.session.commit()
    done: list[str] = []

    def save(write, **fields):
        """Save; asked about a count, answer. → (saved, asked, said)"""
        said = dice.random() < .5
        fields["another_paper"] = True      # of one day and total, by chance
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
                          "delete", "count", "count", "typed", "pay"])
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
                assert paper.verify(bill, said) == asked, (seed, done)
        elif do == "change":
            before = (bill.day, bill.cents, bill.tax, _said(bill.lines))
            fields: dict = {}
            if dice.random() < .7:
                ours, bill_lines = _lines(dice, ids)
                fields["lines"] = ours
                bill.lines = bill_lines
                bill.put_away &= {x["item"] for x in bill_lines}
            if dice.random() < .3:
                day = clock.today - timedelta(days=dice.choice([0, 1, 3, -2]))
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
            changed = before != (bill.day, bill.cents, bill.tax, _said(bill.lines))
            if verify and (changed or not bill.verified):
                assert paper.verify(bill, said) == asked, (seed, done)
            elif changed:
                bill.verified = False
        elif do == "verify":
            was = bill.verified
            _saved, asked, said = save(
                lambda f: update_invoice(db.session, sid, bill.id, f), verify=True)
            if not was:
                assert paper.verify(bill, said) == asked, (seed, done)
        elif do == "delete":
            delete_invoice(db.session, sid, bill.id)
            db.session.commit()
            paper.said.forget(bill.id)
            del paper.bills[bill.id]
        elif do == "count":
            n, left = dice.choice(list(HOLDS)), dice.randint(0, 90)
            count_item(db.session, db.session.get(PriceBookItem, ids[n]), left,
                       by_name="Sam")
            db.session.commit()
            paper.shelf[SHELF[n]], paper.counted[SHELF[n]] = left, clock.today
        elif do == "typed":
            n, cents = dice.choice(list(HOLDS)), dice.randint(50, 900)
            case = paper.case[n]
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
            paper.case[n] = case
            if cents != paper.said.on(n, clock.today):
                paper.type_cost(n, cents)
            if dice.random() < .5:
                asks = dice.randint(1, 9000)
                update_item(db.session, sid, ids[n], {
                    "price": asks / 100, "price_whole_group": True})
                db.session.commit()
                paper.type_price(n, asks)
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
            cost = int(item.cost_cents or 0)
            assert [
                cost_on(sid, ids[n], clock.today - timedelta(days=back))
                for back in range(DAYS)
            ] == paper.said.days(n), ("cost", n, where)
            assert cost == paper.said.on(n, clock.today), ("today", n, where)
            assert item.price_cents == paper.price[n], ("price", n, where)
            assert look_at(item) is paper.to_check(n), ("to check", n, where)
            assert (
                item.case_size, item.case_cost_cents, item.case_discount_cents,
            ) == paper.case[n], ("case", n, where)
            stock = stock_of(db.session, sid, item)
            assert (stock and stock.on_hand) == paper.shelf.get(SHELF[n]), (
                "stock", n, where)
        for b in paper.bills.values():
            # The prices that still wait for Verify.
            assert [
                line.new_price_cents
                for line in db.session.get(PurchaseInvoice, b.id).lines
            ] == [
                None if x["back"] or x["item"] in b.put_away else x["price"]
                for x in b.lines
            ], ("waiting prices", b.id, where)
        owed = sum(row.total_cents for row in owed_by_vendor(db.session, sid))
        assert owed == paper.owed(), ("owed", where)
        pl = automatic_pl(db.session, sid, date(2026, 1, 1), date(2027, 12, 31))
        assert pl.cost_cents == paper.goods_cost(), ("P&L", where)
        assert sum(
            x.amount_cents for x in pl.left_out if x.reason == "to_verify"
        ) == paper.waits(), ("P&L waits", where)


def _said(lines):
    """What the paper says of its goods: the price a customer pays is
    not on it."""
    return sorted(
        tuple(sorted((k, v) for k, v in line.items() if k != "price"))
        for line in lines)


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_store_is_what_the_paper_says(seed, clock):
    with db_session():
        _run(seed, clock)


# ── Products and invoices, mixed ───────────────────────────

# A can's short barcode, a real one, one the store made that reads like
# a short one, and codes of the store's own.
# One product, the ways a paper, a price file, a person or the register
# may write its barcode. Two begin with a short one, the 8 digits.
WAYS = (
    ("04252614", "042100005264", "0042100005264", "42100005264", "04210000526"),
    ("10000016", "100100000006", "0100100000006", "10010000000"),
    ("049000006346", "0049000006346", "49000006346", "04900000634", "4900000634"),
    ("90001",), ("77",),
)
SHORT = ("04252614", "10000016")
CODES = tuple(code for ways in WAYS for code in ways[:2])
# Every other store has only what is easily mixed up.
FEW = ("10000016", "100100000006", "77")


# An invoice whose new items have their name and price is never refused.
MAY_REFUSE = ("add", "join")


class NothingToDo(Exception):
    """The store has nothing of the kind a step is about."""


# What a person would write in a notebook of the shelves. The test never
# asks the app whose shelf something is on: a count that reads the app's
# own answer agrees with every mistake in it.
@dataclass
class Counted:
    """The last count of a shelf (its single item's), and what invoices
    brought since."""
    at: datetime
    day: date
    quantity: int
    came: float = 0


@dataclass
class Sold:
    item: int
    shelf: int
    quantity: int
    units: int
    at: datetime
    code: str


class Shop:
    """A store whose items are made, changed, joined, sold and deleted
    between its invoices. What is done to one never harms the other.

    ``sure``: every step is one that can be done, mostly on what the step
    before it was about."""

    sure = False

    def __init__(self, seed: int, clock: Clock) -> None:
        from api.Modules.Catalog.Models import Vendor
        from api.Modules.DayClose.Models import Department
        from api.Modules.Tenancy.Models import Store
        self.dice, self.clock, self.number = random.Random(seed), clock, 0
        self.codes = CODES if seed % 2 else FEW
        self.made_up: set[str] = set()
        # Items and invoices the step before, and this one, were about.
        self.near: tuple[set[int], set[int]] = (set(), set())
        self.now_at: tuple[set[int], set[int]] = (set(), set())
        # The notebook: shelf → its count, invoice → the items of it that
        # were put away, the sales.
        self.counts: dict[int, Counted] = {}
        self.goods: dict[int, set[int]] = {}
        self.sales: list[Sold] = []
        # Item → what it cost when we last looked; and what was said of it.
        self.cost: dict[int, int] = {}
        self.said = Said(clock)
        store = Store(name=f"S{seed}", slug=f"s{seed}", plan="basic",
                      business_type="cstore", timezone="America/Chicago")
        db.session.add(store)
        db.session.flush()
        self.sid = int(store.id)
        vendor = Vendor(store_id=self.sid, name="Frio")
        departments = [Department(store_id=self.sid, name=n) for n in ("Soda", "Snacks")]
        db.session.add_all([vendor, *departments])
        db.session.commit()
        self.vendor = int(vendor.id)
        self.departments = [int(d.id) for d in departments]

    # What there is.
    def items(self) -> dict[str, object]:
        from api.Modules.Catalog.Models import PriceBookItem
        return {str(i.pos_code): i for i in
                db.session.query(PriceBookItem).filter_by(store_id=self.sid)}

    def product(self, code: str) -> str:
        """What a code stands for. A short barcode the register sold as
        it is was made up by the store: a code of its own."""
        if code in self.made_up:
            return code
        return next((ways[-1] for ways in WAYS if code in ways), code)

    def item(self, code: str, *, live: bool = True):
        """The item of a code, however it is written."""
        have = {c: i for c, i in self.items().items() if bool(i.is_active) is live}
        same = (i for c, i in have.items() if self.product(c) == self.product(code))
        return have.get(code) or next(same, None)

    def one_of(self, rows: list, kind: int):
        if not rows:
            raise NothingToDo
        near = [row for row in rows if int(row.id) in self.near[kind]]
        if self.sure and near and self.dice.random() < .8:
            rows = near
        return self.dice.choice(rows)

    def any_item(self, *, only=lambda _item: True):
        item = self.one_of(
            [i for i in self.items().values() if i.is_active and only(i)], 0)
        self.now_at[0].update({int(item.id), int(item.pack_of_item_id or item.id)})
        self.now_at[1].update(
            int(b.id) for b in self.invoices()
            if any(line.item_id == item.id for line in b.lines))
        return item

    def invoices(self) -> list:
        from api.Modules.Catalog.Models import PurchaseInvoice
        return db.session.query(PurchaseInvoice).filter_by(
            store_id=self.sid).order_by(PurchaseInvoice.id).all()

    def any_invoice(self, *, only=lambda _invoice: True) -> int:
        bill = self.one_of([
            b for b in self.invoices() if not self.sure or only(b)], 1)
        self.now_at[1].add(int(bill.id))
        self.now_at[0].update(int(x.item_id) for x in bill.lines if x.item_id)
        return int(bill.id)

    def seen(self) -> dict[int, dict[str, object]]:
        """Everything a page shows of each item."""
        from api.Modules.Catalog.Models import ItemCost
        from api.Modules.Catalog.Services.price_checks import costs_up
        from api.Modules.Catalog.Services.stock import stock_of
        db.session.expire_all()
        to_check = {int(row.item.id) for row in costs_up(db.session, self.sid)}
        costs: dict[int, list] = {}
        for row in db.session.query(ItemCost).filter_by(store_id=self.sid).order_by(
            ItemCost.from_date, ItemCost.set_at, ItemCost.id,
        ):
            costs.setdefault(int(row.item_id), []).append(
                (row.from_date, int(row.cost_cents)))
        days = [self.clock.today - timedelta(days=n) for n in range(DAYS)]
        out = {}
        for item in self.items().values():
            stock = stock_of(db.session, self.sid, item) if item.is_active else None
            said = costs.get(int(item.id), [])
            out[int(item.id)] = {
                "live": item.is_active, "price": item.price_cents,
                "cost": item.cost_cents, "to check": int(item.id) in to_check,
                "case": (item.case_size, item.case_cost_cents, item.case_discount_cents),
                "on hand": stock.on_hand if stock else None,
                "cost by day": [next((
                    cents for since, cents in reversed(said) if since <= day
                ), said[0][1] if said else 0) for day in days],
            }
        return out

    def goods_cost(self) -> int:
        from api.Modules.RetailPL.Services import automatic_pl
        return automatic_pl(
            db.session, self.sid, date(2026, 1, 1), date(2027, 12, 31)).cost_cents

    # What is done.
    def save(self, write, **fields):
        """An invoice written: each shelf moves by what it says came, and
        a count is asked about when it must be, and only then."""
        from api.Modules.Catalog.Services.errors import CountQuestion
        fields["another_paper"] = True
        self.typed()
        gone = {int(i.id) for i in self.items().values() if not i.is_active}
        waits = {x.id for b in self.invoices() for x in b.lines if x.item_id is None}
        asked, said = 0, False
        try:
            saved = write(fields)
        except CountQuestion as question:
            db.session.rollback()
            asked, said = question.more + 1, self.dice.random() < .5
            saved = write({**fields, "came_after_count": said})
        db.session.commit()
        # A line that was a code till now: nothing of it is in the stock.
        waits |= {x.id for x, sent in zip(saved.invoice.lines, fields.get("lines", []))
                  if not sent.get("item_id")}
        assert asked == self.put_away(saved, said, waits), "asked"
        # Brought back, it is a new one: no cost.
        back = {int(x.id) for x in self.items().values() if x.id in gone and x.is_active}
        for i in back:
            self.said.again(i)
            self.said.type(i, 0)
            self.cost[i] = 0
        self.on_the_items(saved)
        self.on_the_shelves()
        self.on_the_books()
        return saved

    def put_away(self, saved, said: bool, waits: set[int]) -> int:
        """Into the notebook: the goods of an item go on its shelf the
        first time their line is verified, and that is all an invoice
        does there. A line that only was a code till now (``waits``) was
        never there, whatever else the invoice brought of its item. How
        many shelves were counted on its date?"""
        bill = saved.invoice
        items = {int(x.item_id) for x in bill.lines if x.item_id is not None}
        put = self.goods.setdefault(int(bill.id), set())
        put &= items
        self.fresh: set[int] = set()
        if not saved.verified_now:
            return 0
        self.fresh = {x.id for x in bill.lines if x.item_id is not None
                      and (x.item_id not in put or x.id in waits)}
        asked, day = set(), min(bill.invoice_date, self.clock.today)
        for line in bill.lines:
            if line.id not in self.fresh:
                continue
            shelf = int(line.item.pack_of_item_id or line.item_id)
            if (count := self.counts.get(shelf)) is None or day < count.day:
                continue
            if day == count.day:
                asked.add(shelf)
                if not said:
                    continue
            pieces = line.quantity * (line.item.pack_units or 1)
            if line.buy_unit == "case":
                pieces *= line.units_per_case
            count.came += -pieces if line.is_return else pieces
        put |= items
        return len(asked)

    def costs(self) -> dict[int, int]:
        return {int(i.id): int(i.cost_cents or 0) for i in self.items().values()}

    def typed(self) -> None:
        """What costs something else since we last looked, and by no
        invoice: the store said so."""
        now = self.costs()
        for i, cents in now.items():
            if cents != self.cost.get(i, 0):
                self.said.type(i, cents)
        self.cost = now

    def drop(self, bill: int) -> None:
        """An invoice deleted: every item stays as it is."""
        from api.Modules.Catalog.Services.invoices import delete_invoice
        self.typed()
        before = self.seen()
        delete_invoice(db.session, self.sid, bill)
        db.session.commit()
        self.said.forget(bill)
        del self.goods[bill]
        assert self.seen() == before, "deleted, and it moved an item"

    def on_paper(self, bill) -> dict[int, dict[int, int]]:
        """Single → what the goods that go in the stock now say each of
        its family costs. The free ones make the paid ones cheaper."""
        out: dict[int, dict[int, int]] = {}
        lines = [x for x in bill.lines if not x.is_return and x.id in self.fresh]
        for root in {int(x.item.pack_of_item_id or x.item_id) for x in lines}:
            size = next(self.holds(x.item) for x in lines
                        if (x.item.pack_of_item_id or x.item_id) == root)
            here = [x for x in lines if x.item_id in size]
            cents = sum(x.line_total_cents for x in here)
            units = sum(x.quantity * (x.units_per_case if x.buy_unit == "case" else 1)
                        * size[x.item_id] for x in here)
            if cents:
                out[root] = {i: int(cents * n / units + .5) for i, n in size.items()}
        return out

    def on_the_items(self, saved) -> None:
        """What a verified invoice says its items cost, by hand, each one
        once. Nothing else an invoice does moves a cost."""
        now, bill = self.costs(), saved.invoice
        want = {i: self.cost.get(i, 0) for i in now}
        papers = self.on_paper(bill) if saved.verified_now else {}
        for single, family in papers.items():
            about = {single, *(int(x.item_id) for x in bill.lines if x.id in self.fresh
                               and not x.is_return and x.item_id in family)}
            leads = self.said.invoice(int(bill.id), bill.invoice_date, about, family)
            want.update({i: family[i] for i, todays in leads.items() if todays})
        assert now == want, ("what they cost", now, want)
        self.cost = now

    def on_every_day(self) -> None:
        """What an item cost on each day is what was said of it."""
        for i, now in self.seen().items():
            assert now["cost by day"] == self.said.days(i), (
                "the days", i, self.said.words.get(i))

    def on_the_shelves(self) -> None:
        """How many are left: what was counted, and since then what came
        and what was sold."""
        now = self.seen()
        for item in self.items().values():
            shelf = int(item.pack_of_item_id or item.id)
            if item.is_active and (count := self.counts.get(shelf)) is not None:
                sold = sum(x.quantity * x.units for x in self.sales
                           if x.shelf == shelf and x.at > count.at)
                assert now[int(item.id)]["on hand"] == pytest.approx(
                    count.quantity + count.came - sold), ("on hand", int(item.id))

    def on_the_books(self) -> None:
        """The cost of goods is what the verified papers say, and what
        came in on one is in the price book, or was till it was deleted."""
        from api.Modules.Catalog.Models import PurchaseInvoice
        bills = db.session.query(PurchaseInvoice).filter_by(store_id=self.sid).all()
        assert self.goods_cost() == sum(
            int(b.total_cents) for b in bills if b.verified_at is not None)
        for bill in bills:
            for line in bill.lines:
                came_in = not line.is_return and line.quantity > 0
                if bill.verified_at is not None:
                    assert line.item_id is not None and not line.new_code
                elif came_in and bill.first_verified_at is None:
                    assert line.new_code or line.item.is_active, "goods of a deleted item"

    def other_way(self, code: str) -> str:
        """The same product, maybe written another way."""
        return self.dice.choice([
            way for ways in WAYS if code in ways
            for way in ways if self.product(way) == self.product(code)
        ] or [code])

    def others_stay(self, before, but: int | None = None) -> None:
        """What was done to one item moved no other one's shelf, price or
        cost, nor what is to be checked."""
        now = self.seen()
        for item_id, was in before.items():
            if was["live"] and item_id != but:
                for key in ("live", "price", "cost", "to check", "on hand",
                            "cost by day"):
                    assert now[item_id][key] == was[key], (key, item_id)

    def lines(self) -> list[dict]:
        out = []
        for _ in range(self.dice.randint(1, 4)):
            code, size = self.dice.choice(self.codes), self.dice.choice([1, 1, 6, 24])
            line = {
                "quantity": self.dice.randint(1, 9),
                # Free, or a cent at least for a single one.
                "unit_cost": self.dice.choice([0, *(self.dice.randint(100, 5000) / 100,) * 3]),
                "buy_unit": "case" if size > 1 else "each",
                "units_per_case": size if size > 1 else None,
                "is_return": self.dice.random() < .2,
            }
            item = self.item(code)
            out.append({**line, "item_id": int(item.id)} if item is not None else {
                **line, "new_code": self.other_way(code),
                "description": f"New {code}", "new_price": self.dice.randint(100, 900) / 100,
                "new_department_id": self.dice.choice(self.departments),
            })
        return out

    def change(self, invoice_id: int, **fields):
        from api.Modules.Catalog.Services.invoices import update_invoice
        return self.save(
            lambda f: update_invoice(db.session, self.sid, invoice_id, f), **fields)

    def enter(self, verify: bool) -> int:
        from api.Modules.Catalog.Services.invoices import create_invoice
        self.number += 1
        return int(self.save(
            lambda f: create_invoice(db.session, self.sid, f, created_by=None),
            vendor_id=self.vendor, invoice_number=str(self.number), verify=verify,
            invoice_date=self.clock.today - timedelta(days=self.dice.choice([0, 0, 1, 2, 5, -1])),
            lines=self.lines(),
        ).invoice.id)

    def do_bill(self) -> None:
        """Verified, then deleted: it costs nothing. The stock and the
        price book stay as they are: what is wrong there is the person's
        to correct."""
        before, cost = self.seen(), self.goods_cost()
        bill = self.enter(verify=True)
        left = self.seen()
        # The price of an item it made was typed on it.
        for item_id, one in left.items():
            if one["live"] and not before.get(item_id, {"live": False})["live"]:
                assert one["to check"] == (one["cost"] >= one["price"] > 0)
        if self.dice.random() < .4:
            self.drop(bill)
            assert (self.seen(), self.goods_cost()) == (left, cost)

    def do_verify(self) -> None:
        self.verify(self.any_invoice(only=lambda b: b.verified_at is None))

    def verify(self, invoice_id: int, **fields) -> None:
        """An item deleted while its goods wait is a new one again, and
        one that had no department is asked for it, as any new item."""
        from api.Modules.Catalog.Models import PurchaseInvoice
        from api.Modules.Catalog.Services.errors import CatalogConflictError
        invoice = db.session.get(PurchaseInvoice, invoice_id)
        new = [x for x in invoice.lines if x.new_code and self.item(str(x.new_code)) is None]
        # Said on one line of an item, it is said.
        said = {self.product(str(x.new_code)) for x in new if x.new_department_id}
        bare = [x for x in new if self.product(str(x.new_code)) not in said]
        if bare:
            codes = {self.product(str(x.new_code)) for x in bare}
            with pytest.raises(CatalogConflictError, match=f"^Finish {len(codes)} new item"):
                self.change(invoice_id, verify=True, **fields)
            db.session.rollback()
            for line in bare:
                line.new_department_id = self.dice.choice(self.departments)
            db.session.commit()
        self.change(invoice_id, verify=True, **fields)

    def do_correct(self) -> None:
        verify = self.dice.choice([None, True])
        now = self.change(self.any_invoice(), lines=self.lines(), verify=verify).invoice
        # Changed, it counts again once somebody has compared it.
        assert (now.verified_at is not None) is bool(verify)

    def do_date(self) -> None:
        """The date was typed wrong. What was counted on the new one is
        asked about where the goods are in no stock yet: at once, or when
        it is verified after a plain save."""
        from api.Modules.Catalog.Models import PurchaseInvoice
        bill = self.any_invoice()
        row = db.session.get(PurchaseInvoice, bill)
        shelves = {
            int(x.item.pack_of_item_id or x.item_id)
            for x in row.lines if x.item_id is not None}
        counted = [c.day for shelf, c in self.counts.items() if shelf in shelves]
        day = self.dice.choice([d for d in (
            *counted * 2, self.clock.today - timedelta(days=3),
            self.clock.today + timedelta(days=1)) if d != row.invoice_date])
        if self.dice.random() < .5:
            self.verify(bill, invoice_date=day)
        else:
            self.change(bill, invoice_date=day)
            self.verify(bill)

    def do_drop(self) -> None:
        """An invoice deleted, verified or not."""
        self.drop(self.any_invoice())

    def do_pay(self) -> None:
        """How it was paid is about money alone: no item knows of it."""
        from api.Modules.Catalog.Services.invoice_payments import (
            owed_by_vendor, pay_invoices, unpay_invoices,
        )
        def owed() -> int:
            return sum(row.total_cents for row in owed_by_vendor(db.session, self.sid))

        bill = self.any_invoice()
        self.change(bill, status="open")
        before, cost, was = self.seen(), self.goods_cost(), owed()
        invoice = pay_invoices(
            db.session, self.sid, [bill],
            {"paid_on": self.clock.today, "paid_how": "check", "check_number": "7"},
        ).invoices[0]
        db.session.commit()
        assert owed() == was - invoice.total_cents
        if self.dice.random() < .5:
            unpay_invoices(db.session, self.sid, [bill])
            db.session.commit()
            assert owed() == was
        assert (self.seen(), self.goods_cost()) == (before, cost)

    def do_vendor(self) -> None:
        """A vendor deleted, and added again before the next delivery."""
        from api.Modules.Catalog.Services import create_vendor, delete_vendor
        before, cost = self.seen(), self.goods_cost()
        delete_vendor(db.session, self.sid, self.vendor)
        db.session.commit()
        if self.invoices():
            self.change(self.any_invoice(), vendor_id=self.vendor, notes="its vendor is gone")
        back = create_vendor(db.session, self.sid, {"name": "Frio"})
        db.session.commit()
        assert int(back.id) == self.vendor
        assert (self.seen(), self.goods_cost()) == (before, cost)

    def do_count(self) -> None:
        from api.Modules.Catalog.Services.stock import count_item
        for item in (self.any_item(), self.any_item()):
            shelf, quantity = int(item.pack_of_item_id or item.id), self.dice.randint(0, 90)
            self.counts[shelf] = Counted(self.clock(), self.clock.today, quantity)
            count_item(db.session, item, quantity, by_name="x", at=self.clock.now)
        db.session.commit()

    def do_type(self) -> None:
        item = self.any_item()
        item_id, holds, before = int(item.id), self.holds(item), self.seen()
        case = (self.dice.choice([12, 24, None]), self.dice.choice([None, 2000]))
        cost = self.dice.choice([0, *(self.dice.randint(50, 900),) * 4])
        self.update(item, cost=cost / 100, case_size=case[0],
                    case_cost=case[1] / 100 if case[1] else None, case_discount=None)
        now = self.seen()
        assert now[item_id]["case"] == (*case, None)
        single = int(item.pack_of_item_id or item_id)
        was = before[item_id]["cost"]
        for one, units in holds.items():
            if cost == was and cost:            # as it was: nothing typed
                want = before[one]["cost"]
            elif not cost and single != item_id and was:
                # A carton's taken off: what the singles in it do.
                want = before[single]["cost"] * units if one == item_id else before[one]["cost"]
            elif not cost and not was:
                want = before[one]["cost"]
            else:
                want = int(cost * units / holds[item_id] + .5)
            assert now[one]["cost"] == want, ("typed", one)

    def do_words(self) -> None:
        """Its name, department and scan code are no figure."""
        item, before = self.any_item(), self.seen()
        code = str(item.pos_code)
        self.update(item, name="Other words", pos_code=f"800{item.id}",
                    department_id=self.dice.choice(self.departments))
        assert self.seen() == before
        self.update(item, pos_code=code)
        assert self.seen() == before

    def free(self, code: str, item=None) -> bool:
        """``item`` may have the code: it is nobody's, live or deleted,
        or its own barcode written another way."""
        here = self.item(code)
        return here is item if here is not None else self.item(code, live=False) is None

    def do_recode(self) -> None:
        """A new scan code: its own shelf and every other stays."""
        from api.Modules.Catalog.Services.errors import CatalogConflictError
        item, before = self.any_item(), self.seen()
        code = self.dice.choice(self.or_another([
            c for c in self.codes if not self.sure
            or (c != item.pos_code and self.free(c, item))]))
        free = self.free(code, item)
        try:
            self.update(item, pos_code=code)
        except CatalogConflictError:
            db.session.rollback()
            assert not free
        else:
            assert free
        self.others_stay(before)

    def do_join(self, of: set[int] | None = None) -> None:
        """A carton and its single, both of these: what is on the shelf
        stays there."""
        singles = {i.pack_of_item_id for i in self.items().values()}
        carton = self.any_item(only=lambda i: i.pack_of_item_id is None and not (
            self.sure and i.id in singles) and (of is None or i.id in of))
        single = self.any_item(only=lambda i: i is not carton and not (
            self.sure and i.pack_of_item_id is not None) and (of is None or i.id in of))
        single_id = int(single.id)
        before, own = self.seen()[single_id], int(carton.cost_cents or 0)
        units = self.dice.choice([2, 10])
        self.update(carton, pack_of_item_id=single_id, pack_units=units)
        self.counts.pop(int(carton.id), None)
        now = self.seen()
        assert now[single_id]["on hand"] == before["on hand"]
        # What the singles in it cost, or the other way round.
        one, many = now[single_id]["cost"], now[int(carton.id)]["cost"]
        if before["cost"]:
            assert (one, many) == (before["cost"], before["cost"] * units)
        else:
            assert many == own and abs(one * units - own) * 2 <= units + 1

    def do_units(self) -> None:
        """Another number in a carton: from now on. What came of it and
        what it sold was counted, and nothing it cost moves."""
        from api.Modules.Catalog.Services.items import update_item
        carton, before = self.any_item(only=lambda i: i.pack_of_item_id is not None), self.seen()
        units = self.dice.choice([n for n in (2, 10, 12) if n != carton.pack_units])
        update_item(db.session, self.sid, int(carton.id), {"pack_units": units})
        db.session.commit()
        assert self.seen() == before

    def do_part(self) -> None:
        carton = self.any_item(only=lambda i: i.pack_of_item_id is not None)
        before = self.seen()
        before[int(carton.id)]["on hand"] = None
        self.update(carton, pack_of_item_id=None)
        self.others_stay(before)

    def do_sell(self) -> None:
        """However the register writes it, it leaves its own shelf."""
        from api.Modules.PosImport.Models import (
            PosItemDaySale, PosTransaction, PosTransactionLine,
        )
        from api.Modules.PosImport.Services.transaction_lines import (
            list_transaction_lines,
        )
        item, before, n = self.any_item(), self.seen(), self.dice.randint(1, 5)
        code = str(item.pos_code)
        ways = next((ways for ways in WAYS if code in ways), ())
        if not any(c != code and c in ways for c in self.items()):
            code = self.dice.choice([code, *ways, *(ways[:1] * 3)])
        if code in SHORT:
            self.made_up.add(code)
        at = self.clock.now.replace(tzinfo=ZoneInfo("UTC")).astimezone(TEXAS)
        at, day = at.replace(tzinfo=None), at.date()
        self.number += 1
        sale = PosTransaction(
            store_id=self.sid, business_date=day, reporting_date=day, kind="sale",
            source_file=f"PJR{self.number}.xml", ended_at=at,
        )
        db.session.add(sale)
        db.session.flush()
        db.session.add(PosTransactionLine(
            transaction_id=sale.id, store_id=self.sid, business_date=day,
            reporting_date=day, pos_code=code, quantity=n, amount_cents=n * 200,
        ))
        total = db.session.query(PosItemDaySale).filter_by(
            store_id=self.sid, business_date=day, pos_code=code).first()
        if total is None:
            total = PosItemDaySale(
                store_id=self.sid, business_date=day, pos_code=code, quantity=0)
            db.session.add(total)
        total.quantity += n
        db.session.commit()
        shelf = int(item.pack_of_item_id or item.id)
        self.sales.append(Sold(
            int(item.id), shelf, n, int(item.pack_units or 1), self.clock.now, code))
        for other in self.items().values():
            was = before[int(other.id)]
            if was["on hand"] is not None and int(other.pack_of_item_id or other.id) == shelf:
                was["on hand"] -= n * int(item.pack_units or 1)
        assert self.seen() == before
        # Transactions says what they cost, by the same rule.
        sold = list_transaction_lines(db.session, self.sid, day, day, q=code)
        [cost] = {row["cost"] for row in sold["rows"] if row["transaction_id"] == sale.id}
        assert (cost or 0) == n * before[int(item.id)]["cost by day"][0] / 100

    def do_price(self) -> None:
        """A price changed at the register is the item's, however the
        register writes its code; no other one's."""
        from api.Modules.Catalog.Services.register_prices import take_register_prices
        item = self.any_item()
        code, price = self.other_way(str(item.pos_code)), self.dice.randint(100, 900)
        if any(c != item.pos_code and self.product(c) == self.product(code)
               for c in self.items()):
            code = str(item.pos_code)
        before, at = self.seen(), self.clock.now + timedelta(days=1)
        # What it asked already is nothing new: ours, typed since, stays.
        asked = item.register_price_cents
        rung = SimpleNamespace(
            pos_code=code, is_fuel=False, status="normal", quantity=1,
            regular_price_cents=price, price_override_cents=None)
        take_register_prices(db.session, self.sid, [SimpleNamespace(
            kind="sale", training_mode=False, suspended=False, started_at=at,
            ended_at=at, items=[rung])])
        db.session.commit()
        assert self.seen()[int(item.id)]["price"] == (
            price if price != asked else before[int(item.id)]["price"])
        self.others_stay(before, but=int(item.id))

    def do_file(self) -> None:
        """A price book file changes prices, costs and cases; no shelf."""
        from api.Modules.Catalog.Services.modisoft_import import run_import
        from tests._xlsx import make_xlsx
        from tests.Modules.Catalog.test_universal_products import HEADER, _row
        before = self.seen()
        run_import(db.session, self.sid, make_xlsx([HEADER, *(_row(
            code, "FROM THE FILE", retail=4, units=24, case_cost=24.0,
        ) for code in self.dice.sample(self.codes, 2))]), apply=True)
        db.session.commit()
        now = self.seen()
        for item_id, was in before.items():
            if was["live"]:
                assert now[item_id]["on hand"] == was["on hand"]

    def do_delete(self) -> None:
        from api.Modules.Catalog.Services.items import delete_item
        item, before = self.any_item(), self.seen()
        item_id = int(item.id)
        for other in self.items().values():
            if other.pack_of_item_id == item_id:    # it stands alone now
                before[int(other.id)]["on hand"] = None
        self.counts.pop(item_id, None)
        delete_item(db.session, self.sid, item_id)
        db.session.commit()
        self.others_stay(before, but=item_id)

    def do_add(self) -> None:
        from api.Modules.Catalog.Services.errors import CatalogConflictError
        from api.Modules.Catalog.Services.items import create_item
        code = self.dice.choice(
            self.or_another(self.not_sold()) if self.sure else self.codes)
        before, here = self.seen(), self.item(code)
        gone, price, cost = self.item(code, live=False), 300, self.dice.choice([0, 150])
        if gone is not None and gone.price_cents and self.dice.random() < .5:
            price, cost = int(gone.price_cents), int(gone.cost_cents)    # as it was
        try:
            made = create_item(db.session, self.sid, {
                "pos_code": code, "name": "Typed", "price": price / 100, "cost": cost / 100})
        except CatalogConflictError:
            assert here is not None
            raise
        db.session.commit()
        assert here is None, "a second item of one barcode"
        assert gone is None or int(made.id) in before, "not brought back"
        self.others_stay(before)
        # As new: no cost, price decision or stock of before.
        self.said.again(int(made.id))
        if cost:
            self.said.type(int(made.id), cost, again=True)
            self.cost[int(made.id)] = cost
        now = self.seen()[int(made.id)]
        assert (now["price"], now["on hand"]) == (price, None)
        assert (now["cost"], now["cost by day"][0]) == (cost, cost)
        assert (now["to check"], int(made.price_cost_cents or 0)) == (False, cost)

    def holds(self, item) -> dict[int, int]:
        """An item, its single and that one's cartons: how many singles."""
        root = item.pack_of_item_id or item.id
        return {int(i.id): int(i.pack_units) if i.pack_of_item_id else 1
                for i in self.items().values() if (i.pack_of_item_id or i.id) == root}

    def found(self) -> None:
        """One barcode is one item, and it is found however it is written."""
        from api.Modules.Catalog.Services.products import lookup_scan_codes
        from api.Modules.Catalog.Services.stock import shelves, stock_of
        live = [self.product(c) for c, i in self.items().items() if i.is_active]
        assert len(live) == len(set(live)), "two items of one barcode"
        every = [code for ways in WAYS for code in ways]
        for code, known in lookup_scan_codes(db.session, self.sid, every).items():
            assert known.item is self.item(code), code
        # Asked for one by one or all at once, a shelf is the same.
        live = [i for i in self.items().values() if i.is_active]
        together = shelves(db.session, self.sid, {int(i.id) for i in live})
        for one, stock in together.items():
            alone = stock_of(db.session, self.sid, stock.item)
            assert alone.on_hand == stock.on_hand, ("one by one", one)
        followed = {int(i.pack_of_item_id or i.id) for i in live}
        assert set(together) == followed & set(self.counts), "counted"

    def update(self, item, **fields) -> None:
        from api.Modules.Catalog.Services.items import update_item
        update_item(db.session, self.sid, int(item.id), fields)
        db.session.commit()
        self.typed()

    # What a step needs.
    def or_another(self, codes: list[str]) -> list[str]:
        """These, or one nobody ever had."""
        if not codes:
            codes = [f"4{len(self.codes)}"]
            self.codes += tuple(codes)
        return codes

    def not_sold(self) -> list[str]:
        """Codes to add; mostly those of what was just deleted."""
        codes = [c for c in self.codes if self.item(c) is None]
        gone = [c for c in codes if (
            was := self.item(c, live=False)) is not None and int(was.id) in self.near[0]]
        return gone if gone and self.dice.random() < .8 else codes

    def ready(self) -> None:
        """Two of everything, so that whatever the next step takes away,
        the one after it has something to do."""
        from api.Modules.Catalog.Services.stock import last_counts
        for _ in range(60):
            self.typed()
            items = [i for i in self.items().values() if i.is_active]
            cartons = {i.id for i in items if i.pack_of_item_id is not None}
            alone = {i.id for i in items} - cartons - {i.pack_of_item_id for i in items}
            bills = self.invoices()
            waiting = [b for b in bills if b.verified_at is None]
            # Of two singles: one of them may be deleted next.
            packed = {i.pack_of_item_id for i in items} - {None}
            if len(packed) < 2 and len(alone) >= 4:
                self.do_join(of=alone)          # not one more on the same single
            elif len(alone) < 4:
                self.do_add()
            elif len(items) > 12:
                self.do_delete()
            elif len(bills) > 7:
                self.do_drop()
            elif len(waiting) < 2:
                self.enter(verify=False)
            elif len(bills) - len(waiting) < 2:
                self.do_verify()
            elif len(last_counts(db.session, self.sid, {int(i.id) for i in items})) < 2:
                self.do_count()
            else:
                return
        raise AssertionError("never ready")

    def step(self, do: str | None = None) -> str:
        from api.Modules.Catalog.Services.errors import CatalogConflictError
        self.clock.now += timedelta(minutes=self.dice.choice([1, 30, 300, 1500]))
        do = do or self.dice.choice([
            "bill", "bill", "bill", "verify", "verify", "correct", "count", "count",
            "type", "words", "recode", "join", "part", "sell", "sell", "sell",
            "price", "file", "delete", "delete", "add", "add", "drop",
            "pay", "vendor", "date", "units",
        ])
        self.near, self.now_at = self.now_at, (set(), set())
        try:
            getattr(self, f"do_{do}")()
        except NothingToDo:
            assert not self.sure, f"{do}: nothing to do"
            return f"{do} (nothing)"
        except CatalogConflictError as why:
            db.session.rollback()
            assert do in MAY_REFUSE and not self.sure, f"{do}: {why}"
            return f"{do} (refused)"
        self.typed()
        self.on_the_books()
        self.on_the_shelves()
        for item_id, one in self.seen().items():
            assert one["cost by day"][0] == one["cost"], ("today", item_id)
        self.found()
        self.on_every_day()
        return do


@pytest.mark.parametrize("seed", _seeds())
def test_products_and_invoices_never_harm_each_other(seed, clock):
    with db_session():
        shop, done = Shop(seed, clock), []
        for _ in range(30):
            try:
                done.append(shop.step())
            except AssertionError as fault:
                raise AssertionError(f"store {seed}, after {done}: {fault}") from fault


STEPS = sorted(name[3:] for name in vars(Shop) if name.startswith("do_"))


WALKS = 12      # as many stores share the pairs, so none grows large


def _pairs(seed: int, part: int) -> list[tuple[str, str]]:
    pairs = [(a, b) for a in STEPS for b in STEPS]
    random.Random(seed).shuffle(pairs)
    return pairs[part::WALKS]


def test_no_two_steps_are_left_out():
    assert len(STEPS) == 19
    assert {pair for part in range(WALKS) for pair in _pairs(0, part)} == {
        (a, b) for a in STEPS for b in STEPS}


@pytest.mark.parametrize("seed", _seeds() if "VERIFY_SEEDS" in os.environ else [0])
@pytest.mark.parametrize("part", range(WALKS))
def test_whatever_is_done_after_whatever(part, seed, clock):
    """Nothing is left to chance here: every thing one can do to a
    product or an invoice, right after every other one, mostly to the
    same one. Neither may have nothing to do, nor be refused."""
    with db_session():
        shop, done = Shop(1000 * seed + part, clock), []
        shop.sure, shop.codes = True, CODES
        for pair in _pairs(seed, part):
            try:
                shop.ready()
                for do in pair:
                    done.append(shop.step(do))
            except AssertionError as fault:
                raise AssertionError(
                    f"part {part}, {pair} after {done}: {fault}") from fault


# ── The days gone by ───────────────────────────────────────


@pytest.fixture
def shop(clock):
    with db_session():
        yield Shop(1, clock)


def _line(item, cost, quantity=1):
    return {"item_id": int(item.id), "quantity": quantity, "unit_cost": cost}


def _bill(shop, back, item, cost, *more, verify=True):
    """An invoice of so many days back; ``more`` = its other lines."""
    from api.Modules.Catalog.Services.invoices import create_invoice
    shop.number += 1
    return int(shop.save(
        lambda f: create_invoice(db.session, shop.sid, f, created_by=None),
        vendor_id=shop.vendor, invoice_number=str(shop.number),
        invoice_date=shop.clock.today - timedelta(days=back), verify=verify,
        lines=[_line(item, cost), *more],
    ).invoice.id)


def _made(shop, code, **fields):
    from api.Modules.Catalog.Services.items import create_item
    item = create_item(db.session, shop.sid, {
        "pos_code": code, "name": code, "price": 50, **fields})
    db.session.commit()
    shop.typed()
    return item


def _by_day(shop, item):
    """What it cost, the oldest of nine days first."""
    return shop.seen()[int(item.id)]["cost by day"][::-1]


def _pack(shop):
    one = _made(shop, "1")
    return one, _made(shop, "2", pack_of_item_id=one.id, pack_units=10)


def test_an_invoice_verified_late_says_what_it_cost_from_its_date(shop):
    item = _made(shop, "1", cost=1)
    shop.clock.now += timedelta(days=5)
    bill = _bill(shop, 1, item, 1.5, verify=False)
    shop.clock.now += timedelta(days=4)
    shop.change(bill, verify=True)
    # Its own date was five days ago.
    assert _by_day(shop, item) == [100] * 3 + [150] * 6


def test_a_cost_typed_before_the_paper_came_is_older_than_it(shop):
    """The can was typed in on Monday, the paper of last Friday is
    verified on Wednesday: from Wednesday on it costs what that says."""
    item = _made(shop, "1", cost=1)
    shop.clock.now += timedelta(days=2)
    _bill(shop, 5, item, 1.5)
    assert _by_day(shop, item) == [150] * 6 + [100] * 2 + [150]
    # Typed after the paper, it is the person's.
    shop.clock.now += timedelta(hours=1)
    shop.update(item, cost=1.4)
    assert _by_day(shop, item)[-1] == 140


@pytest.mark.parametrize("then", ["deleted", "amount", "earlier", "later"])
def test_a_wrong_cost_is_the_persons_to_correct(shop, then):
    """The single at ten times what it cost: whatever is done to the
    invoice, the price book stays till somebody types the right one."""
    one, ten = _pack(shop)
    shop.update(one, cost=6)
    shop.clock.now += timedelta(days=6)
    bill = _bill(shop, 4, one, 70.0)
    shop.clock.now += timedelta(days=1)
    today = shop.clock.today
    if then == "deleted":
        shop.drop(bill)
    elif then == "amount":
        shop.change(bill, lines=[_line(one, 7.0)], verify=True)
    else:
        shop.change(bill, verify=True, invoice_date=today - timedelta(
            days=7 if then == "earlier" else 1))
    assert _by_day(shop, one) == [600] * 3 + [7000] * 6
    assert _by_day(shop, ten) == [6000] * 3 + [70000] * 6
    # Typed on either, it is right on both from today on.
    shop.update(ten, cost=65)
    assert (_by_day(shop, one)[-2:], _by_day(shop, ten)[-2:]) == (
        [7000, 650], [70000, 6500])


@pytest.mark.parametrize("deleted", [False, True])
def test_a_code_that_turns_out_to_be_an_item_of_the_same_invoice(shop, deleted):
    """One of it is in the stock since the first Verify. Three more were
    scanned under a code nobody knew, and that code is given to it: only
    those three are new. Deleted meanwhile, they make it anew."""
    from api.Modules.Catalog.Services.items import delete_item
    from api.Modules.Catalog.Services.stock import count_item
    item = _made(shop, "12", cost=1)
    shop.counts[int(item.id)] = Counted(shop.clock(), shop.clock.today, 10)
    count_item(db.session, item, 10, by_name="x", at=shop.clock.now)
    db.session.commit()
    shop.clock.now += timedelta(days=1)
    bill = _bill(shop, 0, item, 7.0)
    shop.change(bill, lines=[_line(item, 7.0), {
        "new_code": "13", "description": "Can", "new_price": 9,
        "new_department_id": shop.departments[0], "quantity": 3, "unit_cost": 2.0}])
    shop.update(item, pos_code="13")
    if deleted:
        delete_item(db.session, shop.sid, int(item.id))
        db.session.commit()
        del shop.counts[int(item.id)]
    shop.change(bill, verify=True)
    now = shop.seen()[int(item.id)]
    assert (now["live"], now["cost"]) == (True, 200)
    assert now["on hand"] == (None if deleted else 10 + 1 + 3)


@pytest.mark.parametrize("parted", [False, True])
def test_an_older_invoice_verified_late_does_not_change_today(shop, parted):
    """The single's waits; the carton's of later on is verified. Parted
    or not, today's cost is the later one's."""
    one, ten = _pack(shop)
    old = _bill(shop, 7, one, 1.0, verify=False)
    _bill(shop, 2, ten, 20.0)
    if parted:
        shop.update(ten, pack_of_item_id=None)
    shop.change(old, verify=True)
    # What the single cost since came with the carton: that one's invoice
    # is not on it any more, but the cost it left is.
    assert _by_day(shop, one) == [100] * 6 + [200] * 3
    assert ten.cost_cents == 2000


def test_a_cartons_paper_from_before_it_was_one_holds_no_single_back(shop):
    """Bought on their own first, the carton last; then they are linked,
    and a paper of the can between the two is typed in late: it is the
    newest one of the can, so today's cost of both."""
    one, ten = _made(shop, "1"), _made(shop, "2")
    _bill(shop, 7, one, 1.0)
    _bill(shop, 2, ten, 30.0)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert ten.cost_cents == 1000
    _bill(shop, 5, one, 1.2)
    assert _by_day(shop, one) == [100] * 3 + [120] * 6
    assert _by_day(shop, ten) == [1200] * 6 + [3000] * 2 + [1200]
    assert (one.cost_cents, ten.cost_cents) == (120, 1200)


def test_an_older_paper_leaves_the_today_of_a_carton_linked_as_it_was(shop):
    """The carton cost ten cans already when it was linked, so nothing
    was noted: the older paper still says its own days only."""
    one, ten = _made(shop, "1"), _made(shop, "2")
    _bill(shop, 8, ten, 10.0)
    _bill(shop, 2, one, 1.0)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    _bill(shop, 5, one, 1.2)
    assert _by_day(shop, one) == [120] * 6 + [100] * 3
    assert _by_day(shop, ten) == [1000] * 3 + [1200] * 5 + [1000]
    assert (one.cost_cents, ten.cost_cents) == (100, 1000)


@pytest.mark.parametrize("how, today", [
    ("linked to a single without a cost", 300), ("moved to another single", 300),
    ("linked to a single that has one", 100), ("less than half a cent a piece", 0),
])
def test_a_cartons_newer_paper_is_newer_than_its_older_one(shop, how, today):
    """Old papers are typed in any order: what the carton cost by its own
    newer one stays, whoever it was linked to in between."""
    one = _made(shop, "1", cost=1 if "has one" in how else None)
    if "piece" in how:
        ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=500)
        _bill(shop, 2, ten, 2.0)
        _bill(shop, 5, ten, 1.5)
        assert (one.cost_cents or 0, ten.cost_cents) == (today, 200)
        return
    first = _made(shop, "3")
    ten = _made(shop, "2", **({"pack_of_item_id": first.id, "pack_units": 10}
                              if "moved" in how else {}))
    _bill(shop, 2, ten, 30.0)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (today, 10 * today)
    _bill(shop, 5, ten, 25.0)
    assert (one.cost_cents, ten.cost_cents) == (today, 10 * today)
    assert _by_day(shop, ten) == [2500] * 6 + [3000] * 2 + [10 * today]


@pytest.mark.parametrize("how", ["taken off", "single deleted"])
def test_what_shared_a_cost_keeps_it_on_every_day_before(shop, how):
    from api.Modules.Catalog.Services.items import delete_item
    one, ten = _pack(shop)
    late = _bill(shop, 0, ten, 10.0, verify=False)
    shop.clock.now += timedelta(days=2)
    _bill(shop, 0, one, 1.5)
    shop.clock.now += timedelta(days=1)
    shop.change(late, verify=True)
    shop.clock.now += timedelta(days=3)
    before = _by_day(shop, one), _by_day(shop, ten)
    assert before == ([100] * 4 + [150] * 5, [1000] * 4 + [1500] * 5)
    if how == "taken off":
        shop.update(ten, pack_of_item_id=None)
    else:
        delete_item(db.session, shop.sid, int(one.id))
        db.session.commit()
    assert (_by_day(shop, one), _by_day(shop, ten)) == before


def test_linking_a_carton(shop):
    """It costs what the singles in it do. A single without a cost, also
    one whose box was emptied, takes it from the carton, to the cent."""
    one, ten = _made(shop, "1", cost=5), _made(shop, "2")
    _bill(shop, 2, ten, 60.0)
    shop.clock.now += timedelta(days=1)
    shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (500, 5000)
    assert _by_day(shop, ten)[-3:] == [6000, 6000, 5000]
    other = _made(shop, "3", cost=2)
    shop.update(ten, pack_of_item_id=other.id, pack_units=12)
    assert (one.cost_cents, other.cost_cents, ten.cost_cents) == (500, 200, 2400)
    shop.update(other, cost=0)
    assert (other.cost_cents, ten.cost_cents) == (0, 0)
    single, carton = _made(shop, "4", cost=1), _made(shop, "5")
    _bill(shop, 2, carton, 38.65)
    shop.update(single, cost=0)
    shop.update(carton, pack_of_item_id=single.id, pack_units=10)
    assert (single.cost_cents, carton.cost_cents) == (387, 3865)


def test_a_carton_costs_to_the_cent_what_was_paid_for_it(shop):
    one, ten = _pack(shop)
    _bill(shop, 5, ten, 12.34)
    assert (one.cost_cents, ten.cost_cents) == (123, 1234)
    shop.update(ten, cost=12.30)
    assert (one.cost_cents, ten.cost_cents) == (123, 1230)


@pytest.mark.parametrize("how", ["a cent for a thousand", "free", "sent back"])
def test_an_invoice_that_says_no_cost_is_no_newer_one(shop, how):
    """And put right after Verify it says none either: its goods are in,
    what they cost the person types on the item's page."""
    item = _made(shop, "1")
    _bill(shop, 3, item, 2.0)
    bill = _bill(shop, 1, item, 1.0, verify=False)
    shop.change(bill, verify=True, lines=[{
        "a cent for a thousand": {
            **_line(item, 0.01), "buy_unit": "case", "units_per_case": 1000},
        "free": _line(item, 0),
        "sent back": {**_line(item, 9.0), "is_return": True}}[how]])
    assert item.cost_cents == 200
    _bill(shop, 2, item, 2.1)
    assert item.cost_cents == 210
    shop.change(bill, verify=True, lines=[_line(item, 2.5)])
    assert _by_day(shop, item)[-4:] == [200, 210, 210, 210]


@pytest.mark.parametrize("first, costs", [("single", (250, 2500)), ("carton", (900, 9000))])
def test_a_carton_added_to_the_invoice_of_its_single_says_its_cost(shop, first, costs):
    """Or the single to the carton's: what is new on it is said last, and
    is for both."""
    one, ten = _pack(shop)
    lines = {"single": _line(one, 1.9, 10), "carton": _line(ten, 20)}
    later = {"single": _line(ten, 25), "carton": _line(one, 9, 5)}[first]
    bill = _bill(shop, 2, one, 1, verify=False)
    shop.change(bill, lines=[lines[first]], verify=True)
    shop.change(bill, lines=[lines[first], later], verify=True)
    assert (one.cost_cents, ten.cost_cents) == costs


def test_an_item_added_again_by_hand_is_a_new_one_for_an_older_invoice(shop):
    """No invoice of its life before holds that one's cost back."""
    from api.Modules.Catalog.Services.items import delete_item
    item, new = _made(shop, "1"), _made(shop, "2", cost=3)
    _bill(shop, 2, item, 5.0)
    delete_item(db.session, shop.sid, int(item.id))
    db.session.commit()
    again = _made(shop, "1", cost=3)
    shop.said.again(int(again.id))
    assert (again.id, again.cost_cents) == (item.id, 300)
    _bill(shop, 4, again, 2.0, _line(new, 2.0))
    assert (again.cost_cents, new.cost_cents) == (200, 200)


def test_an_emptied_cost_is_filled_by_the_next_invoice(shop):
    """Not by the one that said it before; an older one does, too."""
    item = _made(shop, "1")
    bill = _bill(shop, 1, item, 2.0)
    shop.update(item, cost=0)
    shop.change(bill, lines=[_line(item, 2.5)], verify=True)
    assert item.cost_cents == 0
    _bill(shop, 4, item, 1.5)
    assert item.cost_cents == 150


def test_saving_it_again_and_again_adds_nothing(shop):
    from api.Modules.Catalog.Models import ItemCost
    one, ten = _pack(shop)
    shop.update(one, cost=1)
    bill = _bill(shop, 3, one, 1.5)
    kept = db.session.query(ItemCost).count()
    for n in range(6):
        shop.clock.now += timedelta(hours=1)
        shop.change(bill, lines=[_line(one, 1.5 + n / 100)], verify=bool(n % 3))
        shop.change(bill, verify=n % 2 == 0)
        assert db.session.query(ItemCost).count() == kept
        assert (one.cost_cents, ten.cost_cents) == (150, 1500)


def test_years_of_invoices_do_not_make_it_slow(shop):
    from api.Modules.Catalog.Models import ItemCost
    from api.Modules.Catalog.Services.invoices import create_invoice
    one, ten = _pack(shop)
    db.session.add_all(ItemCost(
        store_id=shop.sid, item_id=item.id, cost_cents=100 + n % 7,
        from_date=shop.clock.today - timedelta(days=n), set_at=shop.clock.now,
    ) for n in range(1, 2000) for item in (one, ten))
    db.session.commit()
    read: list[object] = []

    def note(row: object, _context: object) -> None:
        read.append(row)

    event.listen(ItemCost, "load", note)
    start = time.monotonic()
    # (Not `_bill`: the hand count reads every cost there is.)
    create_invoice(db.session, shop.sid, {
        "vendor_id": shop.vendor, "invoice_number": "1", "verify": True,
        "invoice_date": shop.clock.today, "lines": [_line(one, 1.25)],
    }, created_by=None)
    db.session.commit()
    event.remove(ItemCost, "load", note)
    assert (one.cost_cents, ten.cost_cents) == (125, 1250)
    assert time.monotonic() - start < 3
    # Not the years before its day: 20 items with 10,000 invoices behind
    # them took Verify over a second (2026-12-28).
    assert len(read) < 20
