"""Money typed on a field of the store's own called like a built-in line
("EBT", "Cash purchases"...) is on a day once, whatever is deleted, added
again, placed, sent again, locked and opened, in any order: random stores
through the real services against a hand count.

The hand count is one sentence: a day's money for a line is what a person
typed on the store's own field, while that field is there or holds
something that day; else what the register (or the vendors' cash
invoices) says, when the built-in line is on. It shares no code with the
app. ``VERIFY_SEEDS`` runs more stores (``VERIFY_SEEDS=0-200``).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from api.Modules.Catalog.Models import PurchaseInvoice, Vendor
from api.Modules.PosImport.Models import PosMiscSummaryMovement as Msm
from api.Modules.StoreBook.Models import StoreBookLine
from api.Modules.StoreBook.Services import (
    get_cents, get_or_create_entry, set_lock, update_entry,
)
from api.Modules.StoreBook.Services.cash_purchases import (
    cash_days, cash_part, follow_invoices,
)
from api.Modules.StoreBook.Services.lines import (
    add_line, bring_back, delete_line, layout_for, off_lines, update_line,
)
from api.Modules.StoreBook.Services.payment_types import (
    check_line_name, save_payment_types,
)
from api.Modules.StoreBook.Services.register_day import (
    is_pending, pull_register_day, register_day, take_register_days,
)
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session
from tests.Modules.Catalog.test_verify_random import _seeds
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _header, _seed_reports, _setup_departments, _store,
)

DAYS = [DAY + timedelta(days=n) for n in range(4)]
CASH = "paid_out_purchases"
# The built-in line -> its name, the payment number and its kind.
LINES: dict[str, tuple[str, str | None, str | None]] = {
    "ebt": ("EBT", "8", "ebt"),
    "house_account": ("House account", "70", "house"),
    "loyalty_rewards": ("Loyalty rewards", "71", "loyalty"),
    "safe_drop": ("Safe drop", None, None),
    CASH: ("Cash purchases", None, None),
}


@dataclass
class Paper:
    """What a person would keep in a notebook."""
    # The built-in lines that are on. EBT (number 8) is, in every store.
    on: set[str] = field(default_factory=lambda: {"ebt", CASH})
    mine: dict[str, str] = field(default_factory=dict)      # line -> the field
    there: set[str] = field(default_factory=set)            # not deleted
    typed: dict[tuple[date, str], int] = field(default_factory=dict)
    rung: dict[tuple[date, str], int] = field(default_factory=dict)
    bills: dict[date, int] = field(default_factory=dict)
    placed: set[str] = field(default_factory=lambda: {"ebt"})

    def says(self, day: date, key: str) -> int:
        typed = self.typed.get((day, key), 0)
        if key in self.there or typed:
            return typed
        if key not in self.on:
            return 0
        rung = self.rung[day, key]
        return max(rung, self.bills.get(day, 0)) if key == CASH else rung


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


def _open(sid: int, day: date) -> None:
    """A person opens the day: it takes what the register has for it."""
    entry = get_or_create_entry(db.session, sid, day)
    figures = register_day(db.session, sid, day)
    assert figures.ready, figures.problem
    if entry.locked_at is None and is_pending(entry, figures):
        pull_register_day(db.session, entry)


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
    s.commit()
    done: list[tuple[str, str, int]] = []

    for step in range(steps):
        act = dice.choice([
            "open", "open", "register", "type", "type", "type", "type", "type",
            "delete", "add again", "lock", "unlock", "place", "place",
            "switch on", "switch on", "invoice", "sent again"])
        key, day = dice.choice(list(LINES)), dice.choice(DAYS)
        name, code, kind = LINES[key]
        if act == "open":
            _open(sid, day)
        elif act == "register":
            take_register_days(s, sid, DAYS)
        elif act == "type":
            entry = get_or_create_entry(s, sid, day)
            shown = key in paper.there or paper.typed.get((day, key))
            if key not in paper.mine or not shown or entry.locked_at:
                continue
            cents = dice.choice([0, 500, 700, 900, -300, paper.rung[day, key]])
            update_entry(s, entry, {paper.mine[key]: cents})
            paper.typed[day, key] = cents
        elif act == "delete" and key in paper.there:
            line_id = int(paper.mine[key].partition(":")[2])
            delete_line(s, sid, paper.mine[key])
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
            _open(sid, day)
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
        elif act == "sent again" and code:
            paper.rung[day, key] = dice.choice([0, 500, 1_100])
            s.query(Msm).filter_by(
                store_id=sid, summary_sub_code="MOP", end_date=day,
                summary_sub_code_modifier=code,
            ).update({"summary_amount_cents": paper.rung[day, key]})
        else:
            continue
        s.commit()
        done.append((act, key, day.day))

    kept = 0
    for day in DAYS:
        set_lock(s, get_or_create_entry(s, sid, day), locked=False, user_id=1)
        _open(sid, day)
    s.commit()
    assert paper.on == set(LINES) - off_lines(s, sid), (seed, done)
    counts = cash_days(s, sid, DAYS[0], DAYS[-1])
    for day in DAYS:
        entry = get_or_create_entry(s, sid, day)
        shown = {
            box["key"] for column in layout_for(s, sid, entry)
            if column["column"] == "tenders"
            for section in column["sections"] for box in section["fields"]}
        for key in LINES:
            where = (seed, day.day, key, done)
            typed, want = paper.typed.get((day, key), 0), paper.says(day, key)
            holds = {
                k: get_cents(entry, k) for k in (key, paper.mine.get(key))
                if k and get_cents(entry, k)}
            assert sum(holds.values()) == want, where
            # On a line the day shows, and never on two.
            assert set(holds) <= shown and len(holds) == bool(want), where
            if key == CASH:
                assert counts[day].counts == want - typed, where
            if typed and key not in paper.there:
                assert key not in shown, where
                kept += 1
        # And the day asks for nothing more.
        assert not is_pending(entry, register_day(s, sid, day)), (seed, day.day, done)
    return kept


def test_a_day_really_keeps_its_money_on_a_deleted_field():
    """These stores have such a day, again and again."""
    with db_session():
        assert sum(_run(seed) for seed in (0, 14, 20, 44)) >= 9


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_book_has_its_money_once(seed):
    with db_session():
        _run(seed)
