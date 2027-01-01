"""Random stores against a notebook: the bank and the vendors' invoices
in any order, with every answer a person can give in between.

The notebook is the sentences of ``SCENARIOS.md`` "The bank row that paid
it", written down by hand below; it shares no code with the app.
``BANK_ROW_SEEDS`` runs more stores (``BANK_ROW_SEEDS=0-200``)."""
from __future__ import annotations

import os
import random
from collections import Counter
from datetime import date, timedelta
from itertools import combinations

import pytest

from tests._expenses import lines, new_shop
from tests._modules import give_admin_boxes, set_store_modules
from tests.Modules.BankSync.test_reconcile_engine import _get, _rule
from tests.Modules.Catalog.test_bank_rows import (
    D, PURCHASES, Shop, _bank_says, _goods, _paid, _payment,
)

WORDS = ("CHECK 1041", "CHECK 1042", "CHECK 1043", "FRIO ACH DEBIT", "ONLINE PAYMENT")
ALL = "from=2026-10-01&to=2027-03-31"


def _seeds() -> range:
    first, _, last = os.environ.get("BANK_ROW_SEEDS", "0-6").partition("-")
    return range(int(first), int(last or int(first) + 1))


def pairs(rows: dict[int, list]) -> int:
    """How many of these rows can have a paper of their own: every way is
    tried."""
    if not rows:
        return 0
    (_, papers), *rest = rows.items()
    return max(pairs(dict(rest)), *(
        1 + pairs({t: [x for x in theirs if x != p] for t, theirs in rest})
        for p in papers), 0)


class Notebook:
    def __init__(self) -> None:
        self.app = lambda t: _get(t)[0]     # which of the rows it took
        self.papers: dict[int, dict] = {}   # vendor, total, day, pay (as typed), given
        # cents, day, words, tag, whether the rule gave it, papers, and the
        # papers it had until one of the two was changed
        self.rows: dict[int, dict] = {}
        self.no: set[tuple[int, int]] = set()

    # ── What a paper says now: what was typed, and over its empty
    #    boxes what a yes wrote ──
    def pay(self, i: int) -> tuple:
        return self.papers[i]["given"] or self.papers[i]["typed"]

    def holder(self, i: int) -> int | None:
        return next((t for t, r in self.rows.items() if i in r["papers"]), None)

    def payments(self) -> list[list[int]]:
        """Papers nobody holds, one check together."""
        together: dict[tuple, list[int]] = {}
        for i, p in self.papers.items():
            status, how, _on, number = self.pay(i)
            if how == "cash" or self.holder(i):
                continue
            key = (p["vendor"], number) if status == "paid" and number else (i,)
            together.setdefault(key, []).append(i)
        return list(together.values())

    def total(self, ids) -> int:
        return sum(self.papers[i]["total"] for i in ids)

    def fits(self, t: int, *, every: bool = False) -> list[list[int]]:
        row = self.rows[t]
        return [] if row["tag"] else self.could_be(t, every=every)

    def could_be(self, t: int, *, every: bool = False) -> list[list[int]]:
        row = self.rows[t]
        if row["gone"]:
            return []
        found, same = [], []
        for ids in self.payments():
            number = self.pay(ids[0])[3]
            day = max(date.fromisoformat(self.pay(i)[2] or self.papers[i]["day"]) for i in ids)
            if (self.total(ids) != -row["dollars"]
                    or not -90 <= (day - row["day"]).days <= 20
                    or any((t, i) in self.no for i in ids)
                    or number and row["number"] and number != row["number"]):
                continue
            found.append(ids)
            if number and number == row["number"]:
                same.append(ids)
        return found if every or not same else same

    def settle(self, rule: str) -> None:
        """What happens by itself: the sure checks, then the rule on
        "FRIO". Each paper of Frio's is one payment, so it keeps one row
        back and no more: of the rows it could be and no person spoke of,
        as many stay without a name as there are papers for them, whichever
        they are. A row whose paper was changed waits whatever it could be,
        and its own paper is first of all its own."""
        sure = {}
        for t, row in self.rows.items():
            mine = [f for f in self.fits(t) if row["number"] and self.pay(f[0])[3] == row["number"]]
            if mine:
                sure[t] = mine
        wanted = Counter(i for found in sure.values() for ids in found for i in ids)
        for t, found in sure.items():
            if len(found) == 1 and all(wanted[i] == 1 for i in found[0]):
                self.rows[t].update(
                    tag="vendor_invoice", papers=list(found[0]), was=set())
        before = {
            t: own for t, row in self.rows.items() if not row["tag"]
            if (own := [ids for ids in self.fits(t) if row["was"] & set(ids)])}
        unsaid = {
            t: [ids for ids in self.could_be(t) if self.papers[ids[0]]["name"] == "Frio"]
            for t, row in self.rows.items()
            if t not in before and not row["gone"] and row["words"].startswith("FRIO")
            and (not row["tag"] or row["ruled"])}
        named = [t for t in unsaid if self.app(t) == rule]
        asks = {t: fits for t, fits in unsaid.items() if t not in named}
        assert not any(self.rows[t]["was"] for t in named), self.rows
        sure_of_one = {t: fits for t, fits in asks.items() if not self.rows[t]["was"]}
        assert pairs(before | sure_of_one) == pairs(before) + len(sure_of_one), self.rows
        assert pairs(before | asks) == pairs(before | unsaid), self.rows
        for t in unsaid:
            self.rows[t].update(tag=rule if t in named else "", ruled=t in named)

    def yes(self, t: int, ids: list[int]) -> None:
        row = self.rows[t]
        row.update(tag="vendor_invoice", papers=sorted(ids), ruled=False, was=set())
        for i in ids:
            _status, how, on, number = self.pay(i)
            how = how or ("check" if row["number"] else "bank")
            self.papers[i]["given"] = (
                "paid", how, on or row["day"].isoformat(),
                number or (row["number"] if how == "check" else ""))

    def let_go(self, t: int, *, back: bool, no: bool) -> None:
        row = self.rows[t]
        for i in row["papers"]:
            if not back:                    # the paper keeps what it says
                self.papers[i]["typed"] = self.pay(i)
            self.papers[i]["given"] = None
            if no:
                self.no.add((t, i))
        row.update(tag="", papers=[], was=set() if no else set(row["papers"]))


class Store:
    def __init__(self, client, seed: int) -> None:
        self.rnd = random.Random(seed)
        self.shop = Shop(client, new_shop())
        give_admin_boxes(self.shop.store_id, "purchases.delete")
        self.book = Notebook()
        self.rent = self.shop.name("Rent")
        _rule(self.shop.store_id, "FRIO", self.rent)
        self.vendors = {name: self.shop.vendor(name) for name in ("Frio", "Coke")}

    def _pay(self, day: date) -> dict:
        how = self.rnd.choice(("open", "open", "check", "check", "check", "empty", "bank", "cash"))
        if how == "open":
            return {"status": "open"}
        number = self.rnd.choice(("1041", "1042", "1043", "2077")) if how == "check" else ""
        return {**_paid("check" if how in ("check", "empty") else how, day),
                "check_number": number}

    # ── What can happen ──
    def paper(self) -> None:
        day = D + timedelta(days=self.rnd.randint(0, 12))
        name, total = self.rnd.choice(("Frio", "Frio", "Coke")), self.rnd.choice((50, 30, 20, 20, 60, -10))
        saved = self.shop.invoice(self.vendors[name], total, day, **self._pay(day))
        self.book.papers[saved["id"]] = {
            "vendor": self.vendors[name], "name": name, "total": total,
            "day": day.isoformat(), "typed": _payment(saved), "given": None}
        self.book.settle(self.rent)

    def bank(self) -> None:
        for _ in range(self.rnd.choice((1, 1, 2))):
            day = D + timedelta(days=self.rnd.randint(-2, 30))
            dollars = -self.rnd.choice((50, 50, 30, 20, 20, 60, 70, 100))
            words = self.rnd.choice(WORDS)
            if self.rnd.random() < .1:
                dollars, words = 10, "VENDOR CREDIT"
            txn = self.shop.txn(dollars, words, day)
            self.book.rows[txn] = {
                "dollars": dollars, "day": day, "words": words, "tag": "", "papers": [],
                "ruled": False, "was": set(),
                "number": words[6:] if words.startswith("CHECK") else "", "gone": False}
        self.sync()

    def sync(self) -> None:
        self.shop.sync()
        self.book.settle(self.rent)

    def say_yes(self) -> None:
        asked = [t for t in self.book.rows if self.book.fits(t)]
        if asked:
            t = self.rnd.choice(asked)
            ids = self.rnd.choice(self.book.fits(t))
            self.shop.yes(t, *({"id": i} for i in ids))
            self.book.yes(t, ids)
            self.sync()

    def tick(self) -> None:
        """Any papers of one vendor that come to the amount, whatever the
        row's other answer was."""
        free = [i for i in self.book.papers
                if not self.book.holder(i) and self.book.pay(i)[1] != "cash"]
        ways = [
            (t, list(ids)) for t, row in self.book.rows.items()
            if not row["gone"] and row["tag"] != "vendor_invoice"
            for n in (1, 2, 3) for ids in combinations(free, n)
            if self.book.total(ids) == -row["dollars"]
            and len({self.book.papers[i]["vendor"] for i in ids}) == 1
        ]
        if ways:
            t, ids = self.rnd.choice(ways)
            self.shop.yes(t, *({"id": i} for i in ids))
            self.book.yes(t, ids)
            self.sync()

    def say_no(self) -> None:
        asked = [t for t in self.book.rows if self.book.fits(t)]
        if asked:
            t = self.rnd.choice(asked)
            self.shop.no(t)
            self.book.no |= {(t, i) for ids in self.book.fits(t, every=True) for i in ids}
            self.book.no |= {(t, i) for i in self.book.rows[t]["was"]}
            self.book.rows[t]["was"] = set()
            self.sync()

    def undo(self) -> None:
        held = [t for t, row in self.book.rows.items() if row["papers"]]
        if held:
            t = self.rnd.choice(held)
            # Undo, or another category: both let the papers go.
            tag = self.rnd.choice(("", "", self.rent, "ignore"))
            if tag:
                self.shop.pick(t, tag)
            else:
                self.shop.undo(t)
            self.book.let_go(t, back=True, no=True)
            self.book.rows[t]["tag"] = tag
            self.sync()

    def change(self) -> None:
        if not self.book.papers:
            return
        i = self.rnd.choice(list(self.book.papers))
        paper, t = self.book.papers[i], self.book.holder(i)
        what = self.rnd.choice(("total", "pay", "notes", "delete"))
        if what == "delete":
            self.shop.delete_invoice({"id": i})
        elif what == "notes":
            self.shop.put({"id": i}, notes="Left at the back door")
            return
        elif what == "total":
            paper["total"] = self.rnd.choice([n for n in (50, 30, 20, 60) if n != paper["total"]])
            self.shop.put({"id": i}, paper_total=paper["total"], lines=[_goods(paper["total"])],
                          another_paper=True)
        else:
            day = date.fromisoformat(paper["day"]) + timedelta(days=self.rnd.randint(0, 5))
            new = self._pay(day)
            while t and new.get("paid_how") in ("check", "bank"):
                new = self._pay(day)        # test_undo_keeps_what_was_typed_since
            self.shop.put({"id": i}, **new)
        if t:
            self.book.let_go(t, back=False, no=False)
        if what == "pay":
            paper["typed"] = (
                new["status"], new.get("paid_how", ""), new.get("paid_on"),
                new.get("check_number", ""))
        if what == "delete":
            del self.book.papers[i]
            for row in self.book.rows.values():
                row["was"] -= {i}
            self.book.no = {(row, p) for row, p in self.book.no if p != i}
        self.book.settle(self.rent)

    def bank_changes(self) -> None:
        live = [t for t, row in self.book.rows.items() if not row["gone"]]
        if not live:
            return
        t = self.rnd.choice(live)
        row = self.book.rows[t]
        if self.rnd.random() < .5:
            _bank_says(t, status="void")
            row["gone"] = True
            row["was"] = set()
        else:
            row["dollars"] -= 7
            _bank_says(t, amount_cents=row["dollars"] * 100)
        if row["papers"]:
            self.book.let_go(t, back=True, no=False)
        self.sync()

    def off_and_on(self) -> None:
        set_store_modules(self.shop.store_id, PURCHASES, enabled=False)
        assert self.shop.waiting() == []
        set_store_modules(self.shop.store_id, PURCHASES)

    # ── The app says what the notebook says ──
    def compare(self, after: str) -> None:
        shown = {
            r["id"]: r for tab in ("to_reconcile", "reconciled") for r in
            self.shop.call("get", f"/bank/transactions?tab={tab}&per_page=200")["rows"]}
        for t, row in self.book.rows.items():
            if row["gone"]:                 # counts nowhere, whatever a rule calls it
                assert _get(t)[0] != "vendor_invoice", (after, t, row)
            else:
                assert _get(t)[0] == row["tag"], (after, t, row)
            if t not in shown:
                assert row["gone"], (after, t)
                continue
            said = shown[t]["vendor_payment"]
            fits = self.book.fits(t)
            if row["papers"]:
                assert shown[t]["answer"] == "vendor_invoice", (after, t)
                assert sorted(i["id"] for i in said["invoices"]) == sorted(row["papers"]), after
                assert said["total"] == -row["dollars"], after
            else:
                assert shown[t]["vendor_choices"] == len(fits), (after, t, row, fits)
                assert bool(said) == bool(fits), (after, t)
                if fits:
                    assert sorted(i["id"] for i in said["invoices"]) in map(sorted, fits), after
        listed = self.shop.call("get", "/catalog/invoices?per_page=100")["rows"]
        assert {i["id"]: _payment(i) for i in listed} == {
            i: self.book.pay(i) for i in self.book.papers}, after

    def count(self) -> None:
        """Every dollar once: an invoice as an invoice, a rent as a rent."""
        for i in self.book.papers:
            self.shop.put({"id": i}, verify=True)
        self.compare("verified")
        said = self.shop.pl(ALL)
        bought = 100 * sum(p["total"] for p in self.book.papers.values())
        rent = -100 * sum(
            r["dollars"] for r in self.book.rows.values()
            if r["tag"] == self.rent and not r["gone"])
        assert lines(said, "cost").get(("invoices", "invoices"), 0) == bought
        assert lines(said, "expenses").get(("bank", "Rent"), 0) == rent


@pytest.mark.parametrize("seed", _seeds())
def test_a_random_store_and_its_bank(client, seed):
    store = Store(client, seed)
    todo = (
        [store.paper] * 5 + [store.bank] * 5 + [store.say_yes] * 3 + [store.tick] * 2
        + [store.change] * 4
        + [store.say_no, store.undo, store.undo, store.bank_changes, store.sync, store.off_and_on])
    for n in range(26):
        act = store.rnd.choice(todo)
        act()
        store.compare(f"seed {seed}, step {n}: {act.__name__}")
    store.count()
