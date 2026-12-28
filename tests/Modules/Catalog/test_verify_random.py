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
            # One with nothing to follow says nothing.
            if row.cost_cents or row.follows is None:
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
        was = {int(b.id): (b.invoice_date, b.verified_at) for b in self.invoices()}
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
        """Verified, then undone or deleted: as if it never was."""
        from api.Modules.Catalog.Models import PriceBookItem
        from api.Modules.Catalog.Services.invoices import delete_invoice
        before, cost = self.seen(), self.goods_cost()
        parted = {int(i.id): i.pack_of_item_id for i in self.items().values()}
        bill = self.enter(verify=True)
        family = {i.pack_of_item_id or i.id for i in self.items().values()
                  if i.id in self.goods[bill].on}
        # The price of an item it made was typed on it.
        for item_id, one in self.seen().items():
            if one["live"] and not before.get(item_id, {"live": False})["live"]:
                assert one["to check"] == (one["cost"] >= one["price"] > 0)
        undone = self.dice.random() < .6
        if undone:
            self.change(bill, verify=False)
        else:
            delete_invoice(db.session, self.sid, bill)
            db.session.commit()
            del self.goods[bill]
        now = self.seen()
        # An item it made or brought back stays; a deleted carton brought
        # back is an item of its own, so the case it shared with its family
        # goes by the lines of each (``part_ways``).
        left = {parted[i] for i, was in before.items()
                if not was["live"] and now[i]["live"]} - {None}
        for item_id, was in before.items():
            if item_id in left or parted[item_id] in left:
                was["case"] = self.case_of(db.session.get(PriceBookItem, item_id))
            # A price somebody kept under its cost is asked about once
            # more, when that cost went and came back.
            if (parted[item_id] or item_id) in family and (
                now[item_id]["cost"] >= now[item_id]["price"] > 0
            ):
                was["to check"] |= now[item_id]["to check"]
        assert {i: now[i] for i, was in before.items() if was["live"]} == {
            i: was for i, was in before.items() if was["live"]}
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
        from api.Modules.Catalog.Services.invoices import delete_invoice
        bill = self.any_invoice()
        delete_invoice(db.session, self.sid, bill)
        db.session.commit()
        del self.goods[bill]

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
        case = (self.dice.choice([12, 24, None]), self.dice.choice([None, 2000]))
        cost = self.dice.choice([0, *(self.dice.randint(50, 900),) * 4])
        self.update(item, cost=cost / 100, case_size=case[0],
                    case_cost=case[1] / 100 if case[1] else None, case_discount=None)
        now = self.seen()
        assert now[int(item.id)]["case"] == (*case, None)
        if cost:
            assert now[int(item.id)]["cost"] == cost
        else:       # nor has its carton or single one of its own
            costs = self.by_invoices(item)
            assert {one: now[one]["cost"] for one in costs} == costs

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
        before = self.seen()[single_id]
        self.update(carton, pack_of_item_id=single_id, pack_units=self.dice.choice([2, 10]))
        self.counts.pop(int(carton.id), None)
        assert self.seen()[single_id]["on hand"] == before["on hand"]

    def do_units(self) -> None:
        """How many a carton holds was typed wrong: it always held that
        many, for what was bought of it and what was sold."""
        carton = self.any_item(only=lambda i: i.pack_of_item_id is not None)
        item_id, single = int(carton.id), int(carton.pack_of_item_id)
        units = self.dice.choice([n for n in (2, 10, 12) if n != carton.pack_units])
        self.update(carton, pack_units=units)
        for goods in self.goods.values():
            if goods.on.get(item_id, (0, 0))[0] == single:
                goods.on[item_id] = (single, units)
        for sale in self.sales:
            if (sale.item, sale.shelf) == (item_id, single):
                sale.units = units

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
        from api.Modules.Catalog.Services.item_costs import cost_in_force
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
        if cost:
            row = cost_in_force(db.session, int(made.id), self.clock.today)
            assert (now["cost"], now["to check"]) == (cost, False)
            assert (row.invoice_id, made.price_cost_cents) == (None, cost)
        else:
            assert now["cost"] == self.by_invoices(made)[int(made.id)]

    def by_invoices(self, item) -> dict[int, int]:
        """What an item costs that nobody ever typed a cost on, nor on
        its carton or single: what the newest paper came to for one,
        times what it holds."""
        holds = self.holds(item)
        cents, ones, _ = next(iter(self.bought(holds)), (0, 1, None))
        return {one: int(cents * units / ones + .5) for one, units in holds.items()}

    def holds(self, item) -> dict[int, int]:
        """An item, its single and that one's cartons: how many singles."""
        root = item.pack_of_item_id or item.id
        return {int(i.id): int(i.pack_units) if i.pack_of_item_id else 1
                for i in self.items().values() if (i.pack_of_item_id or i.id) == root}

    def bought(self, holds: dict[int, int]) -> list[tuple]:
        """The verified papers they were paid for on, newest first: the
        money, the singles it bought, the paper. Goods sent back and
        papers where all was free say nothing. Added up here, not asked."""
        out = []
        for bill in self.invoices():
            if bill.verified_at is None:
                continue
            verified = bill.first_verified_at.replace(tzinfo=ZoneInfo("UTC"))
            came = min(bill.invoice_date, verified.astimezone(TEXAS).date())
            cents, ones = 0, 0.0
            for line in bill.lines:
                if line.item_id in holds and not line.is_return:
                    cents += line.line_total_cents
                    ones += line.quantity * holds[line.item_id] * (
                        line.units_per_case if line.buy_unit == "case" else 1)
            if cents:
                out.append(((came, bill.invoice_date, int(bill.id)), cents, ones, bill))
        return [row[1:] for row in sorted(out, key=lambda row: row[0], reverse=True)]

    def case_of(self, item) -> tuple:
        """Its case, its price and the discount: as the newest paper that
        bought one says, unless a person typed it after that."""
        holds = self.holds(item)
        typed = (item.typed_case_size, item.typed_case_cost_cents,
                 item.typed_case_discount_cents)
        for cents, ones, bill in self.bought(holds):
            lines = [x for x in bill.lines if x.item_id == item.id
                     and not x.is_return and x.buy_unit == "case" and x.unit_cost_cents]
            if lines:
                if item.typed_case_at and item.typed_case_at > bill.first_verified_at:
                    return typed
                size, asked = lines[-1].units_per_case, lines[-1].unit_cost_cents
                paid = int(cents * size * holds[int(item.id)] / ones + .5)
                return size, max(asked, paid), asked - paid if paid < asked else None
        return typed

    def found(self) -> None:
        """One barcode is one item, and it is found however it is written."""
        from api.Modules.Catalog.Services.products import lookup_scan_codes
        from api.Modules.Catalog.Services.stock import shelves, stock_of
        live = [self.product(c) for c, i in self.items().items() if i.is_active]
        assert len(live) == len(set(live)), "two items of one barcode"
        for item in self.items().values():
            if item.is_active:
                assert self.case_of(item) == (
                    item.case_size, item.case_cost_cents, item.case_discount_cents)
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
        from api.Modules.Catalog.Services.item_costs import family_root, settle_costs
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
        self.on_the_books()
        self.on_the_shelves()
        # Worked out once more, it is the same.
        before = self.seen()
        settle_costs(db.session, self.sid, {family_root(i) for i in self.items().values()})
        db.session.commit()
        assert self.seen() == before, "settled again"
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
    saved = create_invoice(db.session, shop.sid, {
        "vendor_id": shop.vendor, "invoice_number": str(shop.number),
        "invoice_date": shop.clock.today - timedelta(days=back), "verify": verify,
        "lines": [_line(item, cost), *more],
    }, created_by=None)
    db.session.commit()
    return int(saved.invoice.id)


def _made(shop, code, **fields):
    from api.Modules.Catalog.Services.items import create_item
    item = create_item(db.session, shop.sid, {
        "pos_code": code, "name": code, "price": 50, **fields})
    db.session.commit()
    return item


def _by_day(shop, item):
    """What it cost, the oldest of nine days first."""
    return shop.seen()[int(item.id)]["cost by day"][::-1]


@pytest.mark.parametrize("road", ["cost emptied", "verified late"])
@pytest.mark.parametrize("how", ["taken off", "single deleted"])
def test_what_shared_a_cost_keeps_it_on_every_day_before(shop, road, how):
    from api.Modules.Catalog.Services.items import delete_item
    one = _made(shop, "1")
    ten = _made(shop, "2", pack_of_item_id=one.id, pack_units=10)
    late = _bill(shop, 0, ten, 10.0, verify=road == "cost emptied")
    shop.clock.now += timedelta(days=2)
    _bill(shop, 0, one, 1.5)
    shop.clock.now += timedelta(days=1)
    if road == "cost emptied":
        shop.update(one, cost=2)
        shop.clock.now += timedelta(days=1)
        shop.update(one, cost=0)
    else:
        shop.change(late, verify=True)
    shop.clock.now += timedelta(days=3)
    before = _by_day(shop, one), _by_day(shop, ten)
    assert before[1][-3:] == [1500] * 3
    if how == "taken off":
        shop.update(ten, pack_of_item_id=None)
    else:
        delete_item(db.session, shop.sid, int(one.id))
        db.session.commit()
    assert (_by_day(shop, one), _by_day(shop, ten)) == before


@pytest.mark.parametrize("how", ["never typed", "emptied", "added again"])
def test_an_invoice_verified_late_leaves_no_day_without_a_cost(shop, how):
    from api.Modules.Catalog.Services.items import delete_item
    item = _made(shop, "1", cost=0 if how == "never typed" else 1)
    shop.clock.now += timedelta(days=2)
    bill = _bill(shop, 1, item, 1.5, verify=False)
    shop.clock.now += timedelta(days=1)
    if how == "emptied":
        shop.update(item, cost=0)
    elif how == "added again":
        delete_item(db.session, shop.sid, int(item.id))
        item = _made(shop, "1")
    shop.clock.now += timedelta(days=3)
    shop.change(bill, verify=True)
    # Its own date was five days ago.
    assert _by_day(shop, item)[-6:] == [150] * 6


def _pack(shop):
    one = _made(shop, "1")
    return one, _made(shop, "2", pack_of_item_id=one.id, pack_units=10)


@pytest.mark.parametrize("then", ["corrected", "undone", "deleted", "left alone"])
@pytest.mark.parametrize("how", ["taken off", "single deleted", "put back"])
def test_an_invoice_that_was_wrong_leaves_no_cost_of_it_behind(shop, how, then):
    """Both are on it, the single at ten times what it cost. That is
    noticed only after they shared that cost and no longer do."""
    from api.Modules.Catalog.Services.invoices import delete_invoice
    from api.Modules.Catalog.Services.items import delete_item
    one, ten = _pack(shop)
    # 10 at $70.00 and 5 cartons at $70.00: $17.50 each of 60.
    bill = _bill(shop, 4, one, 700.0, _line(ten, 70.0, 5))
    shop.change(bill, lines=[_line(one, 70.0, 10), _line(ten, 70.0, 5)], verify=True)
    assert (_by_day(shop, one)[-5:], _by_day(shop, ten)[-5:]) == ([1750] * 5, [17500] * 5)
    shop.clock.now += timedelta(days=1)
    if how == "single deleted":
        delete_item(db.session, shop.sid, int(one.id))
        db.session.commit()
    else:
        shop.update(ten, pack_of_item_id=None)
    if how == "put back":
        shop.update(ten, pack_of_item_id=one.id, pack_units=10)
    # Parted or not, they cost what they did.
    assert (_by_day(shop, one)[-6:], _by_day(shop, ten)[-6:]) == ([1750] * 6, [17500] * 6)
    shop.clock.now += timedelta(hours=1)
    if then == "corrected":
        shop.change(bill, lines=[_line(one, 7.0, 10), _line(ten, 70.0, 5)], verify=True)
        want = [700] * 6, [7000] * 6
    elif then == "undone":
        shop.change(bill, verify=False)
        want = [None] * 6, [None] * 6
    elif then == "deleted":
        delete_invoice(db.session, shop.sid, bill)
        db.session.commit()
        want = [None] * 6, [None] * 6
    else:       # something else on it is changed
        other = _made(shop, "3")
        shop.change(bill, verify=True, lines=[
            _line(one, 70.0, 10), _line(ten, 70.0, 5), _line(other, 3.0)])
        want = [1750] * 6, [17500] * 6
    assert (_by_day(shop, one)[-6:], _by_day(shop, ten)[-6:]) == want
    for item, cents in ((one, want[0][-1]), (ten, want[1][-1])):
        assert int(item.cost_cents or 0) == (cents or 0)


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
    """Linking says what it always was, and nothing it kept from the
    first one hides what an invoice of the second one says later."""
    one, ten = _pack(shop)
    other = _made(shop, "3")
    _bill(shop, 2, ten, 20.0)
    bill = _bill(shop, 5, other, 4.0)
    shop.update(ten, pack_of_item_id=None)
    shop.update(ten, pack_of_item_id=other.id, pack_units=10)
    before = _by_day(shop, one)
    assert (ten.cost_cents, other.cost_cents) == (2000, 200)
    shop.clock.now += timedelta(days=1)
    _bill(shop, 0, other, 5.0)
    assert (ten.cost_cents, other.cost_cents, one.cost_cents) == (5000, 500, 200)
    shop.change(bill, lines=[_line(other, 6.0)], verify=True)
    assert _by_day(shop, ten)[-7:] == [6000] * 3 + [2000] * 3 + [5000]
    assert _by_day(shop, one)[:-1] == before[1:]
