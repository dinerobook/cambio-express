"""Expenses, their names and the bank against a hand count: random
stores through the real services, the statement compared after every step.

``Paper`` is what a person would keep on paper: what was typed, what the
bank has, which name stands for what. It shares no code with the app.
``EXPENSE_SEEDS`` runs more stores (``EXPENSE_SEEDS=0-200``).
"""
from __future__ import annotations

import os
import random
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from itertools import combinations, permutations

import pytest

from api.Modules.RetailPL.Models import RetailPLEntry
from api.Modules.RetailPL.Services import automatic_pl, retail_pl
from api.Modules.RetailPL.Services import expense_categories as names
from api.Modules.RetailPL.Services.entries import (
    Said, delete_entry, save_entry, set_bank_line, version,
)
from api.Modules.RetailPL.Services.figures import set_figure
from api.Modules.RetailPL.Services.shapes import RetailPLError
from tests._app import db, db_session
from tests._expenses import new_shop
from tests._modules import set_store_modules, turn_on_retail

FIRST, LAST = date(2026, 11, 1), date(2026, 11, 30)
SPAN = [date(2026, 10, 12) + timedelta(days=n) for n in range(68)]
# Few amounts, so one bill typed and on the bank is common.
AMOUNTS = (5_000, 12_000, 12_001)
WORDS = ("Rent", "Light", "Water", "ATM", "Payroll")
HOWS = ("check", "bank", "card", "cash", None)


def _seeds() -> range:
    first, _, last = os.environ.get("EXPENSE_SEEDS", "0-12").partition("-")
    return range(int(first), int(last))


@dataclass
class Name:
    text: str
    income: bool
    gone: bool = False


@dataclass
class Bill:
    on: str         # a name's slug, or a built-in kind
    day: date
    cents: int
    how: str | None


@dataclass
class BankRow:
    on: str
    day: date
    cents: int      # as the bank writes it: money out is a minus
    dismissed: bool = False


def _pairs(typed: list[date], bank: list[date]) -> list[date]:
    """The bank days that are a typed bill's own, by trying them all: as
    many as can be, then the nearest, then the later day."""
    typed, bank = sorted(typed), sorted(bank)
    for size in range(min(len(typed), len(bank)), 0, -1):
        best = None
        for left in combinations(typed, size):
            for right in permutations(bank, size):
                gaps = [(b - t).days for t, b in zip(left, right, strict=True)]
                if max(map(abs, gaps)) > 20:
                    continue
                score = (sum(map(abs, gaps)), sum(g < 0 for g in gaps))
                if best is None or score < best[0]:
                    best = (score, sorted(right))
        if best is not None:
            return best[1]
    return []


@dataclass
class Paper:
    both: bool                                  # money services too
    names: dict[str, Name] = field(default_factory=dict)
    bills: dict[int, Bill] = field(default_factory=dict)
    bank: dict[int, BankRow] = field(default_factory=dict)
    sales: dict[date, int] = field(default_factory=dict)
    fuel_sales: dict[date, int] = field(default_factory=dict)
    not_counted: set[str] = field(default_factory=set)
    # name → (what the person said November came to, twins at the time)
    said: dict[str, tuple[int, int]] = field(default_factory=dict)

    def earned(self, on: str) -> bool:
        return on == "lottery" or (on in self.names and self.names[on].income)

    def bank_on(self) -> dict[str, list[tuple[date, int]]]:
        """What the bank adds to each line, refunds taking back."""
        out: dict[str, list[tuple[date, int]]] = {}
        for row in self.bank.values():
            on = {"rec_fuel": "fuel", "rec_lottery": "lottery"}.get(row.on, row.on)
            if on.startswith("bank_charge"):
                on = "bank_charges"
                if self.both:
                    continue        # the Monthly P&L's
            if row.dismissed or on.startswith(("pl_", "ignore")) or not on:
                continue
            cents = row.cents if self.earned(on) else -row.cents
            out.setdefault(on, []).append((row.day, cents))
        return out

    def twins(self) -> dict[str, list[tuple[date, int]]]:
        """The bank rows that are a bill somebody typed."""
        out: dict[str, list[tuple[date, int]]] = {}
        for on, rows in self.bank_on().items():
            for cents in {c for _d, c in rows}:
                out.setdefault(on, []).extend((day, cents) for day in _pairs(
                    [b.day for b in self.bills.values()
                     if (b.on, b.cents) == (on, cents) and b.how != "cash"],
                    [d for d, c in rows if c == cents],
                ))
        return out

    def statement(self):
        """November by hand: ``(part, name) → {source: cents}``, the
        fuel's profit, the whole, and the twins of each name."""
        def nov(rows):
            return sum(c for d, c in rows if FIRST <= d <= LAST)

        parts: dict[tuple[str, str], dict[str, int]] = {}

        def put(on, source, cents):
            if not cents:
                return
            part = (
                "cost" if on == "goods"
                else "other_income" if self.earned(on) else "expenses"
            )
            said = self.names[on].text if on in self.names else on
            parts.setdefault((part, said, on), {})[source] = cents

        bank, twins = self.bank_on(), self.twins()
        for on in {b.on for b in self.bills.values()} - {"fuel"}:
            if on == "bank_charges" and self.both:
                continue            # the Monthly P&L's, named (``check``)
            put(on, "typed", nov(
                [(b.day, b.cents) for b in self.bills.values() if b.on == on]))
        for on in set(bank) - {"fuel"}:
            if on in self.not_counted:
                continue
            cents = nov(bank[on]) - nov(twins[on])
            if on in self.said and cents:
                figure, before = self.said[on]
                since = max(nov(twins[on]) - before, 0)
                cents = max(figure - since, 0) if figure > 0 else figure
                parts.setdefault((
                    "other_income" if self.earned(on) else "expenses",
                    self.names[on].text, on), {})["bank"] = cents
                continue
            put(on, "bank", cents)
        # Fuel: a month with bills takes them, one with none has no
        # known cost, so it is no profit either.
        paid = [(b.day, b.cents) for b in self.bills.values() if b.on == "fuel"]
        if "fuel" not in self.not_counted:
            paid += bank.get("fuel", [])
            paid += [(d, -c) for d, c in twins.get("fuel", [])]
        fuel_paid = nov(paid)
        fuel = nov(self.fuel_sales.items()) if fuel_paid > 0 else 0
        fuel -= fuel_paid
        net = nov(self.sales.items()) + fuel
        for (part, _said, _on), sources in parts.items():
            net += sum(sources.values()) * (1 if part == "other_income" else -1)
        return parts, fuel, net, {on: nov(rows) for on, rows in twins.items()}


class Store:
    """The real one, moved step by step beside its paper."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        both = rng.random() < 0.3
        self.sid = new_shop("msb_hybrid" if both else "cstore")
        if both:
            turn_on_retail(self.sid)
        self.paper = Paper(both)
        self.steps: list[str] = []

    # ── What may happen ──
    def step(self) -> None:
        do = self.rng.choice((
            self.add_name, self.add_name, self.rename, self.delete_name,
            self.bill, self.bill, self.bill, self.bill, self.change_bill,
            self.delete_bill, self.bank_row, self.bank_row, self.bank_row,
            self.bank_row, self.sort_again, self.dismiss, self.day,
            self.leave_out, self.say, self.say, self.unsay, self.switch,
        ))
        self.steps.append(do.__name__)
        do()
        db.session.commit()

    def _pick(self, of):
        return self.rng.choice(sorted(of)) if of else None

    def _offered(self, *kinds):
        return [s for s, n in self.paper.names.items() if not n.gone] + [*kinds]

    def add_name(self) -> None:
        text, income = self.rng.choice(WORDS), self.rng.random() < 0.3
        same = [n for n in self.paper.names.values()
                if n.text.lower() == text.lower() and not n.gone]
        word, text = text, self.rng.choice((text, text.upper(), f"  {text} "))
        half = "income" if income else "expense"
        if same:
            with pytest.raises(RetailPLError):
                names.add_name(db.session, self.sid, text, half, user_id=None)
            db.session.rollback()
            return
        row = names.add_name(db.session, self.sid, text, half, user_id=None)
        back = [n for s, n in self.paper.names.items() if s == row.slug]
        assert all(n.gone and n.income is income for n in back)
        self.paper.names[row.slug] = Name(word, income)

    def rename(self) -> None:
        slug = self._pick(self._offered())
        if slug is None:
            return
        text = f"{self.rng.choice(WORDS)} {self.rng.randrange(3)}"
        if any(n.text.lower() == text.lower() and not n.gone and s != slug
               for s, n in self.paper.names.items()):
            return
        names.rename(db.session, self.sid, int(slug[4:]), text)
        self.paper.names[slug].text = text

    def delete_name(self) -> None:
        slug = self._pick(self._offered())
        if slug is not None and self.rng.random() < 0.5:
            names.delete(db.session, self.sid, int(slug[4:]))
            self.paper.names[slug].gone = True

    def _bill(self, was: Bill | None = None) -> Bill:
        on = self.rng.choice(sorted(
            self._offered("goods", "fuel", "lottery", "bank_charges")))
        if was is not None and self.rng.random() < 0.5:
            on = was.on
        how = self.rng.choice(HOWS)
        return Bill(on, self.rng.choice(SPAN), self.rng.choice(AMOUNTS),
                    how or (was.how if was is not None else "check"))

    def _save(self, bill: Bill, entry_id=None, seen=None):
        half = "income" if self.paper.earned(bill.on) else "expense"
        was = self.paper.bills.get(entry_id)
        if self.paper.both and bill.on == "bank_charges" and (
            was is None or was.on != bill.on
            or was.day.month != bill.day.month
        ):
            # The Monthly P&L's there: one typed before stays, no more.
            with pytest.raises(RetailPLError):
                save_entry(
                    db.session, self.sid,
                    Said(half, bill.day, bill.cents, bill.on, "", bill.how),
                    user_id=None, entry_id=entry_id, seen_at=seen)
            db.session.rollback()
            return
        row, _made = save_entry(
            db.session, self.sid,
            Said(half, bill.day, bill.cents, bill.on, "", bill.how),
            user_id=None, entry_id=entry_id, seen_at=seen)
        self.paper.bills[int(row.id)] = bill

    def bill(self) -> None:
        self._save(self._bill())

    def change_bill(self) -> None:
        bid = self._pick(self.paper.bills)
        if bid is not None:
            row = db.session.get(RetailPLEntry, bid)
            self._save(self._bill(self.paper.bills[bid]), bid, version(row))

    def delete_bill(self) -> None:
        bid = self._pick(self.paper.bills)
        if bid is not None:
            delete_entry(db.session, self.sid, bid)
            del self.paper.bills[bid]

    def _tag(self) -> str:
        return self.rng.choice(sorted(self._offered(
            "rec_fuel", "rec_lottery", "bank_charge_0230", "ignore", "",
            *(["pl_other_taxes"] if self.paper.both else []))))

    def bank_row(self) -> None:
        from tests.Modules.RetailPL.test_retail_pl import _bank
        tag = self._tag()
        # Mostly the way its line goes; sometimes a refund.
        way = 1 if self.paper.earned(tag.replace("rec_lottery", "lottery")) else -1
        cents = way * self.rng.choice(AMOUNTS) * self.rng.choice((1, 1, 1, 1, -1))
        day = self.rng.choice(SPAN)
        twin = self._pick(self.paper.bills)
        if twin is not None and self.rng.random() < 0.6:
            bill = self.paper.bills[twin]
            tag = {"fuel": "rec_fuel", "lottery": "rec_lottery",
                   "goods": "ignore", "bank_charges": "bank_charge_0230",
                   }.get(bill.on, bill.on)
            cents = bill.cents * (1 if self.paper.earned(bill.on) else -1)
            day = bill.day + timedelta(days=self.rng.randrange(-22, 23))
        row = _bank(self.sid, tag, cents, day)
        self.paper.bank[int(row.id)] = BankRow(tag, day, cents)

    def _bank_model(self, rid):
        from api.Modules.BankSync.Models import BankTransaction
        return db.session.get(BankTransaction, rid)

    def sort_again(self) -> None:
        rid = self._pick(self.paper.bank)
        if rid is not None:
            tag = self._tag()
            self._bank_model(rid).category_slug = tag
            self.paper.bank[rid].on = tag

    def dismiss(self) -> None:
        rid = self._pick(self.paper.bank)
        if rid is not None:
            self._bank_model(rid).dismissed_at = datetime(2026, 12, 1)
            self.paper.bank[rid].dismissed = True

    def day(self) -> None:
        from tests.Modules.RetailPL.test_retail_pl import _day
        day = self.rng.choice([d for d in SPAN if d not in self.paper.sales])
        store, fuel = self.rng.randrange(1, 90) * 100, self.rng.randrange(3) * 7_000
        _day(self.sid, day, taxable_sales=store, fuel_amount=fuel)
        self.paper.sales[day], self.paper.fuel_sales[day] = store, fuel

    def leave_out(self) -> None:
        slug = self._pick([*self.paper.names, "lottery"])
        counted = self.rng.random() < 0.5
        set_bank_line(db.session, self.sid, slug, counted, user_id=None)
        (self.paper.not_counted.discard if counted
         else self.paper.not_counted.add)(slug)

    def _months(self, a, b):
        return automatic_pl(db.session, self.sid, a, b)

    def say(self) -> None:
        """A person changes the bank's figure of a line for November."""
        plain = replace(self.paper, said={})
        parts, _fuel, _net, twins = plain.statement()
        slug = self._pick([
            on for (_part, _said, on), sources in parts.items()
            if on in self.paper.names and "bank" in sources])
        if slug is None:
            return
        cents = self.rng.choice((0, 3_300, 50_000))
        set_figure(db.session, self.sid, month=FIRST, key=slug, cents=cents,
                   user_id=None, work_out=self._months)
        self.paper.said[slug] = (cents, twins.get(slug, 0))

    def unsay(self) -> None:
        slug = self._pick(self.paper.said)
        if slug is not None:
            set_figure(db.session, self.sid, month=FIRST, key=slug, cents=None,
                       user_id=None, work_out=self._months)
            del self.paper.said[slug]

    def switch(self) -> None:
        """Money services on or off: the bank's own charges change
        side, and nothing else does."""
        self.paper.both = not self.paper.both
        set_store_modules(
            self.sid, "module_money_services", enabled=self.paper.both)

    # ── And what it comes to ──
    def check(self) -> None:
        pl = retail_pl(db.session, self.sid, FIRST, LAST)
        parts, fuel, net, twins = self.paper.statement()
        # Two names of one word (a deleted one and its like) are two
        # lines: compared by line, called by name.
        got: dict[tuple[str, str, str], dict[str, int]] = {}
        for part in ("cost", "other_income", "expenses"):
            for x in getattr(pl, part):
                at = got.setdefault((part, x.name or x.key, x.key), {})
                assert x.source not in at, self.steps
                at[x.source] = x.amount_cents
        assert got == parts, self.steps
        assert (pl.fuel_profit_cents, pl.net_profit_cents) == (fuel, net), self.steps
        assert {
            x.key: x.amount_cents for x in pl.left_out if x.reason == "typed"
        } == {on: cents for on, cents in twins.items() if cents}, self.steps
        charges = sum(
            b.cents for b in self.paper.bills.values()
            if b.on == "bank_charges" and FIRST <= b.day <= LAST)
        assert [
            (x.key, x.amount_cents) for x in pl.left_out
            if x.reason == "monthly_pl"
        ] == ([("bank_charges", charges)] if self.paper.both and charges
              else []), self.steps


@pytest.mark.parametrize("seed", _seeds())
def test_random_stores_against_a_hand_count(seed):
    with db_session():
        store = Store(random.Random(seed))
        store.check()
        for _ in range(30):
            store.step()
            store.check()
