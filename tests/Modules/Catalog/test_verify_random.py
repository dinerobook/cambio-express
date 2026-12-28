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
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tests._app import db, db_session

TEXAS = ZoneInfo("America/Chicago")
# Singles in one of each item: 1 is a single, 2 its carton, 3 alone.
HOLDS = {1: 1, 2: 10, 3: 1}
SHELF = {1: 1, 2: 1, 3: 3}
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


# (From which day, when it was said, the invoice or None for a person, what.)
Word = tuple[date, datetime, "int | None", int]
Live = dict[int, tuple[date, datetime, int]]     # verified invoice → its age


class Said:
    """Whatever was said of what an item costs, word for word."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.words: dict[int, list[Word]] = {}

    def say(self, item: int, cents: int, who: int | None = None, *,
            day: date | None = None, at: datetime | None = None) -> None:
        self.words.setdefault(item, []).append(
            (day or self.clock.today, at or self.clock.now, who, cents))

    def paper(self, item: int, bill: int, cents: int, live: Live) -> None:
        """An invoice was compared: it says it once, from its own date."""
        self.words[item] = [w for w in self.words.get(item, []) if w[2] != bill]
        day, first, _ = live[bill]
        self.say(item, cents, bill, day=day, at=first)

    def age(self, day: date, first: datetime, bill: int) -> tuple:
        """From its own date on. Compared sooner than that: somebody had
        the paper that day, so from then on."""
        return min(day, _day(first)), first, bill

    def leave(self, bill: int, live: Live, items=None, *, for_good: bool) -> None:
        """It says nothing any more. What costs today what it said, the
        store says from now on."""
        for item in [i for i in self.words if items is None or i in items]:
            if bill in live:    # it said so the day it was compared, too
                for day, at in ((_day(live[bill][1]), live[bill][1]), (None, None)):
                    now = self.on(day or self.clock.today, item, live)
                    if now and now[2] == bill:
                        self.say(item, now[3], bill, day=day, at=at)
            if for_good:
                self.words[item] = [
                    (d, at, None if who == bill else who, what)
                    for d, at, who, what in self.words[item]]

    def on(self, day: date, item: int, live: Live) -> Word | None:
        """The word that holds on a day: the newest invoice's, unless the
        store said its own after that one was compared. What it said
        before, on a day the goods were there, held until then."""
        words = sorted(self.words.get(item, []), key=lambda w: w[:2])
        till = [w for w in words if w[0] <= day]
        papers = [w for w in till if w[2] in live]
        own = [w for w in till if w[2] not in live]
        if not papers or not own:
            return (papers or own or [None])[-1]
        (since, compared, *_), typed = papers[-1], own[-1]
        if typed[0] < since or (typed[0] == since and typed[1] < compared):
            return papers[-1]
        stands = typed[1] > compared or day < _day(compared)
        return typed if typed[3] and stands else papers[-1]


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
    # Item → when the person said its goods came after the count (None:
    # they were on the shelf). An item not here was never asked about.
    said: dict[int, datetime | None] = field(default_factory=dict)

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
        self.said = Said(clock)
        # Item → day → what it cost. Only a cost typed and an invoice that
        # was compared write here, so nothing else may move a day.
        self.cost: dict[int, dict[date, int]] = {n: {} for n in HOLDS}
        # Item → its case (holds, price, discount).
        self.case: dict[int, tuple] = {n: (None, None, None) for n in HOLDS}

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

    def costs_on(self, item: int, day: date) -> int:
        """A day nothing was written for costs what the one before did."""
        known = [d for d in self.cost[item] if d <= day]
        return self.cost[item][max(known)] if known else 0

    def type_cost(self, item: int, cents: int) -> None:
        """A person types a cost: its carton or single costs as much for
        one. The same as it was is nothing said."""
        for n in HOLDS:
            if SHELF[n] == SHELF[item]:
                costs = int(cents * HOLDS[n] / HOLDS[item] + 0.5)
                self.said.say(n, costs)
                self.cost[n][self.clock.today] = costs

    def live(self) -> Live:
        return {b.id: self.age(b) for b in self.bills.values() if b.verified}

    def costs(self, bill: Bill, before: Live) -> None:
        """A paper was compared: every day costs what was said of it. A
        single and its carton always go together."""
        for shelf in set(SHELF.values()):
            here = [n for n in HOLDS if SHELF[n] == shelf]
            got = [x for x in bill.lines if SHELF[x["item"]] == shelf and not x["back"]]
            cents = sum(x["cents"] for x in got)
            units = sum(x["n"] * x["case"] * HOLDS[x["item"]] for x in got)
            one = {n: int(cents * HOLDS[n] / units + 0.5) if units else 0 for n in here}
            these = [n for n in here if one[n]]
            self.said.leave(bill.id, before | {bill.id: self.age(bill)},
                            set(here) - set(these), for_good=True)
            for n in these:
                self.said.paper(n, bill.id, one[n], self.live())
            for n in these:
                for back in range(DAYS):
                    day = self.clock.today - timedelta(days=back)
                    word = self.said.on(day, n, self.live())
                    self.cost[n][day] = word[3] if word else 0
            self.cases(bill, these, got, cents, units)

    def age(self, bill: Bill) -> tuple:
        return self.said.age(bill.day, bill.first, bill.id)

    def stops(self, bill: Bill, live: Live) -> None:
        """Undone, or changed and not compared again yet."""
        self.said.leave(bill.id, live, for_good=False)
        bill.verified = False

    def cases(self, bill, these, got, cents, units) -> None:
        """The case is as on the newest paper it was bought by the case
        on, whoever said the cost."""
        for n in these:
            cased = [x for x in got if x["item"] == n and x["case"] > 1 and x["each"]]
            if cased and not any(
                b.verified and self.age(b) > self.age(bill) and any(
                    x["item"] == n and x["case"] > 1 and x["cents"] and not x["back"]
                    for x in b.lines) for b in self.bills.values()
            ):
                size, each = cased[-1]["case"], cased[-1]["each"]
                paid = int(cents * size * HOLDS[n] / units + 0.5)
                self.case[n] = (
                    size, max(paid, each), each - paid if paid < each else None)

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
        before, bill.verified = self.live(), True
        if bill.first is None:
            bill.first = now
        self.costs(bill, before)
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
            live = paper.live()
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
                paper.stops(bill, live)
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
                paper.stops(bill, paper.live())
                bill.first, bill.said = None, {}
            paper.stops(bill, paper.live())
        elif do == "delete":
            delete_invoice(db.session, sid, bill.id)
            db.session.commit()
            paper.said.leave(bill.id, paper.live(), for_good=True)
            del paper.bills[bill.id]
        elif do == "count":
            n, left = dice.choice(list(HOLDS)), dice.randint(0, 90)
            count_item(db.session, db.session.get(PriceBookItem, ids[n]), left,
                       by_name="Sam")
            db.session.commit()
            paper.counts[SHELF[n]] = (left, clock.today, clock.now)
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
            # The same again is nothing typed.
            if cents != paper.costs_on(n, clock.today):
                paper.type_cost(n, cents)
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
            for back in range(DAYS):
                day = clock.today - timedelta(days=back)
                held = cost_in_force(db.session, ids[n], day)
                assert int(held.cost_cents if held else 0) == paper.costs_on(n, day), (
                    "cost", n, day, where)
            assert cost == paper.costs_on(n, clock.today), ("today", n, where)
            assert (
                item.case_size, item.case_cost_cents, item.case_discount_cents,
            ) == paper.case[n], ("case", n, where)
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
    """The last count of a shelf (its single item's)."""
    at: datetime
    day: date
    quantity: int


@dataclass
class Goods:
    """What one invoice put away when it was verified."""
    # Item → whose shelf it went on, and how many single ones it is.
    on: dict[int, tuple[int, int]] = field(default_factory=dict)
    # Shelf → when the person said they came after its count (None: they
    # were there, or nobody had to be asked).
    after: dict[int, datetime | None] = field(default_factory=dict)
    verified: int = 0       # how often


@dataclass
class Sold:
    item: int
    shelf: int
    quantity: int
    units: int
    at: datetime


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
        # The notebook: shelf → its count, invoice → its goods, the sales.
        self.counts: dict[int, Counted] = {}
        self.goods: dict[int, Goods] = {}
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
        days = [self.clock.today - timedelta(days=n) for n in range(9)]
        out = {}
        for item in self.items().values():
            stock = stock_of(db.session, self.sid, item) if item.is_active else None
            out[int(item.id)] = {
                "live": item.is_active, "price": item.price_cents,
                "cost": item.cost_cents, "to check": int(item.id) in to_check,
                "case": (item.case_size, item.case_cost_cents, item.case_discount_cents),
                "on hand": stock.on_hand if stock else None,
                "cost by day": [next((
                    cents for since, cents in reversed(costs.get(int(item.id), []))
                    if since <= day), None) for day in days],
            }
        return out

    def came(self) -> dict[int, float]:
        """What verified invoices brought to each shelf since it was
        counted, what went back taken off."""
        came = dict.fromkeys(self.counts, 0.0)
        for bill in self.invoices() if came else ():
            if bill.verified_at is None or bill.invoice_date > self.clock.today:
                continue
            goods = self.goods[int(bill.id)]
            for line in bill.lines:
                shelf, units = goods.on[int(line.item_id)]
                if (count := self.counts.get(shelf)) is None:
                    continue
                after = goods.after[shelf]
                if bill.invoice_date > count.day or (
                    bill.invoice_date == count.day
                    and after is not None and after > count.at
                ):
                    pieces = line.quantity * units
                    if line.buy_unit == "case":
                        pieces *= line.units_per_case
                    came[shelf] += -pieces if line.is_return else pieces
        return came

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
        was = {int(b.id): (b.invoice_date, b.verified_at) for b in self.invoices()}
        live = self.live()
        gone = {int(i.id) for i in self.items().values() if not i.is_active}
        asked, said = 0, False
        try:
            saved = write(fields)
        except CountQuestion as question:
            db.session.rollback()
            asked, said = question.more + 1, self.dice.random() < .5
            saved = write({**fields, "came_after_count": said})
        db.session.commit()
        day, counted = was.get(int(saved.invoice.id), (None, None))
        assert asked == self.put_away(
            saved, said, gone, moved=day != saved.invoice.invoice_date,
            undone=counted is not None and fields.get("verify") is False), "asked"
        for i in gone:          # brought back, it is a new one: no cost
            if next(x for x in self.items().values() if x.id == i).is_active:
                self.said.say(i, 0)
                self.cost[i] = 0
        self.on_the_items(saved, live)
        self.on_the_shelves()
        self.on_the_books()
        return saved

    def put_away(
        self, saved, said: bool, gone: set[int], *, moved: bool, undone: bool,
    ) -> int:
        """Into the notebook: goods go on a shelf the first time their
        invoice is verified and stay on it, whatever is done to the item,
        the date or the other lines. A deleted item (``gone``) this save
        made again is a new one, on a shelf of its own. How many shelves
        were counted on its date, and nobody said yet whether these came
        before or after?"""
        bill = saved.invoice
        goods = self.goods.setdefault(int(bill.id), Goods())
        if undone and goods.verified == 1:      # as if it never was
            self.goods[int(bill.id)] = Goods()
            return 0
        items = {int(x.item_id): x.item for x in bill.lines if x.item_id is not None}
        goods.on = {i: where for i, where in goods.on.items() if i in items
                    and not (i in gone and items[i].is_active)}
        still = {} if moved else goods.after
        goods.after = {s: still[s] for s, _ in goods.on.values() if s in still}
        if not saved.verified_now:
            return 0
        goods.verified += 1
        for item_id, item in items.items():
            goods.on.setdefault(item_id, (
                (int(item.pack_of_item_id), int(item.pack_units))
                if item.pack_of_item_id else (item_id, 1)))
        asked = 0
        for shelf in {s for s, _ in goods.on.values()} - set(goods.after):
            count = self.counts.get(shelf)
            that_day = count is not None and count.day == bill.invoice_date
            goods.after[shelf] = self.clock.now if that_day and said else None
            asked += that_day
        return asked

    def costs(self) -> dict[int, int]:
        return {int(i.id): int(i.cost_cents or 0) for i in self.items().values()}

    def live(self) -> Live:
        """Invoice → its age, of those that count."""
        return {int(b.id): self.said.age(b.invoice_date, b.first_verified_at, int(b.id))
                for b in self.invoices() if b.verified_at is not None}

    def typed(self) -> None:
        """What costs something else since we last looked, and by no
        invoice: the store said so, of the whole family. A carton that
        only follows its single says nothing of that one."""
        now, items = self.costs(), self.items().values()
        new = {i for i, cents in now.items() if cents != self.cost.get(i, 0)}
        for item in items:
            size, root = self.holds(item), int(item.pack_of_item_id or item.id)
            mine = new & set(size)
            follows = root not in new and all(now[i] == now[root] * size[i] for i in mine)
            if mine and (item.id in new or not follows):
                self.said.say(int(item.id), now[int(item.id)])
        self.cost = now

    def drop(self, bill: int) -> None:
        """An invoice deleted: what it said is the store's own now."""
        from api.Modules.Catalog.Services.invoices import delete_invoice
        self.typed()
        live = self.live()
        delete_invoice(db.session, self.sid, bill)
        db.session.commit()
        self.said.leave(bill, live, for_good=True)
        del self.goods[bill]

    def on_paper(self, bill) -> dict[int, dict[int, int]]:
        """Single → what the invoice says each of its family costs. The
        free ones make the paid ones cheaper."""
        out: dict[int, dict[int, int]] = {}
        lines = [x for x in bill.lines if not x.is_return and x.item is not None]
        for root in {int(x.item.pack_of_item_id or x.item_id) for x in lines}:
            size = next(self.holds(x.item) for x in lines
                        if (x.item.pack_of_item_id or x.item_id) == root)
            here = [x for x in lines if x.item_id in size]
            cents = sum(x.line_total_cents for x in here)
            units = sum(x.quantity * (x.units_per_case if x.buy_unit == "case" else 1)
                        * size[x.item_id] for x in here)
            paper = {i: c for i, n in size.items() if (c := int(cents * n / units + .5))}
            if paper:
                out[root] = paper
        return out

    def on_the_items(self, saved, before: Live) -> None:
        """What a verified invoice says its items cost, by hand. Nothing
        else than Verify moves a cost."""
        bill, was, now = int(saved.invoice.id), self.cost, self.costs()
        if not saved.verified_now:
            if bill in before and saved.invoice.verified_at is None:
                self.said.leave(bill, before, for_good=False)
            assert now == {**was, **{i: 0 for i in now if i not in was}}, "costs moved"
            self.cost = now
            return
        paper = self.on_paper(saved.invoice)
        told = {i for family in paper.values() for i in family}
        self.said.leave(bill, before | {bill: self.live()[bill]},
                        set(self.said.words) - told, for_good=True)
        for family in paper.values():
            self.said_of(bill, family, was, now)
        assert {i: c for i, c in now.items() if i in was and i not in told} == {
            i: c for i, c in was.items() if i not in told}, "not on it"
        self.cost = now

    def said_of(self, bill: int, paper: dict[int, int], was, now) -> None:
        """One family of an invoice: whoever says what a single costs says
        it for its cartons too."""
        size = {i: int(x.pack_units) if x.pack_of_item_id else 1
                for x in self.items().values() if (i := int(x.id)) in paper}
        root, today, live = min(size, key=lambda i: (size[i], i)), self.clock.today, self.live()
        before = self.said.on(today, root, live)
        for i, cents in paper.items():
            self.said.paper(i, bill, cents, live)
        word = self.said.on(today, root, live)
        assert now[root] == word[3], ("the single", root, word, was, now)
        for i in paper.keys() - {root}:
            if word == before and word[2] != bill and was.get(i):
                assert now[i] == was[i], ("nothing new was said", i, was, now)
            elif word[2] == bill:
                assert now[i] == paper[i], ("to the cent", i, now, paper)
            else:
                assert abs(now[i] * size[root] - word[3] * size[i]) * 2 <= (
                    size[i] + size[root]), ("a carton and its single", size, now)
            if self.said.on(today, i, live)[2:] != (word[2], now[i]):
                self.said.say(i, now[i], word[2], at=max(word[1], max(
                    w[1] for w in self.said.words[i])))

    def on_the_shelves(self) -> None:
        """How many are left: what was counted, and since then what came
        and what was sold."""
        now, came = self.seen(), self.came()
        for item in self.items().values():
            shelf = int(item.pack_of_item_id or item.id)
            if item.is_active and (count := self.counts.get(shelf)) is not None:
                sold = sum(x.quantity * x.units for x in self.sales
                           if x.shelf == shelf and x.at > count.at)
                assert now[int(item.id)]["on hand"] == pytest.approx(
                    count.quantity + came[shelf] - sold), ("on hand", int(item.id))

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
        """Verified, then undone or deleted: its goods are off the shelf
        again and it costs nothing. The price book stays as it is: what
        is wrong there is the person's to correct."""
        before, cost = self.seen(), self.goods_cost()
        bill = self.enter(verify=True)
        left = self.seen()
        # The price of an item it made was typed on it.
        for item_id, one in left.items():
            if one["live"] and not before.get(item_id, {"live": False})["live"]:
                assert one["to check"] == (one["cost"] >= one["price"] > 0)
        undone = self.dice.random() < .6
        if undone:
            self.change(bill, verify=False)
        else:
            self.drop(bill)
        now = self.seen()
        for item_id, one in left.items():
            was = before.get(item_id)
            assert now[item_id] == {
                **one, "on hand": was["on hand"] if was and was["live"] else None}
        assert self.goods_cost() == cost
        if undone:
            self.verify(bill)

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
        asked about, whatever was said of the old one: at once, or when
        it is verified after a plain save."""
        from api.Modules.Catalog.Models import PurchaseInvoice
        bill = self.any_invoice()
        row = db.session.get(PurchaseInvoice, bill)
        shelves = {
            self.goods[bill].on.get(int(x.item_id), (x.item.pack_of_item_id or x.item_id,))[0]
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

    def do_undo(self) -> None:
        self.change(self.any_invoice(
            only=lambda b: b.verified_at is not None), verify=False)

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
            {"paid_on": self.clock.today, "paid_how": "check", "check_number": "7"})[0]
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
        self.link(carton, single, units)
        self.counts.pop(int(carton.id), None)
        now = self.seen()
        assert now[single_id]["on hand"] == before["on hand"]
        # What the singles in it cost, or the other way round.
        assert (now[single_id]["cost"], now[int(carton.id)]["cost"]) == (
            (before["cost"], before["cost"] * units) if before["cost"]
            else (int(own / units + .5), own))

    def link(self, carton, single, units: int) -> None:
        """A single without a cost takes the carton's: from the invoice
        that said it, else the store says so now."""
        self.typed()
        i, live, bare = int(carton.id), self.live(), not single.cost_cents
        had = {n: list(words) for n, words in self.said.words.items()}
        word = self.said.on(self.clock.today, i, live)
        self.update(carton, pack_of_item_id=int(single.id), pack_units=units)
        if bare and carton.cost_cents:      # nobody typed the carton's
            self.said.words[i] = had[i]
        if bare and carton.cost_cents and word[2] in live:
            said = [w for w in had[i] if w[2] in live]
            bills = {w[2] for w in said}
            for n, holds in self.holds(carton).items():
                self.said.words[n] = had[i] if n == i else [
                    w for w in had.get(n, []) if w[2] not in bills
                ] + [(day, at, who, int(cents * holds / units + .5))
                     for day, at, who, cents in said]

    def says_again(self, root: int) -> None:
        """A carton holds another number: each invoice says anew what one
        costs. One the store typed since stays, and so many of it."""
        now, live = self.seen(), self.live()
        family = self.holds(next(i for i in self.items().values() if i.id == root))
        for bill in self.invoices():
            if int(bill.id) in live and any(
                w[2] == bill.id for w in self.said.words.get(root, [])):
                for i, cents in self.on_paper(bill).get(root, {}).items():
                    self.said.paper(i, int(bill.id), cents, live)
        word = self.said.on(self.clock.today, root, live)
        cost = {i: now[i]["cost"] for i in family}
        assert cost[root] == (word[3] if word else 0), ("a new number", word, cost)
        for i, units in family.items():
            if cost[root]:
                assert abs(cost[i] - cost[root] * units) * 2 <= units + 1, (
                    "a carton of another number", family, cost)
        self.cost = self.costs()

    def do_units(self) -> None:
        """How many a carton holds was typed wrong: what came of it held
        that many. Where it sold some already, the shelf is counted anew."""
        from api.Modules.Catalog.Services.stock import count_item
        carton = self.any_item(only=lambda i: i.pack_of_item_id is not None)
        item_id, single = int(carton.id), int(carton.pack_of_item_id)
        units = self.dice.choice([n for n in (2, 10, 12) if n != carton.pack_units])
        self.update(carton, pack_units=units)
        for goods in self.goods.values():
            if goods.on.get(item_id, (0, 0))[0] == single:
                goods.on[item_id] = (single, units)
        self.says_again(single)
        if (count := self.counts.get(single)) is not None and any(
            x.item == item_id and x.at > count.at for x in self.sales
        ):
            self.counts[single] = Counted(self.clock(), self.clock.today, 50)
            count_item(db.session, carton, 50, by_name="x", at=self.clock.now)
            db.session.commit()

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
            int(item.id), shelf, n, int(item.pack_units or 1), self.clock.now))
        for other in self.items().values():
            was = before[int(other.id)]
            if was["on hand"] is not None and int(other.pack_of_item_id or other.id) == shelf:
                was["on hand"] -= n * int(item.pack_units or 1)
        assert self.seen() == before
        # Transactions says what they cost, by the same rule.
        sold = list_transaction_lines(db.session, self.sid, day, day, q=code)
        [cost] = {row["cost"] for row in sold["rows"] if row["transaction_id"] == sale.id}
        assert (cost or 0) == n * (before[int(item.id)]["cost by day"][0] or 0) / 100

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
        now = self.seen()[int(made.id)]
        assert (now["price"], now["on hand"]) == (price, None)
        assert (now["cost"], now["cost by day"][0] or 0) == (cost, cost)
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
            "price", "file", "delete", "delete", "add", "add", "undo", "drop",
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
            assert (one["cost by day"][0] or 0) == one["cost"], ("today", item_id)
        self.found()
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
    assert len(STEPS) == 20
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
    return item


def _by_day(shop, item):
    """What it cost, the oldest of nine days first."""
    return shop.seen()[int(item.id)]["cost by day"][::-1]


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
    assert before == ([None] * 2 + [100] * 2 + [150] * 5, [None] * 2 + [1000] * 2 + [1500] * 5)
    if how == "taken off":
        shop.update(ten, pack_of_item_id=None)
    else:
        delete_item(db.session, shop.sid, int(one.id))
        db.session.commit()
    assert (_by_day(shop, one), _by_day(shop, ten)) == before


def test_an_invoice_verified_late_says_what_it_cost_from_its_date(shop):
    item = _made(shop, "1")
    bill = _bill(shop, 1, item, 1.5, verify=False)
    shop.clock.now += timedelta(days=4)
    shop.change(bill, verify=True)
    # Its own date was five days ago.
    assert _by_day(shop, item) == [None] * 3 + [150] * 6


def _pack(shop):
    one = _made(shop, "1")
    return one, _made(shop, "2", pack_of_item_id=one.id, pack_units=10)


@pytest.mark.parametrize("then", ["undone", "deleted", "corrected"])
def test_a_wrong_cost_is_the_persons_to_correct(shop, then):
    """The single at ten times what it cost. Undone or deleted, the price
    book stays; corrected and verified again, the invoice says it anew,
    from its own date."""
    one, ten = _pack(shop)
    bill = _bill(shop, 4, one, 70.0)
    shop.clock.now += timedelta(days=1)
    if then == "undone":
        shop.change(bill, verify=False)
    elif then == "deleted":
        shop.drop(bill)
    else:
        shop.change(bill, lines=[_line(one, 7.0)], verify=True)
    cents = 700 if then == "corrected" else 7000
    assert _by_day(shop, one)[-6:] == [cents] * 6
    assert _by_day(shop, ten)[-6:] == [cents * 10] * 6
    # Typed on either, it is right on both from today on.
    shop.update(ten, cost=65)
    assert (_by_day(shop, one)[-2:], _by_day(shop, ten)[-2:]) == (
        [cents, 650], [cents * 10, 6500])


@pytest.mark.parametrize("parted", [False, True])
def test_an_older_invoice_verified_late_does_not_change_today(shop, parted):
    """The single's waits; the carton's of later on is verified. Parted
    or not, today's cost is the later one's."""
    one, ten = _pack(shop)
    old = _bill(shop, 7, one, 1.0, verify=False)
    new = _bill(shop, 2, ten, 20.0)
    if parted:
        shop.update(ten, pack_of_item_id=None)
    shop.change(old, verify=True)
    assert _by_day(shop, one)[-8:] == [100] * 5 + [200] * 3
    assert one.cost_cents == 200
    # The carton's corrected is the carton's: what the single cost stays.
    shop.change(new, lines=[_line(ten, 30.0)], verify=True)
    assert _by_day(shop, ten)[-3:] == [3000] * 3
    assert _by_day(shop, one)[-3:] == ([200] * 3 if parted else [300] * 3)


def test_a_carton_moved_to_another_single_costs_what_that_one_does(shop):
    """From the day it is moved; what the first one cost stays."""
    one, ten = _pack(shop)
    other = _made(shop, "3")
    _bill(shop, 2, ten, 20.0)
    bill = _bill(shop, 5, other, 4.0)
    shop.update(ten, pack_of_item_id=None)
    shop.update(ten, pack_of_item_id=other.id, pack_units=10)
    before = _by_day(shop, one)
    assert (ten.cost_cents, other.cost_cents) == (4000, 400)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, other, 5.0)
    assert (ten.cost_cents, other.cost_cents, one.cost_cents) == (5000, 500, 200)
    shop.change(bill, lines=[_line(other, 6.0)], verify=True)
    assert _by_day(shop, ten)[-7:] == [6000] * 3 + [2000] * 2 + [4000, 5000]
    assert _by_day(shop, one)[:-1] == before[1:]


# ── A single and its carton: one answer for both ───────────


def _apart(shop, **carton):
    return _made(shop, "1"), _made(shop, "2", **carton)


def _link(shop, one, ten, units=10):
    shop.link(ten, one, units)


def test_a_carton_linked_after_its_invoice_goes_with_its_single(shop):
    """Three stores of the reader's: whoever says what one costs says it
    for the other, though each has a history of its own."""
    # The single was typed since: the single's stays on both.
    one, ten = _apart(shop)
    bill = _bill(shop, 2, one, 1.0)
    shop.clock.now += timedelta(hours=1)
    shop.update(one, cost=1.2)
    _link(shop, one, ten)
    shop.change(bill, tax=1, verify=True)
    assert (one.cost_cents, ten.cost_cents) == (120, 1200)
    # The carton was bought before it was linked, and corrected after.
    one, ten = _made(shop, "3"), _made(shop, "4")
    bill = _bill(shop, 2, ten, 60.0)
    shop.clock.now += timedelta(hours=1)
    shop.update(one, cost=5)
    _link(shop, one, ten)
    shop.change(bill, tax=1, verify=True)
    assert (one.cost_cents, ten.cost_cents) == (500, 5000)
    # The carton has the newer invoice, the single's comes late.
    one, ten = _made(shop, "5"), _made(shop, "6")
    _bill(shop, 2, ten, 9.0)
    shop.update(one, cost=1)
    _link(shop, one, ten)
    assert (one.cost_cents, ten.cost_cents) == (100, 1000)
    _bill(shop, 4, one, 2.0)        # the only one that bought the single
    assert (one.cost_cents, ten.cost_cents) == (200, 2000)


@pytest.mark.parametrize("how", ["undone", "deleted"])
def test_what_a_wrong_invoice_left_is_the_stores_own_cost(shop, how):
    """The older one corrected says its own days; today's is what the
    person sees on the item, and types right."""
    item = _made(shop, "1")
    old = _bill(shop, 5, item, 1.0)
    shop.clock.now += timedelta(hours=1)
    wrong = _bill(shop, 2, item, 20.0)
    if how == "undone":
        shop.change(wrong, verify=False)
    else:
        shop.drop(wrong)
    shop.change(old, lines=[_line(item, 1.1)], verify=True)
    assert _by_day(shop, item)[-6:] == [110] * 3 + [2000] * 3
    # The next delivery says it again.
    _bill(shop, 0, item, 1.2)
    assert item.cost_cents == 120


def test_a_number_typed_wrong_leaves_what_was_paid(shop):
    """Bought as the carton: that is what a carton costs, however many it
    holds. Bought by the piece: that is what one costs."""
    one, ten = _pack(shop)
    _bill(shop, 2, ten, 20.0)
    assert one.cost_cents == 200
    shop.update(ten, pack_units=12)
    assert (one.cost_cents, ten.cost_cents) == (167, 2000)
    _bill(shop, 1, one, 2.0)
    assert ten.cost_cents == 2400
    shop.update(ten, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (200, 2000)
    # Typed together with the number, it is what the person says.
    shop.update(ten, pack_units=5, cost=15)
    assert (one.cost_cents, ten.cost_cents) == (300, 1500)
    # Sent back only, nothing was paid for it there.
    _bill(shop, 0, one, 4.0, {**_line(ten, 9.0), "is_return": True})
    shop.update(ten, pack_units=10)
    assert (one.cost_cents, ten.cost_cents) == (400, 4000)


def test_the_newest_invoice_by_the_case_says_the_case(shop):
    """An older one corrected, or one of the same day verified before,
    puts its case back over nobody's."""
    def by_case(cost, holds):
        return {**_line(item, cost), "buy_unit": "case", "units_per_case": holds}
    item = _made(shop, "1")
    old = _bill(shop, 3, item, 24.0, verify=False)
    first = _bill(shop, 1, item, 25.0, verify=False)
    second = _bill(shop, 1, item, 26.0, verify=False)
    for bill, holds in ((old, 6), (first, 12), (second, 24)):
        shop.clock.now += timedelta(minutes=1)
        shop.change(bill, lines=[by_case(24.0, holds)], verify=True)
        assert item.case_size == holds
    for bill in (old, first):
        shop.change(bill, lines=[by_case(18.0, 3)], verify=True)
        assert (item.case_size, item.case_cost_cents, item.cost_cents) == (24, 2400, 100)
    shop.change(second, lines=[by_case(30.0, 30)], verify=True)
    assert (item.case_size, item.case_cost_cents) == (30, 3000)


def test_the_leading_invoice_corrected_is_right_on_every_day(shop):
    """It took the lead back when the one after it was undone and another
    was verified: its later days are corrected with it, none of them
    falls back to what an invoice said that is gone."""
    item = _made(shop, "1")
    lead = _bill(shop, 6, item, 1.0)
    shop.clock.now += timedelta(hours=1)
    other = _bill(shop, 4, item, 3.0)
    # It turns out to be older than the first one.
    shop.change(other, invoice_date=shop.clock.today - timedelta(days=8), verify=True)
    assert _by_day(shop, item)[-9:] == [300] * 2 + [100] * 7
    shop.clock.now += timedelta(days=1)
    shop.change(lead, lines=[_line(item, 1.5)], verify=True)
    assert _by_day(shop, item)[-9:] == [300] + [150] * 8


def test_an_invoice_moved_behind_another_gives_the_lead_back(shop):
    """A date typed wrong: it led for a day. Corrected, today's cost is
    what the newest of the others says, or what a person typed after it,
    and the carton goes with it."""
    one, ten = _pack(shop)
    _bill(shop, 5, one, 1.0)
    shop.clock.now += timedelta(hours=1)
    ahead = _bill(shop, 1, one, 3.0)
    assert ten.cost_cents == 3000
    shop.change(ahead, invoice_date=shop.clock.today - timedelta(days=7), verify=True)
    assert (one.cost_cents, ten.cost_cents) == (100, 1000)
    shop.clock.now += timedelta(hours=1)
    shop.update(one, cost=1.4)
    shop.clock.now += timedelta(hours=1)
    ahead = _bill(shop, 0, one, 3.0)
    assert ten.cost_cents == 3000
    shop.change(ahead, invoice_date=shop.clock.today - timedelta(days=9), verify=True)
    assert (one.cost_cents, ten.cost_cents) == (140, 1400)


def test_an_invoice_touches_only_the_items_on_it(shop):
    """Another item's costs stay whose they are: corrected later, its own
    invoice still knows that a person typed one since."""
    one, two = _made(shop, "1"), _made(shop, "2")
    first = _bill(shop, 3, one, 1.0)
    shop.clock.now += timedelta(hours=1)
    shop.update(one, cost=1.3)
    _bill(shop, 1, two, 5.0)
    shop.change(first, lines=[_line(one, 1.1)], verify=True)
    assert _by_day(shop, one)[-4:] == [110] * 3 + [130]
    assert two.cost_cents == 500
    # Taken off it, what it said of this one stays, a cost of its own.
    second = _bill(shop, 0, one, 2.0, _line(two, 6.0))
    shop.change(second, lines=[_line(two, 6.0)], verify=True)
    shop.change(first, lines=[_line(one, 1.2)], verify=True)
    assert (one.cost_cents, two.cost_cents) == (200, 600)


# ── What readers found ─────────────────────────────────────


def _correct(shop, bill, **fields):
    """Something that changes no figure of the item."""
    shop.change(bill, verify=True, **(fields or {"tax": 1}))


def test_an_older_invoice_corrected_never_throws_the_newer_one_back(shop):
    """The carton was bought before it was linked: no word on the single."""
    one, ten = _apart(shop)
    shop.update(one, cost=1)
    shop.clock.now += timedelta(hours=1)
    older = _bill(shop, 5, one, 2.0)
    _bill(shop, 2, ten, 30.0)
    _link(shop, one, ten)
    _correct(shop, older)
    assert (one.cost_cents, ten.cost_cents) == (200, 2000)


def test_a_carton_costs_to_the_cent_what_was_paid_for_it(shop):
    one, ten = _pack(shop)
    _bill(shop, 5, ten, 12.34)
    other = _bill(shop, 2, one, 3.0)
    _correct(shop, other, invoice_date=shop.clock.today - timedelta(days=7))
    assert (one.cost_cents, ten.cost_cents) == (123, 1234)
    # Typed on the carton, too, though a single costs what it did.
    shop.clock.now += timedelta(hours=1)
    shop.update(ten, cost=12.30)
    _correct(shop, other)
    assert (one.cost_cents, ten.cost_cents) == (123, 1230)


def test_a_cost_typed_on_a_carton_stays_when_its_invoice_is_corrected(shop):
    one = _made(shop, "1")
    case = _made(shop, "2", pack_of_item_id=one.id, pack_units=24)
    bill = _bill(shop, 2, case, 15.60)
    shop.clock.now += timedelta(hours=1)
    shop.update(case, cost=15.50)           # one of them: 0.65, as before
    _correct(shop, bill)
    assert (one.cost_cents, case.cost_cents) == (65, 1550)


def test_a_carton_brings_its_invoice_to_a_single_without_a_cost(shop):
    """What was paid for the carton, corrected, is right on both; typed
    on the carton since, the person's figure is on both."""
    one, ten = _apart(shop)
    bill = _bill(shop, 2, ten, 50.0)
    shop.clock.now += timedelta(hours=1)
    _link(shop, one, ten)
    assert (one.cost_cents, ten.cost_cents) == (500, 5000)
    shop.change(bill, lines=[_line(ten, 60.0)], verify=True)
    assert (one.cost_cents, ten.cost_cents) == (600, 6000)
    one, ten = _made(shop, "3"), _made(shop, "4")
    bill = _bill(shop, 2, ten, 50.0)
    shop.clock.now += timedelta(hours=1)
    shop.update(ten, cost=55)
    _link(shop, one, ten)
    assert (one.cost_cents, ten.cost_cents) == (550, 5500)
    _correct(shop, bill)
    assert (one.cost_cents, ten.cost_cents) == (550, 5500)


def test_a_new_number_in_one_carton_moves_nothing_else_on_the_invoice(shop):
    one, ten = _pack(shop)
    other = _made(shop, "3")
    _bill(shop, 2, ten, 20.0, _line(other, 4.0))
    shop.update(other, cost=0)
    shop.update(ten, pack_units=5)
    assert (one.cost_cents, ten.cost_cents, other.cost_cents) == (400, 2000, 0)


def test_the_days_gone_by_are_the_newest_invoices(shop):
    """An older one never takes a day from a newer one: corrected to have
    the item, too, or verified late, or its cost typed over since."""
    item, else_ = _made(shop, "1"), _made(shop, "2")
    first = _bill(shop, 3, else_, 9.0)
    shop.clock.now += timedelta(minutes=1)
    _bill(shop, 3, item, 2.0)
    _correct(shop, first, lines=[_line(else_, 9.0), _line(item, 1.0)])
    assert _by_day(shop, item)[-4:] == [200] * 4
    # It waits after a plain save, while an older one comes.
    item = _made(shop, "3")
    newer = _bill(shop, 2, item, 2.0)
    shop.change(newer, lines=[_line(item, 2.5)])
    _bill(shop, 6, item, 1.0)
    shop.clock.now += timedelta(days=3)
    shop.change(newer, verify=True)
    assert _by_day(shop, item)[-9:] == [100] * 3 + [250] * 6
    shop.update(item, cost=5)
    newest = _bill(shop, 1, item, 3.0, verify=False)
    shop.clock.now += timedelta(days=2)
    shop.change(newest, verify=True)
    assert _by_day(shop, item)[-4:] == [300, 500, 500, 300]
    _correct(shop, newest, invoice_date=shop.clock.today - timedelta(days=12))
    assert _by_day(shop, item)[-4:] == [250, 500, 500, 500]


def test_what_a_deleted_invoice_left_is_moved_by_no_older_one(shop):
    """An older one was verified after it: its turn does not come when
    the newer one is deleted, nor when yet another one is corrected."""
    item = _made(shop, "1")
    first = _bill(shop, 7, item, 0.5)
    newer = _bill(shop, 2, item, 2.0)
    shop.clock.now += timedelta(hours=1)
    _bill(shop, 5, item, 1.0)
    shop.clock.now += timedelta(days=1)
    shop.drop(newer)
    _correct(shop, first)
    assert item.cost_cents == 200


def test_an_invoice_that_says_no_cost_is_no_newer_one(shop):
    """A cent for a thousand of them is no cost."""
    item = _made(shop, "1")
    first = _bill(shop, 5, item, 1.0)
    lead = _bill(shop, 3, item, 2.0)
    _bill(shop, 1, item, 0.01, verify=False)
    shop.change(shop.invoices()[-1].id, lines=[
        {**_line(item, 0.01), "buy_unit": "case", "units_per_case": 1000}], verify=True)
    assert item.cost_cents == 200
    for bill in (first, lead):
        _correct(shop, bill)
        assert item.cost_cents == 200
