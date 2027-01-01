"""Money typed on a field of the store's own called like a built-in line
("EBT", "Cash Purchases"...) is on a day once, whatever is deleted, added
again, placed, sent again, emptied, taken with Use, locked and opened, in
any order. A department or a payment type that sold something may be on
the field: its delete is refused, feed on or off, until a person puts that
somewhere else. Random stores through the real services against a hand
count.

The hand count is one sentence: a day's money for a line is what a person
typed on the store's own field, while that holds something that day; else
what they typed on the built-in line; else what the register (or the
vendors' cash invoices) says, when the built-in line is on. What the
register says of the store's own field is there while its number is on it.
It shares no code with the app. ``VERIFY_SEEDS`` runs more stores
(``VERIFY_SEEDS=0-200``).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from api.Modules.Billing.Models import StoreFeatureOverride
from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
from api.Modules.DayClose.Models import Department
from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
from api.Modules.StoreBook.Models import (
    StoreBookAccount, StoreBookLine, StorePaymentType,
)
from api.Modules.StoreBook.Services import (
    get_cents, get_or_create_entry, restore_original, set_lock, update_entry,
)
from api.Modules.StoreBook.Services.cash_purchases import (
    cash_days, cash_part, follow_invoices,
)
from api.Modules.StoreBook.Services.department_line import place_departments
from api.Modules.StoreBook.Services.lines import (
    StoreBookError, add_line, bring_back, delete_line, layout_for, off_lines, update_line,
)
from api.Modules.StoreBook.Services.payment_types import (
    check_line_name, save_payment_types,
)
from api.Modules.StoreBook.Services.register_day import (
    REGISTER_DAY_FLAG, is_pending, pull_register_day, register_day,
    take_register_days,
)
from api.Modules.StoreBook.Services.stand_ins import stand_ins
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session
from tests.Modules.Catalog.test_verify_random import _seeds
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _header, _seed_reports, _setup_departments, _store,
)

DAYS = [DAY + timedelta(days=n) for n in range(4)]
CASH = "paid_out_purchases"
SIX = 500       # payment type 6, on every day of ``_seed_reports``
# The built-in line -> its name, the payment number and its kind.
LINES: dict[str, tuple[str, str | None, str | None]] = {
    "ebt": ("EBT", "8", "ebt"),
    "house_account": ("House Account", "70", "house"),
    "loyalty_rewards": ("Loyalty Rewards", "71", "loyalty"),
    "safe_drop": ("Safe Drop", None, None),
    CASH: ("Cash Purchases", None, None),
}


@dataclass
class Paper:
    """What a person would keep in a notebook."""
    # The built-in lines that are on. EBT (number 8) is, in every store.
    on: set[str] = field(default_factory=lambda: {"ebt", CASH})
    mine: dict[str, str] = field(default_factory=dict)      # line -> the field
    there: set[str] = field(default_factory=set)            # not deleted
    typed: dict[tuple[date, str], int] = field(default_factory=dict)
    # Typed on the built-in line itself.
    said: dict[tuple[date, str], int] = field(default_factory=dict)
    rung: dict[tuple[date, str], int] = field(default_factory=dict)
    bills: dict[date, int] = field(default_factory=dict)
    placed: set[str] = field(default_factory=lambda: {"ebt"})
    # The line whose own field payment type 6 fills, and the days a person
    # typed 0 there.
    six: str | None = None
    noughts: set[date] = field(default_factory=set)

    def own(self, day: date, key: str) -> int:
        """What the store's own field holds."""
        fills = key == self.six and day not in self.noughts
        return self.typed.get((day, key)) or (SIX if fills else 0)

    def write_own(self, day: date, key: str, cents: int | None) -> None:
        """The register's figure typed over itself is the register's."""
        self.typed[day, key] = cents or 0
        if key == self.six:
            self.noughts.discard(day)
            if cents == SIX:
                self.typed[day, key] = 0
            elif cents == 0:
                self.noughts.add(day)

    def heard(self, day: date, key: str) -> int:
        """What the day shows as the register's for the line: nothing for
        a number nobody placed, or for safe drops that are not counted."""
        known = key in self.placed or key == CASH or (
            LINES[key][1] is None and key in self.on)
        return self.rung[day, key] if known else 0

    def by_itself(self, day: date, key: str) -> int:
        """The built-in line with nobody's number in it."""
        rung = self.rung[day, key]
        return max(rung, self.bills.get(day, 0)) if key == CASH else rung

    def built_in(self, day: date, key: str) -> int:
        """What the built-in line holds."""
        if self.typed.get((day, key)) or key not in self.on:
            return 0
        said = self.said.get((day, key))
        return self.by_itself(day, key) if said is None else said

    def write(self, day: date, key: str, cents: int | None, *, used: bool = False) -> None:
        """On the built-in line. The figure that is there by itself is
        nobody's number, a 0 only when it was taken with Use."""
        self.said.pop((day, key), None)
        if cents is not None and (
            cents != self.by_itself(day, key) or not (cents or used)
        ):
            self.said[day, key] = cents

    def taken(self, day: date) -> None:
        """The register's figures came onto the day: one that says what
        the person said is the register's from then on."""
        for key in LINES:
            if key != CASH and self.said.get((day, key)) and (
                self.said[day, key] == self.rung[day, key]
            ):
                del self.said[day, key]


def _sent(sid: int, day: date, key: str, cents: int, n: int) -> None:
    """The register's row for the line on that day's close."""
    s, code = db.session, LINES[key][1]
    if key == CASH:
        s.query(Msm).filter_by(
            store_id=sid, summary_code="payouts", summary_sub_code="vendorPay",
            end_date=day).delete()
        s.query(Msm).filter_by(
            store_id=sid, summary_code="payouts", end_date=day,
        ).update({"summary_amount_cents": -cents})
        return
    s.add(Msm(
        **_header(sid, n, day=day),
        summary_code="sales" if code else "safeDrop",
        summary_sub_code="MOP" if code else "total",
        summary_sub_code_modifier=code, summary_amount_cents=cents))


def _feed(sid: int, on: bool) -> None:
    """Whether the register fills this store's book."""
    db.session.query(StoreFeatureOverride).filter_by(
        store_id=sid, flag_key=REGISTER_DAY_FLAG).update({"enabled": on})
    db.session.flush()


def _put_a_department_on(sid: int, line: str) -> None:
    """One that sold nothing: the register has 0.00 for the line."""
    dept = Department(
        store_id=sid, name=f"On {line}", department_type="service", is_active=True)
    db.session.add(dept)
    db.session.flush()
    db.session.add(StoreBookAccount(
        store_id=sid, department_id=dept.id, line=line, effect=1))
    db.session.flush()


def _free(sid: int, line: str) -> None:
    """A person puts what is on the field somewhere else: the department on
    no line, number 6 among the cards."""
    s = db.session
    there = [int(d) for (d,) in s.query(StoreBookAccount.department_id).filter_by(
        store_id=sid, line=line)]
    place_departments(
        s, sid, [{"department_id": d, "line": "none"} for d in there], user_id=1)
    if s.query(StorePaymentType).filter_by(store_id=sid, line=line).first():
        save_payment_types(
            s, sid, [{"code": "6", "place": "card", "name": "Six"}], user_id=1)


def _put_number_6_on(sid: int, line: str) -> None:
    db.session.add(StorePaymentType(
        store_id=sid, code="6", place="own", name="Six", line=line))
    db.session.flush()


def _open(paper: Paper, sid: int, day: date) -> None:
    """A person opens the day: it takes what the register has for it."""
    entry = get_or_create_entry(db.session, sid, day)
    figures = register_day(db.session, sid, day)
    assert figures.ready, figures.problem
    if entry.locked_at is None and is_pending(entry, figures):
        pull_register_day(db.session, entry)
        paper.taken(day)


def _run(seed: int, steps: int = 34) -> int:
    """Returns how often a day kept its money on a deleted field."""
    dice, paper, s = random.Random(seed), Paper(), db.session
    sid = _store(f"df-{seed}")
    s.get(Store, sid).business_type = "cstore"
    _setup_departments(sid)
    _flag_on(sid)
    for day in DAYS:
        _seed_reports(sid, day=day)
        for n, key in enumerate(LINES, 200):
            paper.rung[day, key] = dice.choice([0, 500, 700, 1_300])
            _sent(sid, day, key, paper.rung[day, key], n)
    vendor = Vendor(store_id=sid, name="Frio")
    s.add(vendor)
    # With something on the store's own field: the delete names it.
    held: set[str] = set()
    for key, (name, code, _kind) in LINES.items():
        if dice.random() < 0.7:
            if key == CASH:
                update_line(s, sid, key, hidden=True, user_id=1)
            line = add_line(
                s, sid, name=name, column="tenders", user_id=1,
                category=dice.choice(["expense", "tender"]))
            paper.mine[key] = f"line:{line.id}"
            paper.there.add(key)
            paper.on.discard(key)
            if dice.random() < 0.3:
                _put_a_department_on(sid, paper.mine[key])
                held.add(key)
            if dice.random() < 0.5 and paper.six is None:
                _put_number_6_on(sid, paper.mine[key])
                paper.six = key
                held.add(key)
    s.commit()
    done: list[tuple[str, str, int]] = []

    for step in range(steps):
        act = dice.choice([
            "open", "open", "register", "type", "type", "type", "type", "type",
            "type", "type", "use", "delete", "delete", "delete", "delete",
            "add again", "lock", "unlock", "unlock", "place", "place", "switch on", "switch on",
            "invoice", "sent again", "sent again"])
        key, day = dice.choice(list(LINES)), dice.choice(DAYS)
        name, code, kind = LINES[key]
        if act == "open":
            _open(paper, sid, day)
        elif act == "register":
            for taken in take_register_days(s, sid, DAYS):
                paper.taken(taken)
        elif act in ("type", "use"):
            # On the page, so on an open day that took its figures.
            entry = get_or_create_entry(s, sid, day)
            own = key in paper.there or bool(paper.typed.get((day, key)))
            if entry.locked_at or not (own or key in paper.on):
                continue
            _open(paper, sid, day)
            box = paper.mine[key] if own else key
            built_in = not own
            cents = dice.choice(
                [None, 0, 500, 700, 900, -300, paper.rung[day, key]])
            if act == "use":
                cents = paper.heard(day, key)
                if own and key in paper.there or not cents and key != CASH:
                    continue
                restore_original(s, entry, box)
            else:
                update_entry(s, entry, {box: cents})
            if own:
                paper.write_own(day, key, cents)
                # Taken off a deleted one, it is said of the built-in one.
                built_in = not cents and key not in paper.there and key in paper.on
            if built_in:
                paper.write(day, key, cents, used=act == "use")
        elif act == "delete" and key in paper.there:
            line_id = int(paper.mine[key].partition(":")[2])
            _feed(sid, dice.random() < 0.5)
            if key in held:
                with pytest.raises(StoreBookError):
                    delete_line(s, sid, paper.mine[key])
                _feed(sid, True)
                if dice.random() < 0.3:
                    continue
                _free(sid, paper.mine[key])
                held.discard(key)
                if key == paper.six:
                    paper.six = None
                    paper.noughts.clear()
            delete_line(s, sid, paper.mine[key])
            _feed(sid, True)
            paper.there.discard(key)
            if key in paper.placed:
                paper.on.add(key)
            if s.query(StoreBookLine.id).filter_by(id=line_id).first() is None:
                assert not any(paper.typed.get((d, key)) for d in DAYS)
                del paper.mine[key]
        elif act == "add again" and key in paper.mine and (
            key not in paper.there | paper.on
        ):
            check_line_name(s, sid, name, column="tenders")
            assert bring_back(s, sid, name=name, column="tenders", user_id=1)
            paper.there.add(key)
        elif act == "lock":
            _open(paper, sid, day)
            set_lock(s, get_or_create_entry(s, sid, day), locked=True, user_id=1)
        elif act == "unlock":
            set_lock(s, get_or_create_entry(s, sid, day), locked=False, user_id=1)
        elif act == "place" and code and key not in paper.placed:
            save_payment_types(
                s, sid, [{"code": code, "place": kind, "name": name}], user_id=1)
            paper.placed.add(key)
            if key not in paper.there:
                paper.on.add(key)
        elif act == "switch on" and not code and key not in paper.there | paper.on:
            update_line(s, sid, key, hidden=False, user_id=1)
            paper.on.add(key)
        elif act == "invoice":
            cents = dice.choice([400, 800, 1_500])
            bill = PurchaseInvoice(
                store_id=sid, vendor_id=vendor.id, invoice_number=f"{seed}-{step}",
                invoice_date=day, paid_on=day, paid_from_register=True,
                subtotal_cents=cents, status="paid")
            s.add(bill)
            s.flush()
            paper.bills[day] = paper.bills.get(day, 0) + cents
            follow_invoices(s, sid, was=[], now=[cash_part(bill)])
        elif act == "sent again":
            paper.rung[day, key] = cents = dice.choice([0, 500, 1_100])
            if key == CASH:
                _sent(sid, day, key, cents, 0)
            else:
                s.query(Msm).filter_by(
                    store_id=sid, end_date=day, summary_sub_code_modifier=code,
                    summary_code="sales" if code else "safeDrop",
                    summary_sub_code="MOP" if code else "total",
                ).update({"summary_amount_cents": cents})
        else:
            continue
        s.commit()
        done.append((act, key, day.day))
        # Also on a day that is locked, or that nobody opened since.
        for at, cash in cash_days(s, sid, DAYS[0], DAYS[-1]).items():
            assert not (paper.typed.get((at, CASH)) and cash.counts), (seed, at.day, done)
            entry = get_or_create_entry(s, sid, at)
            assert not any(
                get_cents(entry, key) and get_cents(entry, own)
                for key, own in paper.mine.items()), (seed, at.day, done)

    kept = 0
    # A day reads the same whether the feed is on or not.
    there = [stand_ins(s, get_or_create_entry(s, sid, day)) for day in DAYS]
    _feed(sid, False)
    assert there == [
        stand_ins(s, get_or_create_entry(s, sid, day)) for day in DAYS], (seed, done)
    _feed(sid, True)
    for day in DAYS:
        set_lock(s, get_or_create_entry(s, sid, day), locked=False, user_id=1)
        _open(paper, sid, day)
    s.commit()
    assert paper.on == set(LINES) - off_lines(s, sid), (seed, done)
    counts = cash_days(s, sid, DAYS[0], DAYS[-1])
    for day in DAYS:
        entry, figures = get_or_create_entry(s, sid, day), register_day(s, sid, day)
        shown = {
            box["key"] for column in layout_for(s, sid, entry)
            if column["column"] == "tenders"
            for section in column["sections"] for box in section["fields"]}
        for key in LINES:
            where = (seed, day.day, key, done)
            typed, own = paper.own(day, key), paper.mine.get(key)
            holds = {
                k: get_cents(entry, k) for k in (key, own)
                if k and get_cents(entry, k)}
            want = {own: typed, key: paper.built_in(day, key)}
            assert holds == {k: v for k, v in want.items() if v}, where
            # On a line the day shows.
            assert set(holds) <= shown, where
            if key == CASH:
                assert counts[day].counts == want[key], where
            if typed and key not in paper.there:
                assert key not in shown, where
                assert figures.beside.get(str(own), 0) == paper.heard(day, key), where
                kept += 1
            else:
                assert own not in figures.beside, where
        # And the day asks for nothing more.
        assert not is_pending(entry, figures), (seed, day.day, done)
    return kept


def test_a_day_really_keeps_its_money_on_a_deleted_field():
    """These stores have such a day, again and again."""
    with db_session():
        assert sum(_run(seed) for seed in (6, 8, 49, 50, 57)) >= 13


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_book_has_its_money_once(seed):
    with db_session():
        _run(seed)
