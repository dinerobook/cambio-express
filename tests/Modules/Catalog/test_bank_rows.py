"""The bank row that paid a vendor's invoice (``bank_rows.py``). Every
case is a row of ``api/Modules/Catalog/SCENARIOS.md`` "The bank row that
paid it"."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from urllib.parse import urlencode

import pytest

from tests._app import db, db_session
from tests._expenses import Page, lines, new_shop
from tests._modules import give_admin_boxes, set_store_modules, turn_on_retail
from tests.conftest import make_employee_client
from tests.Modules.BankSync.test_reconcile_engine import (
    TXNS, _account, _get, _rule, _run, _txn,
)
from tests.Modules.Monthly.test_transactions_ledger import _entry

D = date(2026, 11, 10)
PURCHASES, MSB = "module_price_book", "module_money_services"
EVERYTHING = dict.fromkeys(("read", "create", "update", "delete"), True)
NOTHING = dict.fromkeys(EVERYTHING, False)


class Shop(Page):
    """A store's Purchases and its Reconcile page, by the routes."""

    def __init__(self, client, store_id: int, token: str | None = None):
        super().__init__(client, store_id, token)
        self.account = _account(store_id)
        self._paper = 100

    def call(self, method: str, url: str, code: int = 200, **body):
        kw = {"json": body} if method in ("post", "put") else {}
        answer = self._call(method, f"/api/v2{url}", **kw)
        assert answer.status_code == code, answer.text
        return answer.json() if code < 400 else answer.json()["detail"]

    # ── Purchases ──
    def vendor(self, name: str = "Frio") -> int:
        return self.call("post", "/catalog/vendors", 201, name=name)["vendor"]["id"]

    def invoice(self, vendor: int, total: float = 50, on: date = D, **fields) -> dict:
        self._paper += 1
        return self.call("post", "/catalog/invoices", 201, **{
            "vendor_id": vendor, "invoice_number": str(self._paper),
            "invoice_date": on.isoformat(), "paper_total": total,
            "lines": [_goods(total)], "another_paper": True, **fields,
        })["invoice"]

    def check(self, vendor: int, number: str = "1042", total: float = 50,
              on: date = D, **fields) -> dict:
        return self.invoice(
            vendor, total, on, **{**_paid("check", on), "check_number": number,
                                  **fields})

    def put(self, invoice: dict, code: int = 200, **fields) -> dict:
        saved = self.call(
            "put", f"/catalog/invoices/{invoice['id']}", code, **fields)
        return saved["invoice"] if code == 200 else saved

    def open(self, invoice: dict) -> dict:
        return self.call("get", f"/catalog/invoices/{invoice['id']}")["invoice"]

    def delete_invoice(self, invoice: dict) -> None:
        give_admin_boxes(self.store_id, "purchases.delete")
        self.call("delete", f"/catalog/invoices/{invoice['id']}")

    # ── The bank ──
    def txn(self, dollars: float = -50, desc: str = "CHECK 1042",
            on: date = D + timedelta(days=3), slug: str = "") -> int:
        return _txn(
            self.store_id, self.account, round(dollars * 100), on, desc, slug)

    def sync(self):
        return _run(self.store_id)

    def row(self, txn: int) -> dict:
        found = [r for r in self.call("get", f"/bank/transactions?q=&per_page=200")
                 ["rows"] if r["id"] == txn]
        assert found, txn
        return found[0]

    def asks(self, txn: int) -> list[list[int]]:
        """The invoices each payment that fits is of, the likeliest first."""
        said = self.call("get", f"/bank/transactions/{txn}/vendor-invoices")
        assert said["joined"] is None
        return [[i["id"] for i in p["invoices"]] for p in said["choices"]]

    def has(self, txn: int) -> list[int]:
        """The invoices the row is joined to."""
        said = self.call("get", f"/bank/transactions/{txn}/vendor-invoices")
        return [i["id"] for i in (said["joined"] or {"invoices": []})["invoices"]]

    def yes(self, txn: int, *invoices: dict, code: int = 200):
        return self.call(
            "post", f"/bank/transactions/{txn}/vendor-invoices", code,
            invoice_ids=[i["id"] for i in invoices])

    def no(self, txn: int, code: int = 200):
        return self.call(
            "post", f"/bank/transactions/{txn}/vendor-invoices/reject", code)

    def undo(self, txn: int, code: int = 200):
        return self.call("post", f"/bank/transactions/{txn}/uncategorize", code)

    def pick(self, txn: int, slug: str, code: int = 200):
        return self.call(
            "post", f"/bank/transactions/{txn}/categorize", code, target_kind=slug)

    def waiting(self) -> list[dict]:
        return [r for r in self.call("get", "/bank/reconcile/expected")["rows"]
                if r["kind"] == "vendor_check"]


def _goods(total: float) -> dict:
    return {"description": "Goods", "quantity": 1, "unit_cost": abs(total),
            "is_return": total < 0}


def _paid(how: str, on: date = D) -> dict:
    return {"status": "paid", "paid_how": how, "paid_on": on.isoformat()}


def _payment(invoice: dict) -> tuple:
    return (invoice["status"], invoice["paid_how"], invoice["paid_on"],
            invoice["check_number"])


def _columns(invoice: dict) -> dict:
    """Every column of the invoice but when it was saved."""
    from api.Modules.Catalog.Models import PurchaseInvoice
    with db_session():
        row = db.session.get(PurchaseInvoice, invoice["id"])
        return {c.name: getattr(row, c.name) for c in row.__table__.columns
                if c.name != "updated_at"}


def _links(store_id: int) -> list[tuple[int, int, str]]:
    from api.Modules.Catalog.Models import InvoiceBankLink
    with db_session():
        return sorted(
            (x.bank_transaction_id, x.invoice_id, x.state) for x in
            db.session.query(InvoiceBankLink).filter_by(store_id=store_id))


def _bank_says(txn: int, **now) -> None:
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        row = db.session.get(BankTransaction, txn)
        for name, value in now.items():
            setattr(row, name, value)
        db.session.commit()


@pytest.fixture
def shop(client) -> Shop:
    """Retail alone, as sign-up leaves it: no timezone."""
    return Shop(client, new_shop())


@pytest.fixture
def both(client) -> Shop:
    store_id = new_shop("msb_hybrid")
    turn_on_retail(store_id)
    return Shop(client, store_id)


@pytest.fixture
def frio(shop) -> int:
    return shop.vendor()


# ── Every kind of row with every kind of paper ───────────────
# Made by the factor list, every two values together at least once:
# row · paper · what happens · store · off and on again.

ROWS = {"N": "CHECK 1042", "V": "FRIO ACH DEBIT", "A": "ONLINE PAYMENT"}
PAPERS = ("open", "number", "no_number", "bank", "two", "back", "other", "cash")
THEN = ("sync", "later", "yes", "undo", "no", "hand", "changed", "deleted",
        "void", "amount")
MADE = """
N cash sync R on,N number later F off,N no_number yes B on,N back undo R off
N open no R on,N other hand R on,N bank changed R on,N two deleted R on
N open void F on,N open amount B off,A cash later B on,A number sync R off
A no_number undo F on,A back yes F on,A open hand F off,A other no F off
A bank deleted F off,A two changed F off,A number void B on,A number amount R on
V cash yes R off,V number undo B on,V no_number sync F off,V back later R on
V open changed B on,V other deleted B on,V bank no B on,V two hand B on
V no_number void R off,V no_number amount F on,N cash undo F on,N cash no R on
N cash void R on,N cash amount R on,N cash changed R on,N cash deleted R on
N cash hand R on,N number no R on,N number changed R on,N number deleted R on
N number hand R on,N number yes R on,N no_number no R on,N no_number changed R on
N no_number deleted R on,N no_number later R on,N no_number hand R on
N back sync B on,N back no R on,N back void R on,N back amount R on
N back changed R on,N back deleted R on,N back hand R on,N open deleted R on
N open later R on,N open sync R on,N open yes R on,N open undo R on
N other void R on,N other amount R on,N other changed R on,N other later R on
N other sync R on,N other yes R on,N other undo R on,N bank void R on
N bank amount R on,N bank later R on,N bank hand R on,N bank sync R on
N bank yes R on,N bank undo R on,N two no R on,N two void R on,N two amount R on
N two later R on,N two sync R on,N two yes R on,N two undo R on
""".replace("\n", ",").split(",")
CASES = [tuple(row.split()) for row in MADE if row]


def test_no_two_values_are_left_out():
    """The table above holds every row, every paper and every event
    together with each other one."""
    assert len(CASES) == len(set(CASES)) == 80
    seen = {(c[a], c[b]) for c in CASES for a in range(5) for b in range(5) if a < b}
    for paper in PAPERS:
        assert {(row, paper) for row in ROWS} <= seen
        assert {(paper, then) for then in THEN} <= seen, paper
    for then in THEN:
        assert {(row, then) for row in ROWS} <= seen, then
        assert {(then, store) for store in "RFB"} <= seen, then


def _write(shop: Shop, frio: int, paper: str) -> list[dict]:
    return {
        "open": lambda: [shop.invoice(frio)],
        "number": lambda: [shop.check(frio)],
        "no_number": lambda: [shop.check(frio, "")],
        "bank": lambda: [shop.invoice(frio, **_paid("bank"))],
        "two": lambda: [shop.check(frio, total=30), shop.check(frio, total=20)],
        "back": lambda: [shop.check(frio, total=60), shop.check(frio, total=-10)],
        "other": lambda: [shop.check(frio, "2077")],
        "cash": lambda: [shop.invoice(frio, **_paid("cash"))],
    }[paper]()


@pytest.mark.parametrize(
    "row,paper,then,store,switch", CASES, ids=["-".join(case) for case in CASES])
def test_every_row_with_every_paper(client, row, paper, then, store, switch):
    store_id = new_shop("cstore" if store == "R" else "msb_hybrid")
    if store != "R":
        turn_on_retail(store_id)
    shop = Shop(client, store_id)
    frio = shop.vendor()
    if store == "F":
        _entry(store_id, D, "check_expense", 50)

    # What is right, from the sentences of SCENARIOS.md alone.
    same_number = row == "N" and paper in ("number", "two", "back")
    fits = paper != "cash" and not (row == "N" and paper == "other")
    by_itself = same_number and store != "F"

    if then == "later":
        txn = shop.txn(desc=ROWS[row])
        shop.sync()
        assert shop.asks(txn) == []
        papers = _write(shop, frio, paper)
    else:
        papers = _write(shop, frio, paper)
        txn = shop.txn(desc=ROWS[row])
        shop.sync()
    ids = [p["id"] for p in papers]
    typed = [_columns(p) for p in papers]
    now = shop.row(txn)
    if by_itself:
        assert (now["answer"], now["vendor_payment"]["total"]) == ("vendor_invoice", 50)
        assert shop.has(txn) == ids
    else:
        assert now["answer"] == "to_review"
        assert shop.asks(txn) == ([ids] if fits else [])
        assert now["vendor_choices"] == int(fits)
        assert now["review_reason"] == (
            "entries_fit" if store == "F" else
            "vendor_invoice" if fits else "no_rule")
    assert [_columns(p) for p in papers] == typed       # nobody said yes

    joined = by_itself
    if then == "yes" and fits:
        shop.yes(txn, *papers)
        joined = True
    elif then in ("undo", "void", "amount", "hand", "changed", "deleted"):
        if paper == "cash":
            assert shop.yes(txn, *papers, code=409)["code"] == "paid_in_cash"
            assert [_columns(p) for p in papers] == typed
        else:
            shop.yes(txn, *papers)
            joined = True

    saved = None
    if joined:
        assert shop.has(txn) == ids
        for p in map(shop.open, papers):
            said_yes = not by_itself
            number = {"other": "2077", "bank": "", "no_number": "", "open": ""}.get(
                paper, "1042")
            how = {"bank": "bank", "open": "check" if row == "N" else "bank"}.get(
                paper, "check")
            if said_yes and how == "check" and not number and row == "N":
                number = "1042"
            on = D + timedelta(days=3) if paper == "open" else D
            assert _payment(p) == ("paid", how, on.isoformat(), number)
            assert p["in_bank"] == {
                "day": (D + timedelta(days=3)).isoformat(), "description": ROWS[row]}
        if then == "undo":
            shop.undo(txn)
        elif then == "void":
            _bank_says(txn, status="void")
            shop.sync()
        elif then == "amount":
            _bank_says(txn, amount_cents=-5_100)
            shop.sync()
        elif then == "changed":
            first = papers[0]
            shop.put(first, paper_total=first["total"] + 7,
                     lines=[_goods(first["total"] + 7)])
            saved = [p["total"] for p in map(shop.open, papers)]
        elif then == "deleted":
            paid = [_payment(shop.open(p)) for p in papers]
            shop.delete_invoice(papers[0])
            assert [_payment(shop.open(p)) for p in papers[1:]] == paid[1:]
        if then in ("undo", "void", "amount", "changed", "deleted"):
            joined = False
            assert _get(txn)[0] == ""
            if then in ("undo", "void", "amount"):
                assert [_columns(p) for p in papers] == typed
    if then == "no":
        if by_itself:
            assert shop.no(txn, 409)["code"] == "already_answered"
        else:
            shop.no(txn)
            assert shop.asks(txn) == []
    shop.sync()
    assert bool(shop.has(txn)) == joined
    if saved:
        assert [p["total"] for p in map(shop.open, papers)] == saved

    if switch == "off":
        before = (shop.row(txn), _links(store_id), shop.has(txn))
        set_store_modules(store_id, PURCHASES, enabled=False)
        shop.sync()
        while_off = shop.row(txn)
        assert (while_off["vendor_payment"], while_off["vendor_choices"]) == (None, 0)
        assert while_off["review_reason"] != "vendor_invoice"
        assert while_off["category_slug"] == ("vendor_invoice" if joined else "")
        set_store_modules(store_id, PURCHASES)
        shop.sync()
        assert (shop.row(txn), _links(store_id), shop.has(txn)) == before


# ── By itself ────────────────────────────────────────────────


def test_the_sync_joins_a_check_by_its_number_and_amount(shop, frio):
    """However each side writes the number."""
    pairs = [("CHECK 1042", "1042"), ("CHK #1043", "#01043"), ("CHECK 0001044", "1044")]
    papers = [
        shop.check(frio, typed, total=50 + n) for n, (_, typed) in enumerate(pairs)]
    rows = [
        (shop.txn(-50 - n, words), paper, _columns(paper))
        for n, ((words, _), paper) in enumerate(zip(pairs, papers))]
    assert shop.sync().invoices == 3
    for txn, paper, typed in rows:
        assert shop.row(txn)["answer"] == "vendor_invoice"
        assert shop.has(txn) == [paper["id"]]
        assert _columns(paper) == typed
    assert shop.sync().invoices == 0


@pytest.mark.parametrize("what", [
    "the amount is another", "two vendors with that number", "two rows",
    "too long ago", "after the bank",
])
def test_not_sure_is_asked(shop, frio, what):
    later = D + timedelta(days=3)
    paper = shop.check(frio, on={
        "too long ago": later - timedelta(days=91),
        "after the bank": later + timedelta(days=21),
    }.get(what, D))
    txn = shop.txn(-51 if what == "the amount is another" else -50)
    asked = [[paper["id"]]]
    if what == "two vendors with that number":
        asked.append([shop.check(shop.vendor("Dulce"))["id"]])
    elif what == "two rows":
        other = shop.txn()
    elif what != "two rows":
        asked = []
    shop.sync()
    assert shop.row(txn)["answer"] == "to_review"
    assert sorted(shop.asks(txn)) == sorted(asked)
    if what == "two rows":
        shop.yes(other, paper)
        assert shop.asks(txn) == []


@pytest.mark.parametrize("saved", ["another paper", "one with that number"])
def test_the_other_row_of_that_number_is_months_away(shop, frio, saved):
    """Whatever invoice is saved, two rows that could be one check are two:
    the far one is looked at as well."""
    paper = shop.check(frio)
    rows = [shop.txn(), shop.txn(on=D + timedelta(days=80))]
    shop.sync()
    old, dulce = D - timedelta(days=60), shop.vendor("Dulce")
    if saved == "another paper":
        shop.invoice(dulce, 7, on=old)
    else:
        shop.check(dulce, total=7, on=old)
    assert [shop.has(txn) for txn in rows] == [[], []]
    _bank_says(rows[1], status="void")
    shop.put(paper, notes="Left at the back door")
    assert shop.has(rows[0]) == [paper["id"]]


def test_a_store_number_is_no_check_number(shop, frio):
    """"#4721" is a shop, a card, a reference. Only CHECK, CHK or CK says a
    check: not joined by itself, no number for the invoice, and the name
    beside it is still a name ("last time")."""
    rent = shop.name("Rent")
    shop.pick(shop.txn(-20, "SAMS CLUB #4720"), rent)
    txn = shop.txn(desc="SAMS CLUB #4721")
    assert shop.row(txn)["suggested_slug"] == rent
    paper = shop.check(frio, "4721")
    shop.sync()
    assert shop.asks(txn) == [[paper["id"]]]
    shop.no(txn)
    unpaid = shop.invoice(frio, 60)
    assert shop.yes(shop.txn(-60, "SAMS CLUB #4722"), unpaid)
    assert _payment(shop.open(unpaid)) == ("paid", "bank", "2026-11-13", "")


def test_the_last_days_still_count(shop, frio):
    """90 days before the bank and 20 after it, both counted."""
    later = D + timedelta(days=3)
    for n, on in enumerate((later - timedelta(days=90), later + timedelta(days=20))):
        paper = shop.check(frio, str(1042 + n), on=on)
        txn = shop.txn(desc=f"CHECK {1042 + n}")
        shop.sync()
        assert shop.has(txn) == [paper["id"]]


def test_each_row_has_its_own_days(shop, frio):
    """One page, and so one look for the papers, holds rows months apart:
    a paper in time for one of them is not in time for the other."""
    later = D + timedelta(days=150)
    first, second = shop.invoice(frio), shop.invoice(frio, on=later)
    early, late = shop.txn(desc="ACH 1"), shop.txn(desc="ACH 2", on=later)
    fits = {
        r["id"]: ([i["id"] for i in r["vendor_payment"]["invoices"]], r["vendor_choices"])
        for r in shop.call("get", "/bank/transactions?per_page=200")["rows"]}
    assert fits == {early: ([first["id"]], 1), late: ([second["id"]], 1)}


def test_the_likeliest_is_shown_first(shop, frio):
    """Of several that come to the amount: the vendor the bank names, then
    the nearest day."""
    dulce, bank = shop.vendor("Dulce"), D + timedelta(days=3)
    far = shop.invoice(dulce, on=bank - timedelta(days=30))
    near, named = shop.invoice(dulce, on=bank), shop.invoice(frio, on=D - timedelta(days=60))
    txn = shop.txn(desc="FRIO DISTRIBUTING ACH", on=bank)
    assert shop.asks(txn) == [[named["id"]], [near["id"]], [far["id"]]]
    assert shop.row(txn)["vendor_payment"]["vendor_name"] == "Frio"


def test_a_paper_without_an_amount_is_not_offered(shop, frio):
    """Goods changed for others: nothing was paid with it."""
    even = shop.check(frio, total=0, lines=[_goods(20), _goods(-20)])
    paper, txn = shop.check(frio), shop.txn()
    offered = shop.call(
        "get", f"/bank/transactions/{txn}/vendor-invoices/of/{frio}")["invoices"]
    assert [i["id"] for i in offered] == [paper["id"]]
    shop.sync()
    assert shop.has(txn) == [paper["id"]]
    assert shop.open(even)["in_bank"] is None


def test_the_way_from_the_invoice_finds_the_row(shop, frio):
    """The link the page makes (`reconcileRowLink`) of what it is told."""
    paper = shop.check(frio)
    shop.txn(desc="CHECK 1043")
    shop.txn(on=D)
    txn = shop.txn(desc="CHECK  1042 *PAID & CLEARED")
    shop.yes(txn, paper)
    told = shop.open(paper)["in_bank"]
    found = shop.call("get", "/bank/transactions?" + urlencode({
        "tab": "reconciled", "posted_from": told["day"],
        "posted_to": told["day"], "q": told["description"]}))["rows"]
    assert [r["id"] for r in found] == [txn]


def test_the_row_came_before_the_invoice(shop, frio):
    txn = shop.txn()
    shop.sync()
    paper = shop.invoice(frio)
    assert shop.asks(txn) == [[paper["id"]]]            # only the amount: asked
    shop.put(paper, **_paid("check"), check_number="1042")
    assert shop.has(txn) == [paper["id"]]               # its number: joined
    # The same by "Pay" on the list of invoices.
    second = shop.txn(-80, "CHECK 1050")
    some = [shop.invoice(frio, 50), shop.invoice(frio, 30)]
    shop.call("post", "/catalog/invoices/pay", invoice_ids=[i["id"] for i in some],
              paid_how="check", paid_on=D.isoformat(), check_number="1050", total=80)
    assert shop.has(second) == [i["id"] for i in some]


# ── Yes, No, Undo ────────────────────────────────────────────


@pytest.mark.parametrize("words,how,number", [
    ("CHECK 1042", "check", "1042"), ("FRIO ACH DEBIT", "bank", ""),
])
def test_yes_marks_it_paid_with_what_the_bank_says(shop, frio, words, how, number):
    paper, txn = shop.invoice(frio), shop.txn(desc=words)
    row = shop.yes(txn, paper)["transaction"]
    assert (row["answer"], row["category_slug"]) == ("vendor_invoice", "vendor_invoice")
    assert {"slug": "vendor_invoice", "label": "Vendor invoice"} in (
        shop.call("get", "/bank/categories")["past"])
    assert row["vendor_payment"]["vendor_name"] == "Frio"
    assert _payment(shop.open(paper)) == ("paid", how, "2026-11-13", number)
    assert shop.call("get", "/bank/transactions?tab=to_reconcile")["rows"] == []


def test_money_that_came_back_fits_a_credit(shop, frio):
    """The vendor sent the money of goods that went back."""
    credit, txn = shop.invoice(frio, -35), shop.txn(35, "FRIO REFUND")
    assert shop.asks(txn) == [[credit["id"]]]
    shop.yes(txn, credit)
    assert _payment(shop.open(credit)) == ("paid", "bank", "2026-11-13", "")


@pytest.mark.parametrize("paid,after", [
    ({**_paid("check"), "check_number": "77"}, ("check", "2026-11-10", "77")),
    (_paid("check"), ("check", "2026-11-10", "1042")),
    (_paid("bank"), ("bank", "2026-11-10", "")),
])
def test_yes_writes_over_nothing_a_person_typed(shop, frio, paid, after):
    paper, txn = shop.invoice(frio, **paid), shop.txn()
    shop.yes(txn, paper)
    assert _payment(shop.open(paper)) == ("paid", *after)


def test_no_is_remembered(shop, frio):
    first, txn = shop.invoice(frio), shop.txn()
    shop.no(txn)
    assert (shop.asks(txn), shop.row(txn)["review_reason"]) == ([], "no_rule")
    shop.put(first, **_paid("check"), check_number="1042")
    shop.sync()
    assert shop.has(txn) == []
    # Another invoice is another question, and a person may still pick.
    second = shop.invoice(frio)
    assert shop.asks(txn) == [[second["id"]]]
    shop.yes(txn, first)
    assert shop.has(txn) == [first["id"]]
    assert shop.no(txn, 409)["code"] == "already_answered"


@pytest.mark.parametrize("money_services", [True, False])
def test_no_on_a_row_that_has_a_name_but_is_on_no_book(both, money_services):
    """Tagged for the daily book and never entered there, so it still asks.
    Its name is no answer to "Did this pay invoice 4417?"."""
    paper, txn = both.invoice(both.vendor()), both.txn()
    both.call("post", f"/bank/transactions/{txn}/categorize",
              target_kind="check_purchase", post_to_daily=False)
    set_store_modules(both.store_id, MSB, enabled=money_services)
    asked = "not_on_books" if money_services else "vendor_invoice"
    assert (both.asks(txn), both.row(txn)["review_reason"]) == ([[paper["id"]]], asked)
    both.no(txn)
    assert both.asks(txn) == []
    assert both.row(txn)["review_reason"] == (
        "not_on_books" if money_services else "no_rule")
    assert both.row(txn)["category_slug"] == "check_purchase"


def test_a_deleted_invoice_leaves_no_answer_behind(shop, frio):
    """Also the No it got: nothing may point at it (Postgres refuses the
    delete)."""
    paper, txn = shop.invoice(frio), shop.txn()
    shop.no(txn)
    assert len(_links(shop.store_id)) == 1
    shop.delete_invoice(paper)
    assert _links(shop.store_id) == []


def test_with_its_very_number_there_nothing_else_is_asked_about(shop, frio):
    """And "No, something else" is about all of that amount: the row does
    not go on to ask about the next one, and the next."""
    shop.invoice(shop.vendor("Dulce"))
    paper, txn = shop.check(frio), shop.txn()
    assert shop.asks(txn) == [[paper["id"]]]
    shop.no(txn)
    assert (shop.asks(txn), shop.row(txn)["review_reason"]) == ([], "no_rule")


def test_a_person_picks_the_papers(shop, frio):
    """Unpaid ones of any age, and others near the bank's day."""
    later = D + timedelta(days=3)
    old = shop.invoice(frio, 30, later - timedelta(days=200))
    new = shop.invoice(frio, 25)
    back = shop.invoice(frio, -5)
    shop.check(frio, "9", 12, later - timedelta(days=120))     # long settled
    shop.invoice(frio, 9, **_paid("cash"))
    shop.invoice(shop.vendor("Dulce"), 50)
    txn = shop.txn()
    offered = shop.call(
        "get", f"/bank/transactions/{txn}/vendor-invoices/of/{frio}")["invoices"]
    assert [i["id"] for i in offered] == [new["id"], back["id"], old["id"]]
    assert offered[-1] == {
        "id": old["id"], "invoice_number": old["invoice_number"],
        "invoice_date": old["invoice_date"], "total": 30, "status": "open",
        "paid_on": None, "paid_how": "", "check_number": "",
    }
    shop.yes(txn, old, new, back)
    assert shop.has(txn) == [old["id"], new["id"], back["id"]]
    assert {_payment(shop.open(i)) for i in (old, new, back)} == {
        ("paid", "check", "2026-11-13", "1042")}


def test_of_very_many_the_nearest_are_listed(shop, frio, monkeypatch):
    """And on top: the one a check paid is most often days old, and nobody
    looks for it under three months of others."""
    from api.Modules.Catalog.Services import bank_rows
    monkeypatch.setattr(bank_rows, "MOST_SHOWN", 2)
    shop.invoice(frio, 1, D - timedelta(days=60))
    near = [shop.invoice(frio, 3), shop.invoice(frio, 2, D - timedelta(days=9))]
    shop.invoice(frio, 4, D + timedelta(days=30))
    offered = shop.call("get", f"/bank/transactions/{shop.txn()}/vendor-invoices/of/{frio}")
    assert [i["id"] for i in offered["invoices"]] == [i["id"] for i in near]
    assert offered["total"] == 4


def test_what_a_person_cannot_join(shop, frio):
    paper, more = shop.invoice(frio), shop.invoice(frio, 20)
    cash = shop.invoice(frio, **_paid("cash"))
    drawer = shop.invoice(frio, **_paid("cash"), paid_from_register=True)
    thirty = shop.invoice(shop.vendor("Dulce"), 30)
    taken = shop.check(frio, "7")
    shop.yes(shop.txn(desc="CHECK 7"), taken)
    gone, put_away = shop.txn(), shop.txn()
    _bank_says(gone, status="void")
    shop.call("post", "/bank/transactions/dismiss", ids=[put_away])
    txn = shop.txn()
    before = [_columns(i) for i in (paper, more, cash, drawer, thirty, taken)]
    for row, invoices, code, words in (
        (txn, [more], "amount_differs", "$20.00 and the bank transaction to $50.00"),
        (txn, [paper, more], "amount_differs", "$70.00"),
        (txn, [more, thirty], "one_vendor", "one vendor"),
        (txn, [cash], "paid_in_cash", cash["invoice_number"]),
        (txn, [drawer], "paid_in_cash", drawer["invoice_number"]),
        (txn, [taken], "invoice_taken", taken["invoice_number"]),
        (gone, [paper], "transaction_void", "cancelled"),
        (put_away, [paper], "transaction_dismissed", "Restore"),
    ):
        refused = shop.yes(row, *invoices, code=409)
        assert refused["code"] == code and words in refused["message"], refused
    shop.yes(txn, {"id": 999_999}, code=404)
    shop.yes(txn, paper, {"id": 999_999}, code=404)
    shop.yes(txn, code=422)
    assert [_columns(i) for i in (paper, more, cash, drawer, thirty, taken)] == before
    assert _get(txn) == ("", None)


def test_the_same_yes_twice_is_one(shop, frio):
    paper, txn = shop.invoice(frio), shop.txn()
    first = shop.yes(txn, paper)
    once = _columns(paper)
    assert shop.yes(txn, paper, paper) == first
    assert _columns(paper) == once
    assert _links(shop.store_id) == [(txn, paper["id"], "yes")]
    # Other invoices: undo first.
    assert shop.yes(txn, shop.invoice(frio), code=409)["code"] == "already_answered"


def test_a_row_put_aside_is_asked_nothing(shop, frio):
    """"Already handled": no question, no answer, not joined by itself;
    brought back, it is a row like any other."""
    txn = shop.txn()
    _bank_says(txn, dismissed_at=datetime(2026, 11, 14))
    paper = shop.check(frio)
    shop.sync()
    assert (shop.asks(txn), shop.has(txn)) == ([], [])
    assert shop.no(txn, 409)["code"] == "already_answered"
    assert shop.yes(txn, paper, code=409)["code"] == "transaction_dismissed"
    assert _links(shop.store_id) == []
    _bank_says(txn, dismissed_at=None)
    shop.sync()
    assert shop.has(txn) == [paper["id"]]


@pytest.mark.parametrize("mine", ["Yes", "No", "Undo", "a category"])
def test_somebody_else_answered_a_moment_before(shop, frio, monkeypatch, mine):
    """Two people, one row. The second waits for the store, then goes by
    what the first left there, never by what their own page showed."""
    from api.Core.Database import SessionLocal
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.categorize import uncategorize_transaction
    from api.Modules.Catalog.Services import bank_rows

    rent, real = shop.name("Rent"), bank_rows.lock_store
    theirs, other, txn = shop.invoice(frio), shop.invoice(frio), shop.txn()
    before = _columns(theirs)
    if mine == "Undo":
        shop.yes(txn, theirs)

    def they_were_first(*_):
        monkeypatch.setattr(bank_rows, "lock_store", real)
        with SessionLocal() as session:
            row = session.get(BankTransaction, txn)
            if mine == "Undo":
                uncategorize_transaction(session, row)
            else:
                bank_rows.join(session, row, [theirs["id"]])
            session.commit()

    monkeypatch.setattr(bank_rows, "lock_store", they_were_first)
    if mine == "Yes":
        assert shop.yes(txn, other, code=409)["code"] == "already_answered"
    elif mine == "No":
        assert shop.no(txn, 409)["code"] == "already_answered"
    elif mine == "Undo":
        shop.undo(txn)
    else:
        shop.pick(txn, rent)
    assert bank_rows.lock_store is real
    if mine in ("Yes", "No"):
        assert shop.has(txn) == [theirs["id"]]
        assert _links(shop.store_id) == [(txn, theirs["id"], "yes")]
    else:
        assert _get(txn)[0] == (rent if mine == "a category" else "")
        assert _links(shop.store_id) == [(txn, theirs["id"], "no")]
        assert _columns(theirs) == before


def test_every_other_answer_waits_for_the_store(both, monkeypatch):
    """Whatever a row can be given, whoever gives it holds the store: no
    row ends with a name and another store's half-written link. And before
    anything is written, or two of them wait for each other for ever."""
    from sqlalchemy import event
    from api.Modules.Catalog.Services import bank_rows
    held, wrote = [], []

    def note(_conn, _cursor, sql, *_):
        if not sql.lstrip().upper().startswith(("SELECT", "PRAGMA")):
            wrote.append(sql)

    def lock(session, store_id):
        assert not (wrote or session.new or session.dirty), (wrote, session.dirty)
        held.append(store_id)

    txn = both.txn(desc="ONLINE PAYMENT")
    line = _entry(both.store_id, D, "check_expense", 50)
    give_admin_boxes(both.store_id, "bank_dismiss.update")
    monkeypatch.setattr(bank_rows, "lock_store", lambda s, i: held or lock(s, i))
    event.listen(db.engine, "before_cursor_execute", note)
    try:
        for url, code, body in (
            (f"{txn}/reject", 200, {"line_ids": [line]}),
            (f"{txn}/return-checks/reject", 200, {}),
            (f"{txn}/categorize", 200, {"target_kind": "ignore"}),
            (f"{txn}/uncategorize", 200, {}),
            (f"{txn}/match", 404, {"line_ids": [9]}),
            (f"{txn}/use-entry", 409, {"line_id": 9}),
            ("dismiss", 200, {"ids": [txn]}),
        ):
            wrote.clear()
            both.call("post", f"/bank/transactions/{url}", code, **body)
            assert held == [both.store_id], url
            held.clear()
        wrote.clear()
        both.call("post", "/bank/suggestions/accept", txn_ids=[txn])
        assert held == [both.store_id]
    finally:
        event.remove(db.engine, "before_cursor_execute", note)


@pytest.mark.parametrize("who", ["the rule", "a new rule", "the page", "No", "the sync"])
def test_a_rule_goes_by_what_the_store_holds(shop, frio, monkeypatch, who):
    """A rule is put to work while a colleague joins the row. It waits for
    them, and reads which rows are without a name after that. (A new rule
    onto one of Retail's names has the store before it is written, so
    nobody can come between; this one is onto "Ignore".)"""
    from api.Core.Database import SessionLocal
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services import engine
    from api.Modules.Catalog.Services import bank_rows

    rent, real = shop.name("Rent"), bank_rows.lock_store
    paper, txn = shop.invoice(frio), shop.txn(desc="ONLINE PAYMENT")
    rule = {"enabled": True, "priority": 10, "desc_match_type": "contains",
            "desc_match_value": "ONLINE", "sign_filter": "",
            "target_kind": "ignore" if who == "a new rule" else rent}

    def they_were_first(*_):
        monkeypatch.setattr(bank_rows, "lock_store", real)
        with SessionLocal() as session:
            bank_rows.join(session, session.get(BankTransaction, txn), [paper["id"]])
            session.commit()

    if who != "a new rule":
        made = shop.call("post", "/bank/rules", 201, **rule)["rule"]["id"]
    monkeypatch.setattr(bank_rows, "lock_store", they_were_first)
    if who == "the rule":
        shop.call("post", f"/bank/rules/{made}/apply")
    elif who == "a new rule":
        shop.call("post", "/bank/rules", 201, **rule, apply_to_existing=True)
    elif who == "the sync":
        shop.sync()
    else:
        with db_session():
            if who == "the page":
                assert engine.rows_held(db.session, shop.store_id, -5_000) == set()
            else:
                assert engine.release_rows(db.session, shop.store_id, [txn]) == []
            db.session.commit()
    assert bank_rows.lock_store is real
    assert (_get(txn)[0], shop.has(txn)) == ("vendor_invoice", [paper["id"]])


def test_every_pull_of_money_services_waits_too(both, monkeypatch):
    from api.Modules.Catalog.Services import bank_rows
    held = []
    monkeypatch.setattr(bank_rows, "lock_store", lambda _, store_id: held.append(store_id))
    both.call("post", "/batches/ach/pull/unmatch", 404,
              schedule_id=9, scheduled_on=D.isoformat())
    assert held == [both.store_id]


@pytest.mark.parametrize("then", ["the sync", "Yes"])
def test_a_row_that_got_another_name_lets_go(shop, frio, then):
    """However it happened: the name says what the money is, so the
    invoice is as it was before, and can be joined again."""
    rent = shop.name("Rent")
    paper = shop.invoice(frio)
    before, txn = _columns(paper), shop.txn()
    shop.yes(txn, paper)
    _bank_says(txn, category_slug=rent)
    if then == "the sync":
        shop.sync()
        assert (_get(txn)[0], _links(shop.store_id)) == (rent, [])
        assert _columns(paper) == before
    shop.yes(txn, paper)
    assert (_get(txn)[0], shop.has(txn)) == ("vendor_invoice", [paper["id"]])
    shop.undo(txn)
    assert _columns(paper) == before


def test_an_invoice_has_one_bank_row(shop, frio):
    """The database itself refuses a second; "no" may be said of many, and
    many may ask again."""
    from sqlalchemy.exc import IntegrityError
    from api.Modules.Catalog.Models import InvoiceBankLink
    paper, rows = shop.invoice(frio), [shop.txn(-7, f"ROW {n}") for n in range(4)]
    with db_session():
        for txn, state in zip(rows, ("no", "again", "yes")):
            db.session.add(InvoiceBankLink(
                store_id=shop.store_id, bank_transaction_id=txn,
                invoice_id=paper["id"], state=state))
        db.session.commit()
        db.session.add(InvoiceBankLink(
            store_id=shop.store_id, bank_transaction_id=rows[3],
            invoice_id=paper["id"], state="auto"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_undo_waits_for_the_store_with_purchases_off_too(shop, frio, monkeypatch):
    from api.Modules.Catalog.Services import bank_rows
    paper, txn = shop.invoice(frio), shop.txn()
    shop.yes(txn, paper)
    set_store_modules(shop.store_id, PURCHASES, enabled=False)
    held = []
    monkeypatch.setattr(bank_rows, "lock_store", lambda _, store_id: held.append(store_id))
    shop.undo(txn)
    assert held == [shop.store_id]
    assert _links(shop.store_id) == [(txn, paper["id"], "no")]


@pytest.mark.parametrize("undone", ["Undo", "another category"])
@pytest.mark.parametrize("paid", [
    {}, _paid("check"), {**_paid("check"), "check_number": "1042"}, _paid("bank"),
], ids=["not paid", "no number", "with its number", "by bank"])
def test_undo_puts_the_invoice_back(shop, frio, paid, undone):
    paper, txn = shop.invoice(frio, **paid), shop.txn()
    before = _columns(paper)
    shop.yes(txn, paper)
    shop.undo(txn) if undone == "Undo" else shop.pick(txn, "ignore")
    assert _columns(paper) == before
    assert _links(shop.store_id) == [(txn, paper["id"], "no")]
    assert shop.open(paper)["in_bank"] is None
    shop.sync()
    assert shop.has(txn) == []
    assert shop.row(txn)["answer"] == ("to_review" if undone == "Undo" else "tag")
    shop.yes(txn, paper)                                # and it can be said again
    assert shop.has(txn) == [paper["id"]]


@pytest.mark.parametrize("paid,typed,stays", [
    ({}, {"check_number": "1044"}, ("paid", "check", "2026-11-13", "1044")),
    ({}, {"paid_on": "2026-11-11"}, ("paid", "check", "2026-11-11", "1042")),
    ({}, {"paid_how": "bank"}, ("paid", "bank", "2026-11-13", "")),
    (_paid("check"), {"check_number": "1044"}, ("paid", "check", "2026-11-10", "1044")),
])
def test_undo_keeps_what_was_typed_since(shop, frio, paid, typed, stays):
    paper, txn = shop.invoice(frio, **paid), shop.txn()
    shop.yes(txn, paper)
    shop.put(paper, **typed)
    assert shop.has(txn) == [paper["id"]]
    shop.undo(txn)
    assert _payment(shop.open(paper)) == stays


# ── The invoice is changed ───────────────────────────────────


@pytest.mark.parametrize("how", ["by itself", "by a yes"])
@pytest.mark.parametrize("change", [
    "total", "not paid", "cash", "vendor", "deleted", "number", "unpay"])
def test_a_changed_invoice_lets_the_row_go(shop, frio, how, change):
    """It keeps what the person just saved. One of two on a check: the
    other stays paid."""
    first, other = (shop.check(frio, total=n) for n in (30, 20))
    if how == "by a yes":
        first, other = (shop.put(p, check_number="") for p in (first, other))
    txn = shop.txn()
    shop.sync()
    if how == "by a yes":
        shop.yes(txn, first, other)
    assert shop.has(txn) == [first["id"], other["id"]]
    stays = _payment(shop.open(other))
    now = {
        "total": {"paper_total": 31, "lines": [_goods(31)]},
        "not paid": {"status": "open"},
        "cash": {"paid_how": "cash", "check_number": ""},
        "vendor": {"vendor_id": shop.vendor("Dulce")},
        "number": {"check_number": "1050"},
    }.get(change)
    if change == "deleted":
        shop.delete_invoice(first)
    elif change == "unpay":
        shop.call("post", "/catalog/invoices/unpay", invoice_ids=[first["id"]])
    else:
        shop.put(first, **now)
        saved = shop.open(first)
        assert all(saved[k] == v for k, v in now.items() if k != "lines")
    # A yes was about the money, not about the number.
    lets_go = not (change == "number" and how == "by a yes")
    assert shop.has(txn) == ([] if lets_go else [first["id"], other["id"]])
    assert _get(txn)[0] == ("" if lets_go else "vendor_invoice")
    assert _payment(shop.open(other)) == stays
    if change == "total":                               # put right: joined again
        shop.put(first, paper_total=30, lines=[_goods(30)])
        assert shop.has(txn) == [first["id"], other["id"]]


def test_a_change_that_is_not_the_money_keeps_it(shop, frio):
    paper, txn = shop.check(frio), shop.txn()
    shop.sync()
    for change in (
        {"notes": "Two boxes"}, {"verify": True}, {"due_date": "2026-12-01"},
        {"invoice_date": "2026-11-09"}, {"paid_on": "2026-11-12"},
        {"lines": [_goods(30), _goods(20)]}, {"invoice_number": "A-9"},
    ):
        shop.put(paper, **change)
        assert shop.has(txn) == [paper["id"]], change


@pytest.mark.parametrize("bank", ["cancels it", "changes the amount"])
def test_the_bank_changes_its_mind(shop, frio, bank):
    paper = shop.invoice(frio)
    before, txn = _columns(paper), shop.txn()
    shop.yes(txn, paper)
    _bank_says(txn, **(
        {"status": "void"} if bank == "cancels it" else {"amount_cents": -5_500}))
    shop.sync()
    assert (_columns(paper), _get(txn)[0]) == (before, "")
    assert [state for _, _, state in _links(shop.store_id)] == (
        [] if bank == "cancels it" else ["again"])
    # The row that came in its place is asked about.
    new = shop.txn()
    assert shop.asks(new) == [[paper["id"]]]


# ── Rules, other answers ─────────────────────────────────────


def test_one_invoice_keeps_back_one_row(shop, frio):
    """Three rents of one amount, and one paper of the same: the paper is
    one of them, the nearest, and the other two are rent. Joined or not,
    the statement says the same."""
    _rule(shop.store_id, "FRIO", shop.name("Rent"))
    paper = shop.invoice(frio, on=D + timedelta(days=8), verify=True)
    rows = [shop.txn(desc="FRIO ACH", on=D + timedelta(days=n)) for n in (0, 7, 14)]
    shop.sync()
    assert [bool(_get(txn)[0]) for txn in rows] == [True, False, True]
    counted = lines(shop.pl(), "cost"), lines(shop.pl(), "expenses")
    assert counted[0][("invoices", "invoices")] == 5_000
    assert counted[1] == {("bank", "Rent"): 10_000}
    shop.yes(rows[1], paper)
    shop.sync()
    assert (lines(shop.pl(), "cost"), lines(shop.pl(), "expenses")) == counted


def _money(shop) -> tuple[int, dict]:
    """What the Retail P&L counts: the goods, and its expenses."""
    said = shop.pl("from=2026-11-01&to=2026-12-31")
    return (lines(said, "cost").get(("invoices", "invoices"), 0),
            lines(said, "expenses"))


@pytest.mark.parametrize("rule", ["Rent", "ignore"])
@pytest.mark.parametrize("words", ["LANDLORD", "FRIO ACH DEBIT"])
@pytest.mark.parametrize("change", ["total", "not paid", "the bank's amount"])
def test_a_row_whose_invoice_was_changed_asks_a_person(shop, frio, words, change, rule):
    """It was that invoice until a figure was put right, so no rule says
    what it is now: on the expense the money would count twice."""
    slug = shop.name("Rent") if rule == "Rent" else rule
    _rule(shop.store_id, words[:4], slug)
    paper, txn = shop.invoice(frio, verify=True), shop.txn(desc=words)
    shop.yes(txn, paper)
    if change == "total":
        shop.put(paper, paper_total=51, lines=[_goods(51)], verify=True)
    elif change == "not paid":
        shop.put(paper, status="open")
    else:
        _bank_says(txn, amount_cents=-5_100)
    for _ in range(2):
        shop.sync()
        row = shop.row(txn)
        assert (row["answer"], row["category_slug"], row["suggested_slug"]) == (
            "to_review", "", "")
        assert row["review_reason"] == (
            "vendor_invoice" if change == "not paid" else "invoice_changed")
        assert _money(shop) == (5_100 if change == "total" else 5_000, {})
    if change == "total":                               # put right again: one click
        assert shop.asks(txn) == []
        shop.put(paper, paper_total=50, lines=[_goods(50)], verify=True)
    if change != "the bank's amount":
        assert (_get(txn)[0], shop.asks(txn)) == ("", [[paper["id"]]])
        shop.yes(txn, paper)
        assert (_get(txn)[0], _money(shop)) == ("vendor_invoice", (5_000, {}))
    else:                                               # any answer ends it
        shop.no(txn)
        assert _get(txn)[0] == slug


@pytest.mark.parametrize("then", ["the whole check", "one of two", "after a change"])
def test_a_row_whose_invoice_was_deleted_goes_by_its_rule(shop, frio, then):
    """Nothing is counted twice then, so at once, not at the next sync.
    With the other invoice of the check still there, a person is asked."""
    rent = shop.name("Rent")
    _rule(shop.store_id, "LANDLORD", rent)
    first, other = shop.invoice(frio, 30), shop.invoice(frio, 20)
    txn = shop.txn(desc="LANDLORD")
    shop.yes(txn, first, other)
    if then == "after a change":
        shop.put(first, paper_total=31, lines=[_goods(31)])
        assert _get(txn)[0] == ""
    shop.delete_invoice(first)
    assert _get(txn)[0] == ""
    if then != "one of two":
        shop.delete_invoice(other)
        assert _get(txn)[0] == rent
        assert _links(shop.store_id) == []


@pytest.mark.parametrize("words", ["FRIO ACH", "ONLINE PAYMENT"])
def test_the_row_of_a_changed_invoice_keeps_it_from_the_others(shop, frio, words):
    """Two rents and one invoice, and a person said which row was the
    invoice, by its words or only by its amount. A figure put wrong and
    right again asks about that row, and not about the other one too."""
    rent = shop.name("Rent")
    _rule(shop.store_id, "FRIO", rent)
    paper = shop.invoice(frio)
    near, far = shop.txn(desc="FRIO ACH", on=D), shop.txn(desc=words, on=D + timedelta(days=9))
    shop.yes(far, paper)
    shop.sync()
    assert (_get(near)[0], shop.has(far)) == (rent, [paper["id"]])
    for total in (51, 50):
        shop.put(paper, paper_total=total, lines=[_goods(total)])
        assert (_get(near)[0], _get(far)[0]) == (rent, "")


@pytest.mark.parametrize("answer", ["No", "another invoice, and Undo"])
def test_any_answer_ends_the_question(shop, frio, answer):
    """The rule goes on with a row a person has spoken of."""
    rent = shop.name("Rent")
    _rule(shop.store_id, "FRIO", rent)
    paper, txn = shop.invoice(frio, verify=True), shop.txn(desc="FRIO ACH")
    shop.yes(txn, paper)
    shop.put(paper, status="open")
    assert shop.asks(txn) == [[paper["id"]]]
    if answer == "No":
        shop.no(txn)
    else:
        shop.put(paper, paper_total=51, lines=[_goods(51)], verify=True)
        shop.yes(txn, shop.invoice(frio, verify=True))
        shop.undo(txn)
        shop.sync()
    assert _get(txn)[0] == rent


def test_an_undo_takes_back_nothing_of_an_earlier_yes(shop, frio):
    """The yes paid the invoice. A figure put wrong and right again was
    saved by a person, its payment with it: joined by itself then, it is
    paid after an Undo too."""
    paper, txn = shop.invoice(frio), shop.txn()
    shop.yes(txn, paper)
    shop.put(paper, paper_total=51, lines=[_goods(51)])
    shop.put(paper, paper_total=50, lines=[_goods(50)])
    assert shop.has(txn) == [paper["id"]]
    before = _payment(shop.open(paper))
    assert before == ("paid", "check", before[2], "1042")
    shop.undo(txn)
    assert _payment(shop.open(paper)) == before


def test_a_changed_invoice_and_a_money_transfer_pull(client, monkeypatch):
    """The row that waits for a person is never an ACH pull on the amount
    alone, nor after the amount is no invoice's."""
    from tests.Modules.BankSync.test_reconcile_engine import (
        MON, TODAY, _pull_state, _schedule, _two_days,
    )
    from api.Core import Clock
    monkeypatch.setattr(Clock, "store_local_today", lambda *_a, **_k: TODAY)
    store_id = new_shop("msb_hybrid")
    turn_on_retail(store_id)
    both = Shop(client, store_id)
    paper = both.invoice(both.vendor(), 1590, MON)
    txn = both.txn(-1590, "ONLINE PAYMENT", on=MON)
    both.yes(txn, paper)
    both.put(paper, paper_total=1591, lines=[_goods(1591)])
    _two_days(store_id)
    _schedule(store_id)
    both.sync()
    state = _pull_state(store_id)
    assert (state[1] if state else None, _get(txn)[0]) == (None, "")


@pytest.mark.parametrize("came", ["before the invoice", "before its number"])
def test_a_rule_took_the_row_before_its_invoice_was_entered(shop, frio, came):
    """The rule is no person: the row asks again, one for each invoice,
    the nearest. A No there asks about the next one, and so does an Undo."""
    rent = shop.name("Rent")
    _rule(shop.store_id, "FRIO", rent)
    rows = [shop.txn(desc="FRIO ACH", on=D + timedelta(days=n)) for n in (2, 10, 18)]
    if came == "before its number":                     # paid in cash, it said
        paper = shop.invoice(frio, verify=True, **_paid("cash"))
    shop.sync()
    assert [_get(t)[0] for t in rows] == [rent] * 3
    if came == "before its number":
        shop.put(paper, paid_how="bank")
    else:
        paper = shop.invoice(frio, verify=True)
    assert [_get(t)[0] for t in rows] == ["", rent, rent]
    assert shop.asks(rows[0]) == [[paper["id"]]]
    assert _money(shop) == (5_000, {("bank", "Rent"): 10_000})
    shop.sync()                                         # and it stays that one
    assert [_get(t)[0] for t in rows] == ["", rent, rent]
    shop.no(rows[0])
    assert [_get(t)[0] for t in rows] == [rent, "", rent]
    shop.yes(rows[1], paper)
    assert [_get(t)[0] for t in rows] == [rent, "vendor_invoice", rent]
    shop.undo(rows[1])
    assert [_get(t)[0] for t in rows] == [rent, "", ""]
    shop.pick(rows[1], rent)
    shop.no(rows[2])
    assert [_get(t)[0] for t in rows] == [rent] * 3
    assert _money(shop) == (5_000, {("bank", "Rent"): 15_000})


@pytest.mark.parametrize("taken", ["a returned check", "another category"])
def test_a_joined_row_taken_as_something_else_asks_the_next(both, taken):
    """The invoice is free then, and the row the rule has may be its. The
    audit log says so: nobody touched that one."""
    from api.Modules.Audit.Models import OperatorAuditLog
    from tests.Modules.BankSync.test_return_check_match import _check
    rent = both.name("Rent")
    _rule(both.store_id, "FRIO", rent)
    paper = both.invoice(both.vendor())
    first, second = (
        both.txn(desc="FRIO ACH", on=D + timedelta(days=n)) for n in (2, 9))
    both.yes(first, paper)
    both.sync()
    assert _get(second)[0] == rent
    if taken == "another category":
        both.pick(first, "ignore")
    else:
        both.call("post", f"/bank/transactions/{first}/return-checks",
                  check_ids=[_check(both.store_id, 50.0, D)])
    assert _get(first)[0] not in ("vendor_invoice", "")
    assert (_get(second)[0], both.asks(second)) == ("", [[paper["id"]]])
    with db_session():
        assert [int(x.target_id) for x in db.session.query(OperatorAuditLog).filter_by(
            store_id=both.store_id, action="bank_row_asks_again")] == [second]


@pytest.mark.parametrize("who", [
    "a person", "a rule that is gone", "a rule that says another name now",
    "a rule that counts nowhere", "only the amount"])
def test_a_row_an_invoice_does_not_ask_back(shop, frio, who):
    """What a person said stays; where no rule could put it back, it is
    not taken off; and the amount alone asks for nothing."""
    from api.Modules.BankSync.Models import BankRule
    slug = "ignore" if who == "a rule that counts nowhere" else shop.name("Rent")
    words = "ONLINE PAYMENT" if who == "only the amount" else "FRIO ACH"
    txn = shop.txn(desc=words)
    if who == "a person":                               # what the rule says too
        shop.pick(txn, slug)
        _rule(shop.store_id, words[:4], slug)
    else:
        _rule(shop.store_id, words[:4], slug)
        shop.sync()
    if who.startswith("a rule that is") or who.endswith("now"):
        with db_session():
            rule = db.session.query(BankRule).filter_by(store_id=shop.store_id).one()
            if who.endswith("now"):
                rule.target_kind = shop.name("Supplies")
            else:
                rule.enabled = False
            db.session.commit()
    paper = shop.invoice(frio)
    shop.sync()
    assert _get(txn)[0] == slug
    shop.yes(txn, paper)                                # a person still can
    assert _get(txn)[0] == "vendor_invoice"


def test_what_a_rule_did_while_purchases_was_off_asks_again(shop, frio):
    """Off, nothing of Purchases is asked and the rule goes on; on again
    the invoice counts beside it, so the row is a question."""
    rent = shop.name("Rent")
    _rule(shop.store_id, "FRIO", rent)
    paper, changed = shop.invoice(frio), shop.invoice(frio, 20)
    txn, lost = shop.txn(desc="FRIO ACH"), shop.txn(-20, "FRIO ACH")
    shop.yes(lost, changed)
    shop.put(changed, paper_total=21, lines=[_goods(21)])
    shop.sync()
    assert (_get(txn)[0], _get(lost)[0]) == ("", "")
    set_store_modules(shop.store_id, PURCHASES, enabled=False)
    shop.sync()
    assert (_get(txn)[0], _get(lost)[0]) == (rent, rent)
    set_store_modules(shop.store_id, PURCHASES)
    shop.sync()
    assert (_get(txn)[0], _get(lost)[0]) == ("", "")
    assert shop.asks(txn) == [[paper["id"]]]


def test_what_money_services_took_while_purchases_was_off_stays_theirs(both):
    """The two share the bank, not their answers: a row on a line of their
    P&L is not taken off it by Purchases."""
    _rule(both.store_id, "FRIO", "pl_other_expense_1")
    paper, txn = both.invoice(both.vendor()), both.txn(desc="FRIO ACH")
    both.yes(txn, paper)
    both.put(paper, paper_total=51, lines=[_goods(51)])
    both.sync()
    assert _get(txn)[0] == ""
    set_store_modules(both.store_id, PURCHASES, enabled=False)
    both.sync()
    set_store_modules(both.store_id, PURCHASES)
    both.sync()
    assert _get(txn)[0] == "pl_other_expense_1"


@pytest.mark.parametrize("words, name", [("CHECK", "Rent"), ("CHECK 1042 BACK", "ignore")])
def test_two_rows_of_one_number_stay_a_question(shop, frio, words, name):
    """A rule puts one of them somewhere. That is no answer, so the other
    is not surely the check, at no later sync."""
    _rule(shop.store_id, words, name if name == "ignore" else shop.name(name))
    paper = shop.check(frio)
    rows = [shop.txn(desc=desc, on=D + timedelta(days=n))
            for n, desc in ((2, "CHECK 1042"), (9, "CHECK 1042 BACK"))]
    for _ in range(3):
        shop.sync()
        assert [bool(_get(t)[0]) for t in rows] == [False, True]
    assert shop.asks(rows[0]) == [[paper["id"]]]


def test_an_invoice_and_a_typed_check_keep_back_a_row_each(both):
    """Both books have $50: two rows wait, not one for both."""
    _rule(both.store_id, "FRIO", both.name("Rent"))
    both.invoice(both.vendor())
    _entry(both.store_id, D, "check_expense", 50)
    rows = [both.txn(desc="FRIO ACH", on=D + timedelta(days=n)) for n in (2, 4, 6)]
    both.sync()
    assert [bool(_get(t)[0]) for t in rows] == [False, False, True]


def test_last_time_it_was_an_invoice(shop, frio):
    """What the vendor's pull was before Purchases was used is no answer
    for this one: it is an invoice's too, one nobody entered yet."""
    shop.pick(shop.txn(-20, "FRIO ACH 001", on=D), shop.name("Supplies"))
    assert shop.row(shop.txn(-21, "FRIO ACH 002"))["suggested_slug"] != ""
    shop.yes(shop.txn(-30, "FRIO ACH 003"), shop.invoice(frio, 30))
    assert shop.row(shop.txn(-77, "FRIO ACH 004"))["suggested_slug"] == ""


@pytest.mark.parametrize("words", ["FRIO ACH", "PC CU TRANSFER"])
def test_last_time_is_no_answer_for_a_row_whose_invoice_was_changed(shop, frio, words):
    paper, txn = shop.invoice(frio), shop.txn(desc=f"{words} 001")
    shop.yes(txn, paper)
    shop.put(paper, paper_total=51, lines=[_goods(51)])
    later = D + timedelta(days=5)
    shop.pick(shop.txn(-20, f"{words} 002", on=later), shop.name("Supplies"))
    assert shop.row(shop.txn(-21, f"{words} 003", on=later))["suggested_slug"] != ""
    assert shop.row(txn)["suggested_slug"] == ""


def test_a_row_of_another_store_is_no_rival(shop, client, frio):
    """Every store has a check 1042; theirs is on an expense by a rule."""
    other = Shop(client, new_shop())
    rent = other.name("Rent")
    _rule(other.store_id, "CHECK", rent)
    theirs = other.txn()
    other.sync()
    paper, txn = shop.check(frio), shop.txn()
    shop.sync()
    assert (shop.has(txn), _get(theirs)[0]) == ([paper["id"]], rent)


def test_an_invoice_touches_no_row_it_has_nothing_to_do_with(shop, frio):
    """A row the sync has not been to yet is the sync's, whatever is saved
    beside it on that day."""
    _rule(shop.store_id, "LANDLORD", shop.name("Rent"))
    txn = shop.txn(desc="LANDLORD")
    paper = shop.invoice(frio)
    shop.put(paper, paper_total=70, lines=[_goods(70)])
    shop.delete_invoice(paper)
    assert _get(txn)[0] == ""


def test_two_invoices_keep_back_two_rows(shop, frio):
    """The later paper is in time for the later row alone, so that one
    takes it, and leaves the nearer paper to the row before."""
    _rule(shop.store_id, "FRIO", shop.name("Rent"))
    for days in (18, 28):
        shop.invoice(frio, on=D + timedelta(days=days))
    rows = [shop.txn(desc="FRIO ACH", on=D + timedelta(days=n)) for n in (0, 10)]
    shop.sync()
    assert [_get(txn)[0] for txn in rows] == ["", ""]


def test_a_row_no_rule_knows_keeps_nobody_back(shop, frio):
    """It counts nowhere yet, so the rent beside it is the one that could
    count twice: that one waits."""
    _rule(shop.store_id, "RENT", shop.name("Rent"))
    paper = shop.invoice(frio)
    near = shop.txn(desc="FRIO ACH", on=D)
    rent = shop.txn(desc="FRIO RENT", on=D + timedelta(days=5))
    shop.sync()
    assert [_get(near)[0], _get(rent)[0]] == ["", ""]
    shop.yes(near, paper)
    assert _get(rent)[0] != ""


@pytest.mark.parametrize("words", ["CHECK 1042", "FRIO ACH DEBIT", "ONLINE PAYMENT"])
@pytest.mark.parametrize("then", ["No", "changed", "deleted", "taken"])
def test_a_rule_waits_for_the_invoice(shop, frio, words, then):
    """It would count twice. On the amount alone nobody has to open
    Reconcile for a rent to count."""
    rent = shop.name("Rent")
    _rule(shop.store_id, words[:5], rent)
    paper = shop.check(frio) if words[:5] == "CHECK" else shop.invoice(frio)
    txn = shop.txn(desc=words)
    if words[:5] == "CHECK":                            # two rows: not sure
        twin = shop.txn(desc=words, on=D + timedelta(days=9))
    shop.sync()
    if words == "ONLINE PAYMENT":
        assert _get(txn)[0] == rent
        return
    assert _get(txn)[0] == ""
    assert shop.asks(txn) == [[paper["id"]]]
    if then == "No":
        shop.no(txn)
    elif then == "changed":
        shop.put(paper, paper_total=70, lines=[_goods(70)])
    elif then == "deleted":
        shop.delete_invoice(paper)
    else:
        shop.yes(twin if words[:5] == "CHECK" else shop.txn(desc="X"), paper)
    assert _get(txn)[0] == rent


def test_a_rule_that_counts_nowhere_goes_on(shop, frio):
    """"Ignore" and the like put nothing on the statement, so nothing is
    counted twice: a rule made before invoices could be joined still works."""
    _rule(shop.store_id, "FRIO", "ignore")
    shop.invoice(frio)
    txn = shop.txn(desc="FRIO ACH DEBIT")
    shop.sync()
    assert _get(txn)[0] == "ignore"


def test_a_row_with_another_answer_can_be_joined(shop, frio):
    """The expense from before goes off the statement; the invoice stays."""
    rent = shop.name("Rent")
    paper = shop.invoice(frio)
    shop.put(paper, verify=True)
    for slug in (rent, "ignore"):
        txn = shop.txn(desc="ONLINE PAYMENT", slug=slug)
        counted = lines(shop.pl(), "expenses")
        assert counted == ({("bank", "Rent"): 5_000} if slug == rent else {})
        shop.yes(txn, paper)
        assert lines(shop.pl(), "expenses") == {}
        assert lines(shop.pl(), "cost")[("invoices", "invoices")] == 5_000
        shop.undo(txn)


def test_last_time_is_not_offered_while_an_invoice_fits(shop, frio):
    rent = shop.name("Rent")
    shop.pick(shop.txn(-20, "ONLINE PAYMENT"), rent)
    txn = shop.txn(desc="ONLINE PAYMENT")
    assert shop.row(txn)["suggested_slug"] == rent
    paper = shop.invoice(frio)
    row = shop.row(txn)
    assert (row["suggested_slug"], row["review_reason"]) == ("", "vendor_invoice")
    shop.no(txn)
    assert shop.row(txn)["suggested_slug"] == rent
    shop.delete_invoice(paper)
    assert shop.row(txn)["suggested_slug"] == rent


def test_a_transfer_an_invoice_fits_is_one_question(shop, frio):
    """"Last time" was for another money, also where the words say a
    transfer."""
    shop.pick(shop.txn(-20, "PC CU TRANSFER 7"), "ignore")
    txn = shop.txn(desc="PC CU TRANSFER 7")
    row = shop.row(txn)
    assert (row["suggested_slug"], row["review_reason"]) == ("ignore", "transfer_alone")
    shop.invoice(frio)
    row = shop.row(txn)
    assert (row["suggested_slug"], row["vendor_choices"]) == ("", 1)


def test_a_check_is_not_what_the_last_one_was(shop, client):
    """"CHECK 1046" names nobody: "Ignore" on the last check is no answer
    for this one. A name is, and so is money in."""
    for words, dollars, said in (
        ("CHECK 104", -7, ""), ("CITY RENT ", -8, "ignore"), ("CHECK 104", 9, "ignore"),
    ):
        shop.pick(shop.txn(dollars, f"{words}1"), "ignore")
        assert shop.row(shop.txn(dollars, f"{words}2"))["suggested_slug"] == said
    # Money services only, or Purchases off: as it always was.
    set_store_modules(shop.store_id, PURCHASES, enabled=False)
    shop.pick(shop.txn(-7, "CHECK 1051"), "ignore")
    assert shop.row(shop.txn(-7, "CHECK 1052"))["suggested_slug"] == "ignore"


# ── The money ────────────────────────────────────────────────


def test_the_profit_is_the_same_joined_or_not(shop, frio):
    rent = shop.name("Rent")
    papers = [
        shop.invoice(frio, 50), shop.check(frio, "1042", 30),
        shop.invoice(frio, 20, **_paid("bank")), shop.invoice(frio, -5),
        shop.check(frio, "", 12),
    ]
    for p in papers:
        shop.put(p, verify=True)
    shop.pick(shop.txn(-700, "LANDLORD"), rent)
    rows = [shop.txn(-p["total"], f"ROW {n}") for n, p in enumerate(papers)]
    dates = [f"from=2026-11-{d:02d}&to=2026-11-{d:02d}" for d in (9, 10, 13)]
    alone = [shop.pl(), *map(shop.pl, dates)]
    for txn, paper in zip(rows, papers):
        shop.yes(txn, paper)
    joined = [shop.pl(), *map(shop.pl, dates)]
    for statement in alone:                 # how many wait for an answer
        statement["checks"]["bank_rows_without_category"] = 0
    assert joined == alone
    assert lines(joined[0], "cost")[("invoices", "invoices")] == 10_700
    assert lines(joined[0], "expenses") == {("bank", "Rent"): 70_000}


def test_a_store_without_a_bank_notices_nothing(client):
    """Enter, verify, pay, take back, delete."""
    page = Page(client, new_shop())
    shop = Shop.__new__(Shop)
    shop.__dict__.update(page.__dict__, _paper=0)
    frio = shop.vendor()
    paper = shop.check(frio)
    assert (paper["in_bank"], shop.waiting()) == (None, [])
    shop.put(paper, verify=True)
    shop.call("post", "/catalog/invoices/unpay", invoice_ids=[paper["id"]])
    shop.call("post", "/catalog/invoices/pay", invoice_ids=[paper["id"]],
              paid_how="check", paid_on="2026-11-12", check_number="1", total=50)
    assert _payment(shop.open(paper)) == ("paid", "check", "2026-11-12", "1")
    shop.delete_invoice(paper)
    assert _links(shop.store_id) == []


def test_checks_written_wait_for_the_bank(shop, frio, monkeypatch):
    from api.Core import Clock
    today = D + timedelta(days=10)
    monkeypatch.setattr(Clock, "store_local_today", lambda *_a, **_k: today)
    early = shop.check(frio, "1", 10, D - timedelta(days=40))
    assert shop.waiting() == []                         # no bank yet
    shop.txn(-999, "ELSE", on=D - timedelta(days=30))
    one = shop.check(frio, "1042", 30)
    two = shop.check(frio, "1042", 20)
    last = shop.check(frio, "1049", 14, today - timedelta(days=20))
    late = shop.check(frio, "1050", 15, today - timedelta(days=21))
    shop.check(frio, "1051", -15)                       # nothing was written
    shop.invoice(frio, 7, **_paid("bank"))
    shop.invoice(frio, 8, **_paid("cash"))
    shop.invoice(frio, 9)
    said = [(r["day"], r["amount"], r["status"], r["label"],
             [i["id"] for i in r["vendor_payment"]["invoices"]])
            for r in shop.waiting()]
    assert said == [
        ("2026-11-10", 50, "waiting", "Frio", [one["id"], two["id"]]),
        ("2026-10-31", 14, "waiting", "Frio", [last["id"]]),
        ("2026-10-30", 15, "not_seen", "Frio", [late["id"]]),
    ]
    assert early["id"] not in [i for r in said for i in r[4]]
    assert shop.call("get", "/bank/transactions")["expected_count"] == 3
    shop.txn()
    shop.sync()
    assert [r["amount"] for r in shop.waiting()] == [14, 15]
    # A bank that goes back further: 90 days, and not one more.
    shop.txn(-1, "ELSE", on=date(2026, 1, 5))
    shop.check(frio, "1060", 60, today - timedelta(days=90))
    shop.check(frio, "1061", 61, today - timedelta(days=91))
    assert [r["amount"] for r in shop.waiting()] == [14, 15, 10, 60]


# ── Two businesses, one bank ─────────────────────────────────


def test_a_money_services_store_sees_nothing_new(client, monkeypatch):
    from api.Modules.Catalog.Services import bank_rows
    asked = []
    for name in ("_bills", "_links_of", "lock_store"):
        monkeypatch.setattr(
            bank_rows, name, lambda *a, _n=name, **k: asked.append(_n) or {})
    store_id = new_shop("msb_hybrid")
    shop = Shop(client, store_id)
    txn = shop.txn()
    shop.sync()
    row = shop.row(txn)
    assert (row["review_reason"], row["vendor_payment"], row["vendor_choices"]) == (
        "no_rule", None, 0)
    shop.pick(txn, "ignore")
    shop.undo(txn)
    assert shop.waiting() == []
    assert asked == []
    for method, tail in (("get", ""), ("get", "/of/1"), ("post", "/reject")):
        refused = shop.call(method, f"/bank/transactions/{txn}/vendor-invoices{tail}", 403)
        assert "Purchases" in str(refused) or "purchases" in str(refused)
    shop.yes(txn, {"id": 1}, code=403)


@pytest.mark.parametrize("theirs", ["an entry", "a returned check"])
def test_a_row_that_fits_both_is_picked_by_a_person(both, theirs):
    frio = both.vendor()
    paper = both.check(frio)
    if theirs == "an entry":
        line = _entry(both.store_id, D, "check_expense", 50)
    else:
        from tests.Modules.BankSync.test_return_check_match import _check
        _check(both.store_id, 50.0, D + timedelta(days=2))
    txn = both.txn()
    both.sync()
    row = both.row(txn)
    assert (row["answer"], row["review_reason"]) == ("to_review", {
        "an entry": "entries_fit", "a returned check": "returned_check"}[theirs])
    assert [i["id"] for i in row["vendor_payment"]["invoices"]] == [paper["id"]]
    if theirs == "an entry":                            # theirs: ours is not asked
        both.call("post", f"/bank/transactions/{txn}/match",
                  line_ids=[line])
        assert both.row(txn)["vendor_payment"] is None
        assert both.yes(txn, paper, code=409)["code"] == "already_answered"
    else:                                               # ours: theirs is not asked
        both.yes(txn, paper)
        assert both.row(txn)["answer"] == "vendor_invoice"


def test_an_ach_pull_leaves_it(client, monkeypatch):
    """A money transfer company's pull is not taken on the amount alone
    from a row an invoice fits."""
    from tests.Modules.BankSync.test_reconcile_engine import (
        MON, TODAY, _pull_state, _schedule, _two_days,
    )
    from api.Core import Clock
    monkeypatch.setattr(Clock, "store_local_today", lambda *_a, **_k: TODAY)
    for with_invoice in (False, True):
        store_id = new_shop("msb_hybrid")
        turn_on_retail(store_id)
        both = Shop(client, store_id)
        _two_days(store_id)
        _schedule(store_id)
        if with_invoice:
            paper = both.invoice(both.vendor(), 1590, MON)
        txn = both.txn(-1590, "ONLINE PAYMENT", on=MON)
        both.sync()
        state = _pull_state(store_id)
        assert (state[1] if state else None) == (None if with_invoice else txn)
    assert both.asks(txn) == [[paper["id"]]]


def test_a_pull_that_waits_for_a_person_is_answered_first(client, monkeypatch):
    """The company's name and another amount: the row is the pull's until
    somebody says it is not."""
    from tests.Modules.BankSync.test_reconcile_engine import (
        MON, TODAY, _pull_state, _schedule, _two_days,
    )
    from api.Modules.Batches.Services import ach_auto
    monkeypatch.setattr(ach_auto, "store_local_today", lambda *_a, **_k: TODAY)
    store_id = new_shop("msb_hybrid")
    turn_on_retail(store_id)
    both = Shop(client, store_id)
    _two_days(store_id)
    _schedule(store_id)
    txn = both.txn(-1600, "INTERMEX", on=MON)
    both.sync()
    assert _pull_state(store_id) == ("review", txn)
    paper = both.invoice(both.vendor(), 1600, MON)
    assert both.row(txn)["vendor_payment"] is None
    assert both.yes(txn, paper, code=409)["code"] == "already_answered"


def test_switched_off_and_on_again(shop, frio):
    """Off: no name, no question; the row can take another answer, which
    gives back what the yes wrote."""
    paper, other = shop.invoice(frio), shop.invoice(frio, 20)
    before = _columns(paper)
    txn, second = shop.txn(), shop.txn(-20, "FRIO ACH DEBIT")
    shop.yes(txn, paper)
    shop.yes(second, other)
    on = shop.row(txn)
    set_store_modules(shop.store_id, PURCHASES, enabled=False)
    off = shop.row(txn)
    assert (off["answer"], off["category_slug"], off["vendor_payment"]) == (
        "tag", "vendor_invoice", None)
    shop.pick(second, "ignore")
    set_store_modules(shop.store_id, PURCHASES)
    assert shop.row(txn) == on
    assert shop.has(second) == []
    assert shop.open(other)["status"] == "open"
    shop.undo(txn)
    assert _columns(paper) == before


# ── Who ──────────────────────────────────────────────────────


def _person(shop: Shop, **boxes) -> Shop:
    client, token = make_employee_client(shop.store_id, permissions=boxes)
    who = Shop.__new__(Shop)
    who.__dict__.update(
        shop.__dict__, client=client, headers={"Authorization": f"Bearer {token}"})
    return who


def test_who_may_see_and_who_may_say(shop, frio, monkeypatch):
    from api.Core import Clock
    monkeypatch.setattr(
        Clock, "store_local_today", lambda *_a, **_k: D + timedelta(days=10))
    waits, paid = shop.invoice(frio), shop.invoice(frio, 20)
    txn, done = shop.txn(), shop.txn(-20, "FRIO ACH DEBIT")
    shop.yes(done, paid)
    shop.check(frio, "1060", 60, D + timedelta(days=5))
    assert [r["amount"] for r in shop.waiting()] == [60]
    assert shop.call("get", "/bank/transactions")["expected_count"] == 1

    bank = _person(shop, bank_sync=EVERYTHING, purchases=NOTHING)
    row, joined = bank.row(txn), bank.row(done)
    assert (row["review_reason"], row["vendor_payment"], row["vendor_choices"]) == (
        "no_rule", None, 0)
    assert (joined["answer"], joined["vendor_payment"]) == ("vendor_invoice", None)
    assert bank.waiting() == []
    assert bank.call("get", "/bank/transactions")["expected_count"] == 0
    bank.call("get", f"/bank/transactions/{txn}/vendor-invoices", 403)
    bank.call("get", f"/bank/transactions/{txn}/vendor-invoices/of/{frio}", 403)

    looks = _person(shop, bank_sync=EVERYTHING, purchases={**NOTHING, "read": True})
    assert looks.asks(txn) == [[waits["id"]]]
    for who in (bank, looks):
        who.yes(txn, waits, code=403)
        who.no(txn, 403)
        who.undo(done, 403)
        who.pick(done, "ignore", 403)
        who.pick(txn, "ignore")                         # a plain row is theirs
        who.undo(txn)
    reads = _person(shop, bank_sync={**NOTHING, "read": True}, purchases=EVERYTHING)
    assert reads.asks(txn) == [[waits["id"]]]
    reads.yes(txn, waits, code=403)
    reads.no(txn, 403)

    buys = _person(shop, bank_sync=NOTHING, purchases=EVERYTHING)
    assert buys.open(paid)["in_bank"] is None
    buys.yes(txn, waits, code=403)
    assert reads.open(paid)["in_bank"]["description"] == "FRIO ACH DEBIT"
    assert shop.has(done) == [paid["id"]]
    # Purchases off: the boxes an employee still has open nothing, and the
    # row is a plain one.
    set_store_modules(shop.store_id, PURCHASES, enabled=False)
    for who in (shop, reads, looks):
        who.call("get", f"/bank/transactions/{txn}/vendor-invoices", 403)
        who.yes(txn, waits, code=403)
        who.no(txn, 403)
        assert who.waiting() == []
    bank.undo(done)


def test_another_stores_rows_and_invoices(client, shop, frio):
    other = Shop(client, new_shop())
    theirs, mine = other.check(other.vendor()), shop.invoice(frio)
    txn, foreign = shop.txn(), other.txn(desc="CHECK 9")
    shop.sync()
    assert shop.asks(txn) == [[mine["id"]]]
    shop.yes(txn, theirs, code=404)
    shop.yes(foreign, mine, code=404)
    shop.no(foreign, 404)
    shop.call("get", f"/bank/transactions/{foreign}/vendor-invoices", 404)
    of = f"/bank/transactions/{txn}/vendor-invoices/of/{theirs['vendor_id']}"
    assert shop.call("get", of)["invoices"] == []
    assert _links(other.store_id) == []
    # Their row is cancelled while their Purchases is off: our sync is not
    # theirs, and what they joined is there when it is on again.
    other.yes(foreign, theirs)
    held = _links(other.store_id)
    set_store_modules(other.store_id, PURCHASES, enabled=False)
    _bank_says(foreign, status="void")
    shop.sync()
    assert held and _links(other.store_id) == held


def test_the_name_is_only_given_by_an_invoice(shop, frio):
    txn = shop.txn()
    offered = {s for group in shop.bank_names().values() for s in group}
    assert "vendor_invoice" not in offered
    shop.pick(txn, "vendor_invoice", 422)
    shop.call("post", "/bank/rules", 422, **{
        "enabled": True, "priority": 10, "desc_match_type": "contains",
        "desc_match_value": "CHECK", "sign_filter": "", "amount_min_cents": None,
        "amount_max_cents": None, "account_filter_id": None,
        "target_kind": "vendor_invoice", "auto_post": False,
        "post_date_offset_days": 0, "description": "", "apply_to_existing": False,
    })
    # Nor as what was picked last time for these words.
    shop.yes(txn, shop.invoice(frio))
    assert shop.row(shop.txn(-33))["suggested_slug"] == ""


def test_every_answer_is_in_the_audit_log(shop, frio):
    from api.Modules.Audit.Models import OperatorAuditLog
    rent = shop.name("Rent")
    _rule(shop.store_id, "FRIO", rent)
    paper = shop.invoice(frio)
    txn, twin = (shop.txn(desc="FRIO ACH DEBIT") for _ in range(2))
    shop.sync()
    shop.no(txn)                                        # the other one asks now
    shop.yes(twin, paper)
    shop.undo(twin)
    shop.yes(twin, paper)
    shop.pick(twin, "ignore")
    with db_session():
        said = [
            (x.action, int(x.target_id), x.summary) for x in
            db.session.query(OperatorAuditLog)
              .filter_by(store_id=shop.store_id, target_type="bank_transaction")
              .order_by(OperatorAuditLog.id)]
    invoice = f"invoices={paper['id']}"
    assert said == [
        ("bank_row_asks_again", twin, "may be a vendor's invoice"),
        ("not_vendor_invoice", txn, f"{invoice} category={rent}"),
        ("join_vendor_invoice", twin, invoice),
        ("uncategorize", twin, f"was=vendor_invoice {invoice}"),
        ("join_vendor_invoice", twin, invoice),
        ("categorize", twin, f"category=ignore booked=no was=vendor_invoice {invoice}"),
    ]


# ── The table, the store's end ───────────────────────────────


def test_the_links_go_with_the_store(shop, frio):
    from api.Core.Clock import utc_now
    from api.Modules.Billing.Services.retention import purge_expired_stores
    from api.Modules.Tenancy.Models import Store
    shop.yes(shop.txn(), shop.invoice(frio))
    assert _links(shop.store_id)
    with db_session():
        store = db.session.get(Store, shop.store_id)
        store.plan, store.data_retention_until = "inactive", utc_now() - timedelta(days=1)
        db.session.commit()
        assert purge_expired_stores(db.session) == 1
    assert _links(shop.store_id) == []


def test_the_table_is_made_once(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect
    from tests._scenarios import ROOT
    from api.Modules.Catalog.Models import InvoiceBankLink

    url = f"sqlite:///{tmp_path / 'links.db'}"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    table = InvoiceBankLink.__table__
    engine = create_engine(url)

    def there():
        found = inspect(engine)
        if not found.has_table(table.name):
            return None
        return (
            {c["name"] for c in found.get_columns(table.name)},
            {i["name"] for i in found.get_indexes(table.name)},
            {u["name"] for u in found.get_unique_constraints(table.name)},
        )

    command.upgrade(cfg, "f4a8c2e6b1d7")
    made = there()
    assert made == (
        {c.name for c in table.columns}, {i.name for i in table.indexes},
        {"uq_retail_invoice_bank_link_pair"})
    assert "uq_retail_invoice_bank_link_invoice" in made[1]
    command.stamp(cfg, "b8f2d6a4c1e9")
    command.upgrade(cfg, "f4a8c2e6b1d7")                # again: nothing more
    assert there() == made
    command.downgrade(cfg, "b8f2d6a4c1e9")
    assert there() is None


def test_years_of_rows_ask_no_more_queries(shop, frio):
    """The page and a save ask as many queries with 200 rows and papers
    as with two."""
    from sqlalchemy import event
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.Catalog.Models import InvoiceBankLink, PurchaseInvoice

    def many(first: int, count: int) -> None:
        with db_session():
            for n in range(first, first + count):
                paper = PurchaseInvoice(
                    store_id=shop.store_id, vendor_id=frio, invoice_number=f"M{n}",
                    invoice_date=D, subtotal_cents=100 + n, status="open")
                txn, waits = (BankTransaction(
                    store_id=shop.store_id, stripe_bank_account_id=shop.account,
                    stripe_transaction_id=f"{kind}{n}-{shop.store_id}",
                    amount_cents=-(100 + n), description="FRIO ACH DEBIT",
                    category_slug="vendor_invoice" if kind == "a" else "",
                    status="posted", posted_at=datetime(2026, 11, 13, 9),
                ) for kind in "ab")
                db.session.add_all([paper, txn, waits])
                db.session.flush()
                if n % 2:
                    db.session.add(InvoiceBankLink(
                        store_id=shop.store_id, bank_transaction_id=txn.id,
                        invoice_id=paper.id, state="yes"))
                else:
                    txn.category_slug = "ignore"
            db.session.commit()

    def count(what) -> int:
        asked: list[str] = []
        note = lambda *args: asked.append(args[2])      # noqa: E731
        event.listen(db.engine, "before_cursor_execute", note)
        try:
            what()
        finally:
            event.remove(db.engine, "before_cursor_execute", note)
        return len(asked)

    paper = shop.invoice(frio, 9_999)
    steps = {
        "the page": lambda: shop.call("get", "/bank/transactions?per_page=100"),
        "waiting": shop.waiting,
        "a save": lambda: shop.put(paper, notes="x"),
        "a sync": shop.sync,
    }
    many(0, 2)
    for step in steps.values():
        step()
    few = {name: count(step) for name, step in steps.items()}
    many(2, 200)
    lots = {name: count(step) for name, step in steps.items()}
    assert lots == few
