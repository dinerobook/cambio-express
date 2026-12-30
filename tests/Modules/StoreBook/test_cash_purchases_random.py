"""Cash purchases and "For store use" against a hand count: random stores
through the real services, checked after every step.

``Notebook`` is what a person would keep on paper: each invoice as it is
now, what the cashier rang, what was typed in the box, which days are
closed. It shares no code with the app. ``VERIFY_SEEDS`` runs more
stores (``VERIFY_SEEDS=0-200``).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from api.Modules.StoreBook.Services.cash_purchases import LINE
from tests._app import db, db_session
from tests.Modules.Catalog.test_verify_random import _seeds
from tests.Modules.StoreBook.test_register_day import _flag_on

# Around the end of a month: the statement is asked for each.
DAYS = [date(2026, 10, 30) + timedelta(days=n) for n in range(4)]
MONTHS = [(date(2026, 10, 1), date(2026, 10, 31)),
          (date(2026, 11, 1), date(2026, 11, 30))]
INVOICES, STORE_USE = "invoices", "store_use"       # lines of the statement


@dataclass
class Bill:
    """(cents, for store use), minus for what went back."""
    day: date
    lines: list[tuple[int, bool]]
    tax: int = 0
    total_typed: int | None = None
    drawer: date | None = None      # the day the register's cash paid it
    paid: bool = False
    verified: bool = False

    @property
    def total(self) -> int:
        if self.total_typed is not None:
            return self.total_typed
        return self.tax + sum(cents for cents, _own in self.lines)

    @property
    def own(self) -> int:
        return sum(cents for cents, own in self.lines if own)


@dataclass
class Said:
    """A figure a person gave a line of the statement, and what stood
    there when they did: what each bill had on the line and on the
    others; of Cash purchases, what each day came to, and the goods and
    the bags each bill had in it."""
    cents: int
    bills: dict[int, tuple[int, int]] = field(default_factory=dict)
    days: dict[date, int] = field(default_factory=dict)
    in_the_day: dict[int, tuple[date, int, int]] = field(default_factory=dict)


@dataclass
class Notebook:
    bills: dict[int, Bill] = field(default_factory=dict)
    rung: dict[date, int] = field(default_factory=dict)
    typed: dict[date, int] = field(default_factory=dict)
    closed: dict[date, int] = field(default_factory=dict)
    # The store switched the line off: only a day that has money on it
    # anyway goes on with the papers.
    off: bool = False
    follows: set[date] = field(default_factory=set)
    said: dict[tuple[str, date], Said] = field(default_factory=dict)

    def cash(self, day: date) -> list[Bill]:
        return [b for b in self.bills.values() if b.drawer == day]

    def by_itself(self, day: date) -> int:
        """The cashier's word or the papers', whichever is more; the one
        that says nothing is not asked."""
        said = [n for n in (
            self.rung.get(day, 0), sum(b.total for b in self.cash(day))) if n]
        return max(said, default=0)

    def box(self, day: date) -> int:
        if day in self.closed:
            return self.closed[day]
        if day in self.typed:
            return self.typed[day]
        if self.off and day not in self.follows:
            return 0
        return self.by_itself(day)

    def type(self, day: date, cents: int | None, *, used: bool = False) -> None:
        """``used``: "Use" beside the cashier's word, no number of
        anybody's own when that is what stands there by itself."""
        self.typed.pop(day, None)
        self.follows.discard(day)
        if cents is None:
            return
        if cents != self.by_itself(day) or (cents == 0 and not used):
            self.typed[day] = cents
        elif cents:
            self.follows.add(day)

    def open_again(self, day: date) -> None:
        """What nobody typed is the papers' and the cashier's again, on a
        line the store has on or that had money on the day."""
        was = self.closed.pop(day)
        self.follows.discard(day)
        if day not in self.typed and was:
            self.follows.add(day)

    def switch(self) -> None:
        """The line goes off (what the days hold stays) or comes back."""
        if not self.off:
            self.follows = {
                d for d in DAYS if d not in self.typed and self.box(d)}
        self.off = not self.off

    def day_comes_to(self, day: date) -> int:
        """For the statement, also while the day is closed."""
        if day in self.typed:
            return self.typed[day]
        if self.off and not self.box(day):
            return 0
        return self.by_itself(day)

    def turn_the_page(self) -> None:
        """With the last paper gone there is nothing to go on with."""
        self.follows = {
            d for d in self.follows if d in self.closed or self.by_itself(d)
        }

    def places(self) -> list[tuple[int, date, str, int]]:
        """(bill, day, line, cents): where every bill is. Of a day that
        comes to less than its bills, the goods are first, and the older
        bill before the newer."""
        out = []
        for n, bill in sorted(self.bills.items()):
            if bill.verified and bill.drawer is None:
                out += [(n, bill.day, INVOICES, bill.total - bill.own),
                        (n, bill.day, STORE_USE, bill.own)]
        for day in DAYS:
            cash = [n for n in sorted(self.bills) if self.bills[n].drawer == day]
            if self.off and not self.box(day):
                continue
            goods = [self.bills[n].total - self.bills[n].own for n in cash]
            own = [self.bills[n].own for n in cash]
            comes_to = self.day_comes_to(day)
            if comes_to < sum(goods) + sum(own):
                part = sorted((0, comes_to - sum(goods), sum(own)))[1]
                rest = sorted((0, comes_to - part, sum(goods)))[1]
                own, goods = _to_each(own, part), _to_each(goods, rest)
            for n, a, b in zip(cash, goods, own):
                out += [(n, day, LINE, a), (n, day, STORE_USE, b)]
        return [x for x in out if x[3]]

    def lines(self, first: date, last: date) -> dict[str, int]:
        """The statement's lines before anybody changed one."""
        out = {LINE: sum(
            self.day_comes_to(d) for d in DAYS if first <= d <= last)}
        for n, day, line, cents in self.places():
            if first <= day <= last and line != LINE:   # in there already
                out[line] = out.get(line, 0) + cents
                if line == STORE_USE and self.bills[n].drawer:
                    out[LINE] -= cents
        return {line: cents for line, cents in out.items() if cents}

    def held(self, line: str, first: date, last: date) -> dict[int, tuple[int, int]]:
        """Each bill with money on the line that month: (here, elsewhere)."""
        here: dict[int, list[int]] = {}
        for n, day, where, cents in self.places():
            both = here.setdefault(n, [0, 0])
            both[0 if where == line and first <= day <= last else 1] += cents
        return {n: (a, b) for n, (a, b) in here.items()}

    def statement(self, first: date, last: date) -> tuple[int, int]:
        """(cost of goods, expenses), with what a person changed."""
        lines = self.changed(first, last)
        own = lines.pop(STORE_USE, 0)
        return sum(lines.values()), own

    def changed(self, first: date, last: date) -> dict[str, int]:
        lines = self.lines(first, last)
        for (line, month), said in self.said.items():
            if month != first:
                continue
            left = said.cents - (
                self.gone_from_the_days(said, first, last) if line == LINE
                else self.gone_with_the_bills(said, line, first, last))
            gone = said.cents - left
            # Nothing said stays nothing, and a figure is used up at most.
            if said.cents == 0 or (gone > 0) == (said.cents > 0) != (left > 0):
                left = 0
            if left or line in lines:   # with nothing left it is named
                lines[line] = left
        return lines

    def gone_with_the_bills(self, said, line, first, last) -> int:
        now = self.held(line, first, last)
        return sum(_left(here, there, *now.get(n, (0, 0)))
                   for n, (here, there) in said.bills.items())

    def gone_from_the_days(self, said, first, last) -> int:
        """A day that comes to less than it did: the part of it that its
        bills have on another line now, or that turned out to be bags."""
        places = self.places()
        gone = 0
        for day, came_to in said.days.items():
            elsewhere = 0
            for n, (then, goods, own) in said.in_the_day.items():
                if then != day or not self.counts(n):
                    continue
                now = sum(
                    cents for m, on, line, cents in places if m == n
                    and not (line == LINE and first <= on <= last))
                elsewhere += _left(goods, 0, 0, now - own)
            elsewhere += sum(
                cents for m, on, line, cents in places
                if m not in said.in_the_day and on == day
                and line == STORE_USE and self.bills[m].drawer)
            gone += _left(came_to, 0, self.goods_on(day), elsewhere)
        return gone

    def counts(self, n: int) -> bool:
        """The bill is on the statement, on whichever line."""
        bill = self.bills.get(n)
        if bill is None or bill.drawer is None:
            return bill is not None and bill.verified
        return not self.off or self.box(bill.drawer) != 0

    def goods_on(self, day: date) -> int:
        """Cash purchases of one day, on the statement."""
        return self.lines(day, day).get(LINE, 0)

    def say(self, line: str, first: date, last: date, cents: int) -> None:
        if line != LINE:
            self.said[line, first] = Said(cents, {
                n: both for n, both in self.held(line, first, last).items()
                if both[0]
            })
            return
        in_the_day: dict[int, tuple[date, int, int]] = {}
        for n, day, where, amount in self.places():
            if self.bills[n].drawer and first <= day <= last:
                _day, goods, own = in_the_day.get(n, (day, 0, 0))
                in_the_day[n] = (
                    day, goods + amount * (where == LINE),
                    own + amount * (where == STORE_USE))
        self.said[line, first] = Said(cents, in_the_day=in_the_day, days={
            d: self.goods_on(d) for d in DAYS if first <= d <= last})

    def same_money(self) -> tuple:
        """What each bill has on the statement, wherever, and what the
        days were told."""
        out: dict[int, int] = {}
        for n, _day, _line, cents in self.places():
            out[n] = out.get(n, 0) + cents
        return out, dict(self.typed), dict(self.rung), self.off

    def on_changed_lines(self) -> dict:
        """Every bill's and every day's part of the lines a person
        changed. A vendor's credit on such a day is a part by itself: it
        makes the day less, and nothing left it."""
        out: dict = {}
        for first, last in MONTHS:
            for n, day, line, cents in self.places():
                if (line, first) in self.said and first <= day <= last and (
                    line != LINE or cents < 0
                ):
                    out[line, first, n] = cents
            if (LINE, first) in self.said:
                for day in DAYS:
                    if first <= day <= last:
                        out[LINE, first, day] = self.goods_on(day)
        return out


def _to_each(bills: list[int], part: int) -> list[int]:
    """The oldest first; all of it when there is room for them all."""
    if part == sum(bills):
        return bills
    out = []
    for cents in bills:
        a = sorted((0, cents, part))[1]
        out.append(a)
        part -= a
    return out


def _left(here: int, there: int, now_here: int, now_there: int) -> int:
    """What went from the line to another one: no more than was there,
    than the line lost, or than the others got."""
    lost, got = here - now_here, now_there - there
    if here < 0:
        return -_left(-here, -there, -now_here, -now_there)
    return max(0, min(here, lost, got))


def _lines(dice):
    ours, paper = [], []
    for n in range(dice.randint(0, 4)):
        cents, own = dice.randint(1, 20_000), dice.random() < .4
        back = dice.random() < .15
        ours.append({
            "description": f"Line {n}", "quantity": 1, "unit_cost": cents / 100,
            "is_return": back, "store_use": own,
        })
        paper.append((-cents if back else cents, own))
    return ours, paper


def _payment(dice, bill):
    """How it was paid, as the form sends it."""
    how = dice.choice(["", "register", "register", "register", "cash", "check"])
    on = dice.choice(DAYS) if how else None
    bill.drawer, bill.paid = (on if how == "register" else None), bool(how)
    return {
        "status": "paid" if how else "open", "paid_on": on,
        "paid_how": {"register": "cash"}.get(how, how) or None,
        "paid_from_register": how == "register",
    }


def _total(dice, bill):
    bill.total_typed = dice.choice([None, None, dice.randint(-2_000, 60_000)])
    return bill.total_typed / 100 if bill.total_typed is not None else None


def _run(seed: int, steps: int = 26) -> int:
    """How often money that only moved was checked against the total."""
    from api.Modules.Catalog.Models import Vendor
    from api.Modules.Catalog.Services.invoice_payments import (
        pay_invoices, unpay_invoices,
    )
    from api.Modules.Catalog.Services.invoices import (
        create_invoice, delete_invoice, update_invoice,
    )
    from api.Modules.RetailPL.Services import automatic_pl, retail_pl
    from api.Modules.RetailPL.Services.figures import set_figure
    from api.Modules.StoreBook.Services import (
        apply_import, find_entry, get_cents, get_or_create_entry,
        restore_original, set_lock, update_entry,
    )
    from api.Modules.StoreBook.Services.cash_purchases import cash_invoices
    from api.Modules.StoreBook.Services.lines import update_line
    from api.Modules.Tenancy.Models import Store

    dice = random.Random(seed)
    store = Store(name=f"B{seed}", slug=f"b{seed}", plan="basic",
                  business_type="cstore",
                  timezone=dice.choice([None, "America/Chicago"]))
    db.session.add(store)
    db.session.flush()
    vendor = Vendor(store_id=store.id, name="Frio")
    db.session.add(vendor)
    db.session.commit()
    sid, book, done = store.id, Notebook(), []
    fed = dice.random() < .6
    if fed:
        _flag_on(sid)
    elif dice.random() < .4:
        update_line(db.session, sid, LINE, hidden=True, user_id=None)
        db.session.commit()
        book.off = True

    moved = 0
    for step in range(steps):
        # Half the time every figure is said again as it stands: what the
        # next step does to it is then that step's alone.
        # Every other store is filled first, and then its papers go from
        # line to line, one after each figure somebody gives.
        calm = seed % 2 == 0
        moving = calm and step >= 8
        again = moving or dice.random() < .5
        if again:
            for line, first in list(book.said):
                last = dict(MONTHS)[first]
                cents = book.changed(first, last).get(line, 0)
                set_figure(
                    db.session, sid, month=first, key=line, user_id=None,
                    cents=cents or None,
                    work_out=lambda a, b: automatic_pl(db.session, sid, a, b),
                )
                if cents:
                    book.say(line, first, last, cents)
                else:
                    del book.said[line, first]
            db.session.commit()
            said_before = sum(sum(book.statement(*m)) for m in MONTHS)
            by_itself_before = sum(
                sum(book.lines(*m).values()) for m in MONTHS)
            money, parts = book.same_money(), book.on_changed_lines()
            paid_on = {n: b.drawer for n, b in book.bills.items() if b.drawer}
        do = dice.choice([
            "new", "new", "new", "change", "change", "pay", "verify", "delete",
            "move", "move",
            "type", "type", "lock", "say", "say", "unsay", "switch",
            *(["ring", "ring", "use"] if fed else []),
        ] if not calm else [
            "new", "new", "new", "new", "type", *(["ring"] if fed else []),
        ] if not moving else ["say"] if step % 2 == 0 else [
            "move", "move", "move", "pay"])
        day = dice.choice(DAYS)
        nth = dice.choice(list(book.bills)) if book.bills else None
        if moving and (there := [
            n for n, b in book.bills.items() if b.verified or b.drawer
        ]):
            nth = dice.choice(there)
        bill = book.bills.get(nth)
        entry = find_entry(db.session, sid, day)
        if do == "new":
            ours, theirs = _lines(dice)
            bill = Bill(day, theirs, tax=dice.choice([0, 165]),
                        verified=dice.random() < .5)
            saved = create_invoice(db.session, sid, {
                "vendor_id": vendor.id, "invoice_number": str(step),
                "invoice_date": day, "lines": ours, "tax": bill.tax / 100,
                "paper_total": _total(dice, bill), "verify": bill.verified,
                "another_paper": True, **_payment(dice, bill),
            }, created_by=None)
            book.bills[saved.invoice.id] = bill
        elif do == "change" and bill:
            fields = {"another_paper": True}
            was = (bill.day, bill.total, sorted(bill.lines))
            if dice.random() < .5:
                fields["lines"], bill.lines = _lines(dice)
            if dice.random() < .4:
                fields["paper_total"] = _total(dice, bill)
            if dice.random() < .5:
                fields.update(_payment(dice, bill))
            if dice.random() < .3:
                fields["invoice_date"] = bill.day = day
            update_invoice(db.session, sid, nth, fields)
            if was != (bill.day, bill.total, sorted(bill.lines)):
                bill.verified = False
        elif do == "move" and bill:
            # Not a cent more or less: paid another way, or a line of it
            # marked for store use.
            fields = {"another_paper": True, "verify": True}
            bill.verified = True
            if dice.random() < .7:
                fields.update(_payment(dice, bill))
            else:
                bill.lines = [
                    (cents, own != (dice.random() < .5))
                    for cents, own in bill.lines]
                fields["lines"] = [{
                    "description": "Line", "quantity": 1,
                    "unit_cost": abs(cents) / 100, "is_return": cents < 0,
                    "store_use": own,
                } for cents, own in bill.lines]
            update_invoice(db.session, sid, nth, fields)
        elif do == "verify" and bill:
            update_invoice(db.session, sid, nth, {"verify": True})
            bill.verified = True
        elif do == "delete" and bill:
            delete_invoice(db.session, sid, nth)
            del book.bills[nth]
        elif do == "pay":
            open_ = [n for n, b in book.bills.items() if not b.paid]
            paid = [n for n, b in book.bills.items() if b.paid]
            if open_ and dice.random() < .6:
                pay_invoices(db.session, sid, open_, {
                    "paid_how": "cash", "check_number": "", "paid_on": day,
                    "paid_from_register": True,
                })
                for n in open_:
                    book.bills[n].paid, book.bills[n].drawer = True, day
            elif paid:
                some = paid[:dice.randint(1, len(paid))]
                unpay_invoices(db.session, sid, some)
                for n in some:
                    book.bills[n].paid, book.bills[n].drawer = False, None
        elif do == "type" and day not in book.closed:
            cents = dice.choice([
                None, 0, book.by_itself(day), book.rung.get(day, 0),
                dice.randint(1, 30_000),
            ])
            update_entry(
                db.session, get_or_create_entry(db.session, sid, day), {LINE: cents})
            book.type(day, cents)
        elif do == "use" and day in book.rung and day not in book.closed:
            restore_original(db.session, entry, LINE)
            book.type(day, book.rung[day], used=True)
        elif do == "lock" and entry is not None:
            if day in book.closed:
                set_lock(db.session, entry, locked=False, user_id=None)
                book.open_again(day)
            else:
                book.closed[day] = book.box(day)
                set_lock(db.session, entry, locked=True, user_id=None)
        elif do == "switch":
            book.switch()
            update_line(db.session, sid, LINE, hidden=book.off, user_id=None)
        elif do in ("say", "unsay"):
            first, last = dice.choice(MONTHS)
            there = book.lines(first, last)
            line = dice.choice(sorted(there) or [""])
            cents = dice.choice([
                0, there.get(line, 0), dice.randint(-5_000, 60_000)])
            if moving and dice.random() < .8:
                # One figure at a time, and more than the papers have.
                for old, month in list(book.said):
                    set_figure(
                        db.session, sid, month=month, key=old, user_id=None,
                        cents=None, work_out=None)
                book.said.clear()
                cents = there.get(line, 0) + dice.randint(1, 60_000)
            if line:
                set_figure(
                    db.session, sid, month=first, key=line, user_id=None,
                    cents=cents if do == "say" else None,
                    work_out=lambda a, b: automatic_pl(db.session, sid, a, b),
                )
                if do == "say":
                    book.say(line, first, last, cents)
                else:
                    book.said.pop((line, first), None)
        elif do == "ring" and day not in book.closed and book.off:
            # The day close leaves out a line the store switched off.
            apply_import(
                db.session, get_or_create_entry(db.session, sid, day), {},
                source="passport", complete=True, keep=[LINE],
            )
        elif do == "ring" and day not in book.closed:
            rung = dice.choice([0, dice.randint(1, 40_000)])
            apply_import(
                db.session, get_or_create_entry(db.session, sid, day),
                {LINE: rung}, source="passport",
            )
            book.rung[day] = rung
        db.session.commit()
        db.session.expire_all()
        book.turn_the_page()
        done.append(f"{do}:{day:%m-%d}")

        where = (seed, step, done)
        held = {
            d: get_cents(e, LINE) if (e := find_entry(db.session, sid, d)) else 0
            for d in DAYS
        }
        assert held == {d: book.box(d) for d in DAYS}, ("box", where)
        assert cash_invoices(db.session, sid, DAYS[0], DAYS[-1]) == {
            d: (sum(b.total for b in book.cash(d)), len(book.cash(d)))
            for d in DAYS if book.cash(d)
        }, ("beside the box", where)
        both = 0
        for first, last in MONTHS:
            pl = automatic_pl(db.session, sid, first, last)
            assert {x.key: x.amount_cents for x in [*pl.cost, *pl.expenses]} == (
                book.lines(first, last)), ("lines", first, where)
            assert {
                d.day: d.amount_cents for d in pl.checks.cash_days_differ
            } == {
                d: more for d in DAYS if first <= d <= last
                and (more := book.day_comes_to(d) - book.box(d))
            }, ("days named", first, where)
            pl = retail_pl(db.session, sid, first, last)
            assert (pl.cost_cents, pl.expenses_cents) == book.statement(
                first, last), ("statement", first, where)
            both += pl.cost_cents + pl.expenses_cents
        whole = retail_pl(db.session, sid, MONTHS[0][0], MONTHS[1][1])
        assert whole.cost_cents + whole.expenses_cents == both, (
            "both months", where)
        # Money that only went from one line to another, none of it to a
        # line somebody changed or to another day of one: the changed
        # statement moves by exactly what the automatic one moves by,
        # whatever the figures say.
        now = book.on_changed_lines()
        if again and do not in ("say", "unsay") and (
            money == book.same_money()
        ) and all(
            0 <= now.get(k, 0) <= parts.get(k, 0)
            or parts.get(k, 0) <= now.get(k, 0) <= 0
            for k in {*parts, *now}
        ) and not any(
            b.drawer and n in paid_on and b.drawer != paid_on[n]
            and b.drawer.month == paid_on[n].month
            for n, b in book.bills.items()
        ) and all(
            book.changed(first, dict(MONTHS)[first]).get(line)
            for line, first in book.said
        ):
            by_itself = sum(sum(book.lines(*m).values()) for m in MONTHS)
            assert both - said_before == by_itself - by_itself_before, (
                "one line to another", where)
            moved += parts != now
    return moved


def test_the_check_of_moved_money_is_not_an_empty_one():
    """These three stores have such moves in them."""
    with db_session():
        assert sum(_run(seed) for seed in (10, 16, 20)) >= 4


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_book_is_what_the_notebook_says(seed):
    with db_session():
        _run(seed)
