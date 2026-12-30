"""Cash purchases and "For store use" against a hand count: random stores
through the real services, checked after every step.

``Notebook`` is what a person would keep on paper: each invoice as it is
now, what the cashier rang, what was typed in the box, which days are
closed. It shares no code with the app. ``VERIFY_SEEDS`` runs more
stores (``VERIFY_SEEDS=0-200``).

A figure a person changed is one sentence: it is what was said, and never
more than its line comes to now and what was put on top of the line then.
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
Figure = tuple[int, int]        # what was said, what its line came to then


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
class Notebook:
    bills: dict[int, Bill] = field(default_factory=dict)
    rung: dict[date, int] = field(default_factory=dict)
    typed: dict[date, int] = field(default_factory=dict)
    closed: dict[date, int] = field(default_factory=dict)
    # The store switched the line off: only a day that has money on it
    # anyway goes on with the papers.
    off: bool = False
    follows: set[date] = field(default_factory=set)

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

    def lines(self, first: date, last: date) -> dict[str, int]:
        """The statement's lines before anybody changed one. Of a day that
        comes to less than its bills, the goods are first."""
        out = {LINE: 0, INVOICES: 0, STORE_USE: 0}
        for bill in self.bills.values():
            if bill.verified and not bill.drawer and first <= bill.day <= last:
                out[INVOICES] += bill.total - bill.own
                out[STORE_USE] += bill.own
        for day in [d for d in DAYS if first <= d <= last]:
            comes_to, them = self.day_comes_to(day), self.cash(day)
            own = sum(b.own for b in them)
            goods = sum(b.total for b in them) - own
            if self.off and not self.box(day):
                own = 0
            elif comes_to < goods + own:
                own = sorted((0, comes_to - goods, own))[1]
            out[LINE] += comes_to - own
            out[STORE_USE] += own
        return {line: cents for line, cents in out.items() if cents}

    def with_figures(
        self, first: date, last: date,
        figures: dict[tuple[str, date], Figure],
    ) -> dict[str, int]:
        """The same after what a person said for a line. A line with
        nothing on it and nothing put on top of it is not there."""
        out = self.lines(first, last)
        for (line, month), (said, then) in figures.items():
            if month != first:
                continue
            on_top = said - then if said > then else 0
            most = out.get(line, 0) + on_top
            if line not in out and not (said > 0 and on_top):
                continue
            out[line] = said if said <= 0 or said < most else most
        return out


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
    """How often a changed figure was less than what was said."""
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

    figures: dict[tuple[str, date], Figure] = {}
    less = 0
    for step in range(steps):
        do = dice.choice([
            "new", "new", "new", "change", "change", "pay", "verify", "delete",
            "move", "move",
            "type", "type", "lock", "say", "say", "unsay", "switch",
            *(["ring", "ring", "use"] if fed else []),
        ])
        if seed % 2 == 0:
            # Every other store has its papers first, then somebody gives
            # figures, and then the papers go from line to line.
            do = "new" if step < 6 else "say" if step % 8 in (6, 7) else (
                dice.choice(["move", "move", "move", "change", "pay",
                             "verify", "delete", "new", "type"]))
        day = dice.choice(DAYS)
        nth = dice.choice(list(book.bills)) if book.bills else None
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
            now = there.get(line, 0)
            cents = dice.choice([
                0, now, now // 2, dice.randint(-5_000, 60_000),
                *[now + dice.randint(1, 20_000)] * 3,
            ]) if do == "say" else None
            if line:
                set_figure(
                    db.session, sid, month=first, key=line, user_id=None,
                    cents=cents, work_out=lambda a, b: automatic_pl(
                        db.session, sid, a, b),
                )
                figures.pop((line, first), None)
                if cents is not None:
                    figures[line, first] = cents, there[line]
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
            right = book.with_figures(first, last, figures)
            assert {x.key: x.amount_cents for x in [*pl.cost, *pl.expenses]} == (
                right), ("figures", first, figures, where)
            assert [x.key for x in pl.expenses] == [
                line for line in right if line == STORE_USE], where
            less += sum(
                right.get(line, 0) != said
                for (line, month), (said, _then) in figures.items()
                if month == first)
            both += pl.cost_cents + pl.expenses_cents
        whole = retail_pl(db.session, sid, MONTHS[0][0], MONTHS[1][1])
        assert whole.cost_cents + whole.expenses_cents == both, (
            "both months", where)
    return less


def test_a_changed_figure_is_really_asked():
    """These stores have one that had to be less, again and again."""
    with db_session():
        assert sum(_run(seed) for seed in (0, 8, 12)) >= 50


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_book_is_what_the_notebook_says(seed):
    with db_session():
        _run(seed)
