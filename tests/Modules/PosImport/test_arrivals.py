"""Retail → Transactions shows a transaction as soon as the register
sends it, under its own date and time (owner, 2026-12-28).

The page has nothing to do with the day close: an open day, a day with
a department number nobody set up and a day closed by hand are listed
like any other. The books (closes, item movement, stock, Daily book)
read a day only once it is booked, as before. The table of every case is
in ``api/Modules/PosImport/SCENARIOS.md``.

Fixtures are SYNTHETIC, shaped like real Passport 22.01 files — no
store data in the repo.
"""
from __future__ import annotations

import itertools
import re
from datetime import date, datetime
from urllib.parse import urlencode

import pytest

from api.Modules.DayClose.Models import RegisterClose
from api.Modules.PosImport.Models import (
    PosItemDaySale, PosJournalFile, PosTransaction, PosTransactionLine,
    PosTransactionTender,
)
from api.Modules.PosImport.Services import (
    arrivals, commit_business_day, staged_events_for_day,
)
from api.Modules.PosImport.Services.agent import booked_days, is_booked
from api.Modules.StoreBook.Services.day_transactions import (
    transaction_sales_by_day,
)
from tests._app import db, db_session
from tests.Modules.PosImport.test_agent import _admin, _agent_upload, _issue_key
from tests.Modules.PosImport.test_ingest import _map_codes, _mk_department
from tests.Modules.PosImport.test_late_files import _quiet
from tests.Modules.PosImport.test_prepay_and_tax import (
    D, D2, DAY, DAY2, _cash_prepay, _chain_last, _chain_middle, _completion,
    _cross_day_completion, _cross_day_deposit, _deposit, _event, _fuel, _item,
    _map_all, _prepay, _stage, _store, _tender,
)
from tests.Modules.PosImport.test_reporting_date import _report

D0, D3 = "2025-03-03", "2025-03-06"
COLA = "049000000443"


@pytest.fixture(autouse=True)
def _a_server_that_just_started():
    arrivals._STILL_BEHIND.clear()
    yield
    arrivals._STILL_BEHIND.clear()


# ── Files and what the pages answer ─────────────────────────


def _ring(txn, at, amount="3.00", *, day=None, end=None, merch="10",
          tag="SaleEvent", training=False, lines=None):
    """One transaction: ``at`` and ``end`` are the register's own clock,
    ``day`` the register day it belongs to (else its own date)."""
    doc = _event(
        tag, txn=txn, start=at or f"{D} 00:00:00",
        business_date=day or at[:10], gross=amount, net=amount, tax="0",
        lines=lines or _item(amount, merch=merch) + _tender(amount),
    )
    if not at:
        doc = re.sub(r"<EventStart\w+>.*?</EventStart\w+>", "", doc)
    if end:
        on, clock = end.split(" ")
        doc = doc.replace("<BusinessDate>", (
            f"<EventEndDate>{on}</EventEndDate>"
            f"<EventEndTime>{clock}</EventEndTime><BusinessDate>"
        ))
    if training:
        doc = doc.replace('<TrainingModeFlag value="no"/>',
                          '<TrainingModeFlag value="yes"/>')
    return doc


def _together(*docs):
    """Passport's combined file: the events of ``docs`` in one."""
    events = "".join(
        re.search(r"</JournalHeader>(.*)</JournalReport>", doc, re.S).group(1)
        for doc in docs
    )
    return re.sub(
        r"(</JournalHeader>).*(</JournalReport>)",
        lambda m: m.group(1) + events + m.group(2), docs[0], flags=re.S,
    )


@pytest.fixture()
def till(client, test_store_id):
    return Till(client, test_store_id)


class Till:
    """A store whose register sends, and the pages that show it."""

    def __init__(self, client, store_id, codes=("10", "1024")):
        self.client, self.sid = client, store_id
        self.h = _admin(client, store_id)
        self.key = _issue_key(client, self.h)["key"]
        self.dept = _mk_department(client, self.h, f"All {store_id}")
        if codes:
            self.map(*codes)

    def map(self, *codes):
        _map_codes(self.client, self.h, {c: self.dept["id"] for c in codes})

    def send(self, name, doc):
        resp = _agent_upload(self.client, self.key, name, doc)
        assert resp.status_code == 200, resp.text
        return resp.json()

    def _get(self, path, start, end, **params):
        resp = self.client.get(
            f"/api/v2/{path}?"
            + urlencode({"start": start, "end": end or start, **params}),
            headers=self.h,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    def listed(self, start=D, end=None, **params):
        return self._get("posimport/transactions", start, end, **params)

    def numbers(self, start=D, end=None, **params):
        return [r["transaction_no"] for r in self.listed(start, end, **params)["rows"]]

    def items(self, start=D, end=None, **params):
        return self._get("posimport/transaction-lines", start, end, **params)

    def ids(self, start=D, end=None):
        return {r["transaction_no"]: r["id"] for r in self.listed(start, end)["rows"]}

    def opened(self, txn_id):
        resp = self.client.get(
            f"/api/v2/posimport/transactions/{txn_id}", headers=self.h,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["transaction"]

    def closes(self, day=D):
        body = self.client.get(f"/api/v2/dayclose/day/{day}", headers=self.h).json()
        return [round(c["gross_sales"], 2) for c in body["closes"]]

    def moved(self, day=D):
        """How many of the cola the item movement counts."""
        with db_session():
            return sum(r.quantity for r in db.session.query(PosItemDaySale).filter_by(
                store_id=self.sid, business_date=date.fromisoformat(day),
                pos_code=COLA,
            ))


def _rows(sid):
    """Every stored transaction with its items and payments, but for the
    marks of the books themselves."""
    def values(row, skip):
        return {
            c.name: getattr(row, c.name) for c in row.__table__.columns
            if c.name not in {"id", "store_id", *skip}
        }
    children = {}
    for model in (PosTransactionLine, PosTransactionTender):
        for row in db.session.query(model).filter_by(store_id=sid).order_by(model.id):
            children.setdefault((row.transaction_id, model), []).append(
                values(row, {"transaction_id"}),
            )
    return {
        t.source_file: (
            values(t, {"unbooked", "dated_by_period", "created_at"}),
            children.get((t.id, PosTransactionLine), []),
            children.get((t.id, PosTransactionTender), []),
        )
        for t in db.session.query(PosTransaction).filter_by(store_id=sid)
    }


def _arrive(sid, name, doc):
    """An upload whose day is not booked: staged, then listed."""
    result = _stage(sid, name, doc)
    db.session.commit()
    listed = arrivals.list_arrivals(db.session, sid, result)
    db.session.commit()
    return listed


def _book(sid, day):
    commit_business_day(
        db.session, sid, day,
        events=staged_events_for_day(db.session, sid, day), created_by=None,
    )
    db.session.commit()


# ── Listed at once, whatever the day close does ─────────────


def test_an_open_day_is_listed_and_the_books_do_not_move(till):
    till.send("P1.xml", _ring("101", f"{D} 09:00:00", end=f"{D} 09:00:40"))

    [row] = till.listed()["rows"]
    assert (row["transaction_no"], row["grand_total"]) == ("101", 3.0)
    assert till.listed()["total_grand"] == 3.0
    [line] = till.items()["rows"]
    assert (line["pos_code"], line["amount"]) == (COLA, 3.0)
    opened = till.opened(row["id"])
    assert [i["amount"] for i in opened["lines"]] == [3.0]
    assert [p["amount"] for p in opened["tenders"]] == [3.0]
    # Nothing on the page says the day is still open.
    assert not [k for k in {**row, **opened} if "booked" in k]

    assert till.closes() == []
    assert till.moved() == 0
    with db_session():
        assert is_booked(db.session, till.sid, DAY) is False
        assert booked_days(db.session, till.sid, [DAY]) == set()
        assert transaction_sales_by_day(db.session, till.sid, DAY, DAY) == {}


def test_a_day_with_a_number_not_set_up_is_listed(client, test_store_id):
    till = Till(client, test_store_id, codes=())
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("102", f"{D} 10:00:00"))
    # The next day has begun: D could be booked but for its number.
    till.send("P3.xml", _ring("103", f"{D2} 09:00:00"))
    assert till.numbers(D) == ["102", "101"] and till.numbers(D2) == ["103"]
    assert till.closes() == []
    had = till.ids()

    # The number is added: the day books, nothing twice, the same ids.
    till.map("10")
    till.send("P4.xml", _ring("104", f"{D2} 09:30:00"))
    assert till.closes() == [6.0]
    assert till.ids() == had
    assert till.moved() == 2


def test_a_day_closed_by_hand_is_listed(till):
    with db_session():
        db.session.add(RegisterClose(
            store_id=till.sid, report_date=DAY, register_label="Till 1",
            gross_sales_cents=300, source="manual",
        ))
        db.session.commit()
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("102", f"{D2} 09:00:00"))
    assert till.numbers(D) == ["101"]
    # The day is the person's: never booked beside what they typed.
    assert till.closes() == [3.0]
    with db_session():
        assert is_booked(db.session, till.sid, DAY) is False


def test_the_page_never_asks_whether_a_day_is_booked():
    """"The Transactions page has nothing to do with the day close"
    (owner, 2026-12-28): its two readers know no booking."""
    import inspect

    from api.Modules.PosImport.Services import transaction_lines, transactions
    for module in (transactions, transaction_lines):
        code = re.sub(r'""".*?"""|#[^\n]*', "", inspect.getsource(module), flags=re.S)
        assert "unbooked" not in code and "is_booked" not in code


def test_the_next_days_first_sale_books_the_day_once(till):
    for n in range(1, 4):
        till.send(f"P{n}.xml", _ring(f"10{n}", f"{D} 0{n}:00:00"))
    had = till.ids()
    assert len(had) == 3 and till.closes() == []

    till.send("P4.xml", _ring("104", f"{D2} 09:00:00"))
    assert till.closes() == [9.0]
    assert till.moved() == 3
    # Every one once, and a link to one still opens it.
    assert till.ids() == had
    assert till.opened(had["101"])["transaction_no"] == "101"
    with db_session():
        marks = {
            t.transaction_no: t.unbooked for t in
            db.session.query(PosTransaction).filter_by(store_id=till.sid)
        }
    assert marks == {"101": False, "102": False, "103": False, "104": True}


def test_every_kind_is_listed(till):
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("102", f"{D} 09:10:00", "-2.00", tag="RefundEvent"))
    till.send("P3.xml", _ring("103", f"{D} 09:20:00", "7.00", tag="VoidEvent"))
    till.send("P4.xml", _ring("104", f"{D} 09:30:00", "5.00", training=True))
    no_sale = _ring("105", f"{D} 09:40:00", "0", tag="OtherEvent", lines=" ").replace(
        "<TransactionDetailGroup>",
        "<AlertDetail><AlertType>noSale</AlertType></AlertDetail>"
        "<TransactionDetailGroup>",
    )
    till.send("P5.xml", no_sale)
    body = till.listed()
    assert [r["transaction_no"] for r in body["rows"]] == [
        "105", "104", "103", "102", "101",
    ]
    assert body["kind_counts"]["refund"] == body["kind_counts"]["void"] == 1
    # A void and training mode are listed and never added.
    assert body["total_grand"] == 1.0
    assert [r["training_mode"] for r in body["rows"]] == [
        False, True, False, False, False,
    ]


# ── Fuel prepays: counted once, in any order ────────────────


def _pumped(txn, start, link):
    return _event(
        "SaleEvent", txn=txn, start=start, business_date=D, link=link,
        lines=_prepay("30", status="cancel", pump="4") + _fuel("30", "10.718")
        + _tender("30"), gross="30", net="30", tax="0",
    )


PREPAYS = {
    "pumped": (3216, [_deposit(), _completion()]),
    "all handed back": (0, [_deposit(), _completion(tag="VoidEvent")]),
    "a chain of three": (2734, [
        _cash_prepay("6844", f"{D} 15:57:39", amount="100"),
        _chain_middle(link_start=f"{D} 15:57:39"), _chain_last(),
    ]),
    "a chain that names itself": (2734, [
        _cash_prepay("6844", f"{D} 15:57:39", amount="100"),
        _chain_middle(link_start=f"{D} 16:01:22"), _chain_last(),
    ]),
    "a chain over the day close": (2734 + 300, [
        _cash_prepay("6844", f"{D} 15:57:39", amount="100"),
        _chain_middle(link_start=f"{D} 15:57:39"),
        _chain_last().replace(
            f"<BusinessDate>{D}<", f"<BusinessDate>{D2}<",
        ),
        _ring("9", f"{D} 08:00:00"),
    ]),
    "cancelled and paid again": (3000, [
        _cash_prepay("9913", f"{D} 11:35:52"),
        _cash_prepay("9914", f"{D} 11:36:23", status="cancel",
                     suspended=False, change="-30.00"),
        _cash_prepay("9915", f"{D} 11:36:35"),
        _pumped("9919", f"{D} 11:40:36", ("1", "9915", f"{D} 11:36:35")),
    ]),
    "two deposits, one cancelled": (3000, [
        _cash_prepay("9913", f"{D} 11:30:52"),
        _cash_prepay("9914", f"{D} 11:33:23"),
        _cash_prepay("9916", f"{D} 11:36:23", status="cancel",
                     suspended=False, change="-30.00"),
    ]),
    "the next register day": (3216 + 300, [
        _cross_day_deposit(), _cross_day_completion(),
        _ring("9", f"{D} 08:00:00"),
    ]),
}


@pytest.mark.parametrize("case", PREPAYS)
def test_a_prepay_is_listed_as_booking_writes_it_in_any_order(case):
    """Its two (or more) transactions come in any order; the list ends
    at what booking the days writes: one of them counted."""
    cents, docs = PREPAYS[case]
    with db_session():
        for n, order in enumerate(itertools.permutations(range(len(docs)))):
            sid = _store(f"prepay-{n}")
            _map_all(sid, "10", "1024")
            for i in order:
                assert _arrive(sid, f"P{i}.xml", docs[i]) == 1
            listed = _rows(sid)
            assert sum(
                t["grand_total_cents"] for t, _i, _p in listed.values()
                if t["kind"] in ("sale", "refund") and not t["superseded"]
            ) == cents, order
            for day in (DAY, DAY2):
                if staged_events_for_day(db.session, sid, day):
                    _book(sid, day)
            assert _rows(sid) == listed, order


def test_a_prepay_in_one_combined_file(till):
    till.send("C1.xml", _together(_completion(), _deposit(), _ring("9", f"{D} 08:00:00")))
    body = till.listed()
    assert {r["transaction_no"]: r["superseded"] for r in body["rows"]} == {
        "1481": False, "1475": True, "9": False,
    }
    assert body["total_grand"] == 32.16 + 3.0


def test_a_completion_of_a_booked_days_deposit(till):
    till.send("P1.xml", _cross_day_deposit())
    till.send("P2.xml", _ring("100", f"{D} 08:00:00"))
    till.send("P3.xml", _ring("200", f"{D2} 01:00:00"))
    assert till.closes() == [45.0]
    had = till.ids(D, D2)
    till.send("P4.xml", _cross_day_completion())
    # Both days' transactions, the deposit no longer counted.
    body = till.listed(D, D2)
    assert body["total_grand"] == 32.16 + 6.0
    assert {r["transaction_no"]: r["superseded"] for r in body["rows"]} == {
        "100": False, "1475": True, "1481": False, "200": False,
    }
    assert till.closes() == [3.0]
    assert had.items() <= till.ids(D, D2).items()


def test_a_cancelled_prepay_replaces_one_deposit_only(till):
    """Its day is booked with one of two equal deposits replaced; the
    other, whose file comes late, counts."""
    till.send("P1.xml", _cash_prepay("9913", f"{D} 11:30:52"))
    till.send("P2.xml", _cash_prepay(
        "9916", f"{D} 11:36:23", status="cancel", suspended=False,
        change="-30.00",
    ))
    till.send("P3.xml", _ring("100", f"{D} 08:00:00"))
    till.send("P4.xml", _ring("200", f"{D2} 09:00:00"))
    assert till.listed()["total_grand"] == 3.0
    till.send("P5.xml", _cash_prepay("9914", f"{D} 11:33:23"))
    assert till.listed()["total_grand"] == 33.0
    _quiet(till.sid)
    till.send("P6.xml", _ring("201", f"{D2} 10:00:00"))
    assert (till.listed()["total_grand"], till.closes()) == (33.0, [33.0])


# ── Sent again, late, unreadable ────────────────────────────


def test_the_same_transaction_again_is_listed_once(till):
    first = _ring("101", f"{D} 09:00:00")
    other = _ring("102", f"{D} 10:00:00")
    till.send("P1.xml", first)
    assert till.send("P1.xml", first)["duplicate"] is True
    till.send("P1-again.xml", first)              # Repoll: a new file name
    till.send("C1.xml", _together(first, other))  # and a combined file
    assert till.numbers() == ["102", "101"]
    assert till.listed()["total_grand"] == 6.0
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.numbers() == ["102", "101"]
    assert till.closes() == [6.0]


def test_a_cut_off_file_sent_again_whole(till):
    whole = _together(
        _ring("101", f"{D} 09:00:00"), _ring("102", f"{D} 10:00:00"),
        _ring("103", f"{D} 11:00:00"),
    )
    assert till.send("C1.xml", whole[:whole.index("<TransactionID>103")])["parse_error"]
    assert till.numbers() == []
    till.send("C1.xml", whole)
    assert till.numbers() == ["103", "102", "101"]
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.numbers() == ["103", "102", "101"]
    assert till.closes() == [9.0]


def test_a_copy_with_more_transactions_replaces_the_listed_ones(till):
    """One bad event is left out and the others are listed; sent again
    with that one readable, all are, none twice, as the new copy has
    them (its second one is 4.00 there, 3.00 in the first copy)."""
    first, second, third = (_ring(f"10{n}", f"{D} 0{n}:00:00") for n in (1, 2, 3))
    good = _together(first, _ring("102", f"{D} 02:00:00", "4.00"), third)
    bad = _together(first, second, third).replace(
        "<SalesQuantity>1<", "<SalesQuantity>x<", 1,
    )
    assert till.send("C1.xml", bad)["parse_error"].startswith("1 of 3 events")
    assert till.numbers() == ["103", "102"]
    till.send("C1.xml", good)
    assert till.numbers() == ["103", "102", "101"]
    assert till.items()["total_amount"] == 10.0
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.numbers() == ["103", "102", "101"]
    assert till.closes() == [10.0]


def test_a_late_sale_is_listed_at_once_and_counted_once(till):
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("200", f"{D2} 09:00:00"))
    assert till.closes() == [3.0]
    till.send("P3.xml", _ring("102", f"{D} 10:00:00", "5.00"))
    # On the page now; in the books when the day is booked again.
    assert till.numbers() == ["102", "101"]
    assert till.closes() == [3.0] and till.moved() == 1
    had = till.ids()

    _quiet(till.sid)
    till.send("P4.xml", _ring("201", f"{D2} 10:00:00"))
    assert till.closes() == [8.0] and till.moved() == 2
    assert till.ids() == had


def test_the_drawer_count_stays_with_its_day(till):
    """A day waits for its department number, one of its sales after
    midnight. The count typed for the next day, booked meanwhile, stays
    there when the first one is booked."""
    till.send("P1.xml", _ring("101", f"{D} 09:00:00", merch="77"))
    till.send("P2.xml", _ring("102", f"{D2} 01:00:00", day=D))
    till.send("P3.xml", _ring("201", f"{D2} 09:00:00"))
    till.send("P4.xml", _ring("202", f"{D2} 20:00:00"))
    till.send("P5.xml", _ring("301", f"{D3} 09:00:00"))
    assert (till.closes(D), till.closes(D2)) == ([], [6.0])
    with db_session():
        close = db.session.query(RegisterClose).filter_by(store_id=till.sid).one()
        close.cash_counted = 480
        db.session.commit()
    till.map("77")
    till.send("P6.xml", _ring("302", f"{D3} 10:00:00"))
    assert (till.closes(D), till.closes(D2)) == ([6.0], [6.0])
    with db_session():
        counted = {
            c.report_date.isoformat(): c.cash_counted
            for c in db.session.query(RegisterClose).filter_by(store_id=till.sid)
        }
    assert counted == {D: None, D2: 480}


# ── One bad file, one bad moment ────────────────────────────


def _fails_on(monkeypatch, name):
    real = arrivals.write_transactions

    def write(db_, store_id, day, events, **kw):
        if any(e.source_file == name for e in events):
            raise RuntimeError("cannot be written")
        return real(db_, store_id, day, events, **kw)
    monkeypatch.setattr(arrivals, "write_transactions", write)


def test_one_file_that_cannot_be_listed_stops_nothing(till, monkeypatch):
    _fails_on(monkeypatch, "P2.xml")
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("102", f"{D} 10:00:00"))
    till.send("P3.xml", _ring("103", f"{D} 11:00:00"))
    assert till.numbers() == ["103", "101"]
    # It is kept, and the books have it.
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.closes() == [9.0]
    assert till.numbers() == ["103", "102", "101"]


def test_a_file_that_fails_halfway_leaves_no_half_behind(till, monkeypatch):
    """Its first sale is written when the second one fails: neither
    stays, and the file before it and after it do."""
    real = arrivals.write_transactions

    def write(db_, store_id, day, events, **kw):
        if any(e.source_file.startswith("C2") for e in events):
            real(db_, store_id, day, events[:1], **kw)
            db_.flush()
            raise RuntimeError("cannot be written")
        return real(db_, store_id, day, events, **kw)
    both = _together(_ring("102", f"{D} 10:00:00"), _ring("103", f"{D} 11:00:00"))
    with monkeypatch.context() as m:
        m.setattr(arrivals, "write_transactions", write)
        till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
        till.send("C2.xml", both)
        till.send("P4.xml", _ring("104", f"{D} 12:00:00"))
        assert till.numbers() == ["104", "101"]
    _minutes_later(monkeypatch)
    till.send("P5.xml", _ring("105", f"{D} 13:00:00"))
    assert till.numbers() == ["105", "104", "103", "102", "101"]


def _minutes_later(monkeypatch):
    later = arrivals.time.monotonic() + arrivals._LOOK_AGAIN_AFTER + 1
    monkeypatch.setattr(arrivals.time, "monotonic", lambda: later)


def test_what_another_server_process_could_not_list_is_found_in_minutes(
    till, monkeypatch,
):
    """Live runs two: one could not list P2, and only that one knows."""
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    with db_session():
        _stage(till.sid, "P2.xml", _ring("102", f"{D} 10:00:00"))
        db.session.commit()
    till.send("P3.xml", _ring("103", f"{D} 11:00:00"))
    assert till.numbers() == ["103", "101"]
    _minutes_later(monkeypatch)
    # A file sent again asks too.
    till.send("P3.xml", _ring("103", f"{D} 11:00:00"))
    assert till.numbers() == ["103", "102", "101"]


def test_a_booking_that_fails_lists_the_upload_all_the_same(till, monkeypatch):
    """The program sends the file again, and by then it is one the
    server has: its sale must be on the page already."""
    from api.Modules.PosImport import Controllers

    def fails(*_a, **_kw):
        raise RuntimeError("two at the same moment")
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    with monkeypatch.context() as m:
        m.setattr(Controllers, "book_after_upload", fails)
        with pytest.raises(RuntimeError):
            till.send("P2.xml", _ring("102", f"{D} 10:00:00"))
    assert till.numbers() == ["102", "101"]
    assert till.send("P2.xml", _ring("102", f"{D} 10:00:00"))["duplicate"] is True
    assert till.numbers() == ["102", "101"]
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.closes() == [6.0]
    assert till.numbers() == ["102", "101"]


def test_a_better_copy_for_a_booked_day_leaves_what_was_booked(till):
    """The day was booked with the two readable sales of a combined
    file; the copy that comes later has all three. The booked rows stay
    on the page until the day is booked again, then all three, once."""
    first, second, third = (_ring(f"10{n}", f"{D} 0{n}:00:00") for n in (1, 2, 3))
    good = _together(first, second, third)
    bad = good.replace("<SalesQuantity>1<", "<SalesQuantity>x<", 1)
    till.send("C1.xml", bad)
    till.send("P9.xml", _ring("900", f"{D2} 09:00:00"))
    assert till.closes() == [6.0]
    till.send("C1.xml", good)
    assert set(till.numbers()) >= {"103", "102"}
    _quiet(till.sid)
    till.send("P10.xml", _ring("901", f"{D2} 10:00:00"))
    assert till.numbers() == ["103", "102", "101"]
    assert till.closes() == [9.0]


def test_big_files_are_caught_up_a_few_at_a_time(till, monkeypatch):
    """A combined file holds hundreds of sales: the upload that lists
    what was left behind stops after so many, the next one goes on."""
    with db_session():
        for n in range(1, 5):
            _stage(till.sid, f"C{n}.xml", _together(
                _ring(f"{n}01", f"{D} 0{n}:00:00"), _ring(f"{n}02", f"{D} 0{n}:10:00"),
            ))
        db.session.commit()
    monkeypatch.setattr(arrivals, "CATCH_UP_TRANSACTIONS", 3)
    till.send("P9.xml", _ring("901", f"{D} 09:00:00"))
    assert till.numbers() == ["901", "402", "401"]
    till.send("P9.xml", _ring("901", f"{D} 09:00:00"))
    assert till.numbers() == ["901", "402", "401", "302", "301", "202", "201"]
    till.send("P9.xml", _ring("901", f"{D} 09:00:00"))
    assert len(till.numbers()) == 9


def test_a_listing_that_fails_whole_is_made_up_by_the_next_upload(
    till, monkeypatch,
):
    def away(*_a, **_kw):
        raise RuntimeError("the database is away")
    till.send("P0.xml", _ring("100", f"{D} 08:00:00"))
    with monkeypatch.context() as m:
        m.setattr(arrivals, "_unlisted_files", away)
        till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
        till.send("P2.xml", _ring("200", f"{D2} 09:00:00"))
        # The files are kept and the day is booked all the same.
        assert till.closes() == [6.0]
        assert till.numbers(D2) == []
    till.send("P3.xml", _ring("201", f"{D2} 10:00:00"))
    assert till.numbers(D2) == ["201", "200"]


def test_what_came_before_this_release_is_listed_by_the_next_upload(
    till, monkeypatch,
):
    with db_session():
        for n in range(1, 6):
            _stage(till.sid, f"P{n}.xml", _ring(f"10{n}", f"{D} 0{n}:00:00"))
        # Too old to go back to.
        _stage(till.sid, "P0.xml", _ring("1", "2024-12-01 09:00:00"))
        db.session.commit()
    monkeypatch.setattr(arrivals, "CATCH_UP_FILES", 2)
    assert till.numbers() == []
    till.send("P6.xml", _ring("106", f"{D} 06:00:00"))
    # The newest first, so many an upload; a file sent again helps too.
    assert till.numbers() == ["106", "105"]
    till.send("P6.xml", _ring("106", f"{D} 06:00:00"))
    assert till.numbers() == ["106", "105", "104", "103"]
    for _ in range(2):
        till.send("P6.xml", _ring("106", f"{D} 06:00:00"))
    assert till.numbers() == ["106", "105", "104", "103", "102", "101"]
    assert arrivals._behind(till.sid) == 0
    assert till.numbers("2024-12-01") == []


def test_two_stores_keep_their_own():
    """The same file names, the same transaction numbers, one store
    half a prepay behind the other."""
    with db_session():
        one, two = _store("one"), _store("two")
        _arrive(one, "P1.xml", _deposit())
        _arrive(two, "P1.xml", _deposit())
        _arrive(two, "P2.xml", _completion())
        assert [t["superseded"] for t, _i, _p in _rows(one).values()] == [False]
        assert {n: t["superseded"] for n, (t, _i, _p) in _rows(two).items()} == {
            "P1.xml": True, "P2.xml": False,
        }


# ── The books read booked days only ─────────────────────────


def test_a_neighbour_day_never_counts_an_open_days_sales(till):
    """Two register days on one date of the books: the first closed at
    8:00 AM, the second is still open."""
    till.send("P1.xml", _ring("101", f"{D} 01:00:00", day=D0))
    till.send("M0.xml", _report(D0, f"{D} 00:30:00", f"{D} 08:00:00"))
    till.send("P2.xml", _ring("102", f"{D} 09:00:00", "5.00"))
    till.send("P3.xml", _ring("103", f"{D} 10:00:00", "7.00"))
    # D0 is booked onto D; D's own sales are listed there and no more.
    assert till.closes(D) == [3.0]
    assert till.moved(D) == 1
    assert till.numbers(D) == ["103", "102", "101"]
    with db_session():
        assert transaction_sales_by_day(db.session, till.sid, DAY, DAY) == {DAY: 300}


def test_the_stock_reads_booked_sales_only(till):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Catalog.Services.stock import count_item, stock_of
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, till.sid).timezone = "America/Chicago"
        item = PriceBookItem(store_id=till.sid, pos_code=COLA, name="Cola")
        db.session.add(item)
        db.session.flush()
        # 8:00 AM at the store.
        count_item(db.session, item, 10, by_name="Sam", at=datetime(2025, 3, 4, 14))
        db.session.commit()
        item_id = int(item.id)

    def left():
        with db_session():
            item = db.session.get(PriceBookItem, item_id)
            return stock_of(db.session, till.sid, item).on_hand

    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    assert left() == 10
    till.send("P2.xml", _ring("200", f"{D2} 09:00:00"))
    assert left() == 9


def test_the_dashboard_stays_on_today_after_tonights_close(till):
    from api.Modules.Dashboard.Controllers import _register_activity
    till.send("P1.xml", _ring("101", f"{D} 09:00:00"))
    till.send("P2.xml", _ring("102", f"{D} 21:00:00", "5.00"))
    till.send("M1.xml", _report(D, f"{D} 00:00:00", f"{D} 22:07:00"))
    till.send("P3.xml", _ring("103", f"{D} 22:30:00", day=D2))
    with db_session():
        tile = _register_activity(db.session, till.sid, DAY)
        assert (tile["date"], tile["receipts"]) == (D, 2)
        # The next morning it moves on.
        tile = _register_activity(db.session, till.sid, DAY2)
        assert (tile["date"], tile["receipts"]) == (D2, 1)


# ── Its own date and time ───────────────────────────────────


def test_a_sale_after_the_close_is_under_its_own_date(till):
    """The register is closed at 10:07 PM, a Coke is rung at 10:30 PM:
    Transactions has it under that date, the Daily book the next day."""
    till.send("P1.xml", _ring("101", f"{D} 21:00:00"))
    till.send("M1.xml", _report(D, f"{D} 00:00:00", f"{D} 22:07:00"))
    till.send("P2.xml", _ring("102", f"{D} 22:30:00", "5.00", day=D2))
    till.send("P3.xml", _ring("201", f"{D2} 09:00:00"))
    till.send("P4.xml", _ring("301", f"{D3} 09:00:00"))
    assert till.numbers(D) == ["102", "101"]
    assert till.numbers(D2) == ["201"]
    assert till.listed(D)["total_grand"] == 8.0
    assert (till.closes(D), till.closes(D2)) == ([3.0], [8.0])
    assert till.opened(till.ids(D)["102"])["reporting_date"] == D2
    # The Items tab and both searches go by it too.
    assert [r["transaction_no"] for r in till.items(D)["rows"]] == ["102", "101"]
    assert till.items(D)["total_amount"] == 8.0
    assert till.numbers(D, q="cola") == ["102", "101"]
    assert till.numbers(D2, q="cola") == ["201"]
    assert till.items(D2, q="cola")["total"] == 1
    assert till.numbers(D, D3, q="cola") == ["301", "201", "102", "101"]
    assert till.items(D, D3, q="cola")["total"] == 4


def test_a_register_day_over_two_dates_is_split_by_each_sale(till):
    till.send("P1.xml", _ring("101", f"{D} 23:55:00", day=D))
    till.send("P2.xml", _ring("102", f"{D2} 00:10:00", day=D))
    till.send("P3.xml", _ring("103", f"{D2} 14:00:00", day=D))
    till.send("M1.xml", _report(D, f"{D} 23:50:00", f"{D2} 23:50:00"))
    till.send("P4.xml", _ring("104", f"{D2} 23:55:00", day=D2))
    assert till.numbers(D) == ["101"]
    assert till.numbers(D2) == ["104", "103", "102"]
    assert till.numbers(D, D2) == ["104", "103", "102", "101"]
    # One date in the books, as before.
    assert (till.closes(D), till.closes(D2)) == ([], [9.0])


def test_a_day_nobody_closed_for_three_dates(till):
    till.send("P1.xml", _ring("101", f"{D} 12:00:00", day=D))
    till.send("P2.xml", _ring("102", f"{D2} 12:00:00", day=D))
    till.send("P3.xml", _ring("103", f"{D3} 12:00:00", day=D))
    for n, day in enumerate((D, D2, D3), 1):
        assert till.numbers(day) == [f"10{n}"]
        assert [r["transaction_no"] for r in till.items(day)["rows"]] == [f"10{n}"]


def test_the_end_says_it_then_the_start_then_the_books(till):
    till.send("P1.xml", _ring("101", f"{D} 23:58:00", end=f"{D2} 00:01:00", day=D))
    till.send("P2.xml", _ring("102", f"{D} 23:59:00", day=D))
    till.send("P3.xml", _ring("103", "", day=D))
    # Over midnight: the date it ended. No end: when it started. No time
    # at all: the day the books have it on.
    assert till.numbers(D2) == ["101"]
    assert till.numbers(D) == ["102", "103"]
    assert [r["transaction_no"] for r in till.items(D)["rows"]] == ["102", "103"]


def test_a_range_takes_its_first_and_its_last_minute(till):
    for n, at in enumerate((
        f"{D0} 23:59:59", f"{D} 00:00:00", f"{D} 23:59:59", f"{D2} 00:00:00",
    )):
        till.send(f"P{n}.xml", _ring(f"10{n}", at, end=at, day=D))
    assert till.numbers(D) == ["102", "101"]
    assert till.numbers(D0, D) == ["102", "101", "100"]
    assert [r["transaction_no"] for r in till.items(D)["rows"]] == ["102", "101"]


@pytest.mark.parametrize("zone", ["", "America/Chicago", "Pacific/Honolulu"])
def test_the_date_is_the_registers_own_in_any_timezone(till, zone):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, till.sid).timezone = zone
        db.session.commit()
    till.send("P1.xml", _ring("101", f"{D} 00:05:00"))
    till.send("P2.xml", _ring("102", f"{D} 23:55:00"))
    assert till.numbers(D) == ["102", "101"]
    assert till.numbers(D0) == till.numbers(D2) == []


def test_a_late_close_report_moves_the_books_and_never_the_page(till):
    """The day's close report comes after the next day's first sales:
    the books' date of the listed ones follows, the page's does not."""
    till.send("P1.xml", _ring("101", f"{D} 20:00:00"))
    till.send("P2.xml", _ring("102", f"{D2} 01:00:00", day=D))
    till.send("P3.xml", _ring("201", f"{D2} 19:30:00", "5.00", day=D2))
    till.send("P4.xml", _ring("202", f"{D3} 02:00:00", "5.00", day=D2))
    page = [(day, till.numbers(day)) for day in (D, D2, D3)]
    assert page == [(D, ["101"]), (D2, ["201", "102"]), (D3, ["202"])]
    ids = till.ids(D, D3)

    till.send("M1.xml", _report(D, f"{D} 19:00:00", f"{D2} 19:00:00"))
    assert [(day, till.numbers(day)) for day in (D, D2, D3)] == page
    assert (till.closes(D), till.closes(D2)) == ([], [6.0])
    # The open day was guessed from the old one: its date moved too, and
    # its items' with it.
    assert till.opened(ids["201"])["reporting_date"] == D3
    [line] = [r for r in till.items(D2)["rows"] if r["transaction_no"] == "201"]
    assert line["reporting_date"] == D3
    assert till.ids(D, D3) == ids
