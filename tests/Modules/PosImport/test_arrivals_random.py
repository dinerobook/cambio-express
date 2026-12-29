"""Listing a transaction as it comes in changes no figure of the books.

Random stores: register days that close at any hour, sales after the
close, prepays completed on the next day, refunds, voids, training mode,
files late, twice, in combined files and out of order, close reports late,
a department number set up halfway. The same uploads go to two stores,
one with the listing step and one without it (as before 2026-12-28), and
after every upload both have the same books. The list itself is checked
against what was rung: every transaction once, under its own date.
``ARRIVAL_SEEDS`` runs more stores (``ARRIVAL_SEEDS=0-200``).
"""
from __future__ import annotations

import os
import random
from datetime import date, datetime, timedelta

import pytest

from api.Core.Clock import utc_now
from api.Modules.DayClose.Models import HourlySale, RegisterClose
from api.Modules.PosImport.Models import (
    PosItemDaySale, PosJournalFile, PosMerchandiseMap, PosTransaction,
)
from api.Modules.PosImport.Services import (
    PosImportError, arrivals, commit_business_day, stage_journal_file,
    staged_events_for_day,
)
from api.Modules.PosImport.Services.agent import (
    book_after_upload, book_late_after_mapping, redate_one_old_day,
)
from api.Modules.PosImport.Services.transaction_lines import (
    list_transaction_lines,
)
from api.Modules.PosImport.Services.transactions import list_transactions
from tests._app import db, db_session
from tests.Modules.PosImport.test_arrivals import _ring, _rows, _together
from tests.Modules.PosImport.test_prepay_and_tax import (
    _event, _fuel, _item, _map_all, _prepay, _store, _tender,
)
from tests.Modules.PosImport.test_reporting_date import _report

FIRST = date(2025, 3, 3)
DAYS = 4


def _seeds() -> range:
    first, _, last = os.environ.get("ARRIVAL_SEEDS", "0-8").partition("-")
    return range(int(first), int(last))


def _said(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M:%S")


def _rung(rng: random.Random):
    """[(number, its own time, file text, the money it counts)] and the
    close reports, day by day: what the register writes."""
    rung, reports, no = [], [], 100
    began = datetime(2025, 3, 3, rng.choice([0, 6, 20]), 0, 0)
    for n in range(DAYS):
        day = FIRST + timedelta(days=n)
        closed = datetime.combine(
            day + timedelta(days=began.hour >= 20),
            datetime.min.time(),
        ) + timedelta(hours=rng.randint(19, 26), minutes=rng.randint(0, 59))
        for at in sorted(
            began + (closed - began) * rng.random() for _ in range(rng.randint(3, 7))
        ):
            at, no = at.replace(microsecond=0), no + 1
            bd = day.isoformat()
            cents = rng.choice([300, 525, 1010])
            money = f"{cents / 100:.2f}"
            kind = rng.choice(["sale"] * 6 + ["refund", "void", "training"])
            if rng.random() < 0.3:
                rung += _prepaid(rng, no, at, bd, closed)
                no += 1
                continue
            sign, tag = ("-", "RefundEvent") if kind == "refund" else ("", {
                "void": "VoidEvent",
            }.get(kind, "SaleEvent"))
            rung.append((str(no), at, _ring(
                str(no), _said(at), sign + money, day=bd, tag=tag,
                merch=rng.choice(["10", "10", "77"]) if n < 2 else "10",
                training=kind == "training",
            ), {"sale": cents, "refund": -cents}.get(kind, 0)))
        reports.append((closed, _report(day.isoformat(), _said(began), _said(closed))))
        began = closed + timedelta(minutes=1)
    return rung, reports


def _prepaid(rng, no, at, bd, closed):
    """A deposit, and what the pump or the cashier made of it, maybe
    after the close and then on the next register day."""
    amount = rng.choice(["20", "40"])
    then = at + timedelta(minutes=rng.randint(1, 50), seconds=7)
    day = (
        bd if then <= closed
        else (date.fromisoformat(bd) + timedelta(days=1)).isoformat()
    )
    cancel = _prepay(amount, status="cancel")
    deposit = _event(
        "SaleEvent", txn=str(no), start=_said(at), business_date=bd,
        lines=_prepay(amount) + _item("2.00") + _tender(f"{amount}.00") + _tender("2.00"),
        gross=f"{amount}.00", net=f"{int(amount) + 2}.00", tax="0", suspended=True,
    )
    how = rng.choice(["pumped", "pumped", "void", "cancelled", "open"])
    if how == "open" or (how == "cancelled" and day != bd):
        return [(str(no), at, deposit, int(amount) * 100 + 200)]
    given = _tender(f"{amount}.00") + _tender("2.00")
    pumped = {"pumped": 1500, "void": 0, "cancelled": 0}[how]
    back = int(amount) - pumped // 100
    second = _event(
        "VoidEvent" if how == "void" else "SaleEvent", txn=str(no + 1),
        start=_said(then), business_date=day,
        link=None if how == "cancelled" else ("1", str(no), _said(at)),
        lines=cancel + _item("2.00") + (_fuel("15", "5.359") if pumped else "")
        + given + _tender(f"-{back}.00", change=True),
        gross="17.00", net=f"{pumped / 100 + 2:.2f}", tax="0",
    )
    return [
        (str(no), at, deposit, 0),
        (str(no + 1), then, second, 0 if how == "void" else pumped + 200),
    ]


def _uploads(rng, rung, reports):
    """The files in the order they reach the server."""
    files, left = [], list(rung)
    while left:
        take = rng.choice([1, 1, 1, 2, 4])
        some, left = left[:take], left[take:]
        text = some[0][2] if len(some) == 1 else _together(*[r[2] for r in some])
        files.append((some[-1][1], f"P{some[0][0]}.xml", text))
        if rng.random() < 0.1:
            files.append((some[-1][1], f"R{some[0][0]}.xml", some[0][2]))
    files += [(at, f"M{n}.xml", text) for n, (at, text) in enumerate(reports)]
    late = {name: rng.random() < 0.15 for _at, name, _text in files}
    return [
        (name, text) for _at, name, text in sorted(files, key=lambda f: (
            f[0] + timedelta(hours=rng.randint(1, 40) if late[f[1]] else 0), f[1],
        ))
    ]


def _books(sid):
    """Every figure the books hold, and the booked transactions."""
    def values(model):
        return sorted(
            tuple(
                (c.name, str(getattr(row, c.name))) for c in model.__table__.columns
                if c.name not in {"id", "store_id", "created_at", "updated_at"}
            )
            for row in db.session.query(model).filter_by(store_id=sid)
        )
    booked = {
        name for (name,) in db.session.query(PosTransaction.source_file)
        .filter_by(store_id=sid, unbooked=False)
    }
    return (
        values(RegisterClose), values(HourlySale), values(PosItemDaySale),
        {name: row for name, row in _rows(sid).items() if name in booked},
    )


def _upload(sid, name, text, *, listing):
    result = stage_journal_file(
        db.session, sid, filename=name, content=text.encode("ISO-8859-1"),
    )
    db.session.commit()
    book_after_upload(db.session, sid, result)
    db.session.commit()
    if listing:
        arrivals.list_arrivals(db.session, sid, result)
        db.session.commit()


def _number_added(sid):
    """Department number 77, missing until now, set up, as the page
    does it."""
    known = db.session.query(PosMerchandiseMap).filter_by(store_id=sid).first()
    db.session.add(PosMerchandiseMap(
        store_id=sid, merchandise_code="77", department_id=known.department_id,
    ))
    db.session.flush()
    book_late_after_mapping(db.session, sid)


def _long_ago():
    """The files so far settled: a late one waits no longer."""
    db.session.query(PosJournalFile).update(
        {PosJournalFile.received_at: utc_now() - timedelta(minutes=1)},
    )
    db.session.commit()


def _as_booking_writes_them(sid):
    """The days still open, booked now: every row stays as it was
    listed, but for the date of the books, which only a whole day can
    say."""
    def undated():
        def of(row):
            return {k: v for k, v in row.items() if k != "reporting_date"}
        return {
            name: (of(t), [of(i) for i in items], [of(p) for p in paid])
            for name, (t, items, paid) in _rows(sid).items()
        }
    listed = undated()
    for (day,) in db.session.query(PosTransaction.business_date).filter_by(
        store_id=sid, unbooked=True,
    ).distinct().all():
        try:
            commit_business_day(
                db.session, sid, day,
                events=staged_events_for_day(db.session, sid, day),
                created_by=None,
            )
        except PosImportError:      # nothing but a deposit replaced later
            db.session.rollback()
        db.session.commit()
    assert undated() == listed


def _page(sid, reader, start, end):
    rows, page = [], 1
    while True:
        body = reader(db.session, sid, start, end, page=page, per_page=100)
        rows += body["rows"]
        if page >= body["total_pages"]:
            return rows, body
        page += 1


@pytest.mark.parametrize("seed", _seeds())
def test_the_books_are_the_same_with_the_listing(seed):
    rng = random.Random(seed)
    rung, reports = _rung(rng)
    files = _uploads(rng, rung, reports)
    mapped_at = rng.randrange(len(files))
    quiet_at = {i for i in range(len(files)) if rng.random() < 0.5}
    arrivals._STILL_BEHIND.clear()
    with db_session():
        listing, before = _store(f"with-{seed}"), _store(f"without-{seed}")
        for sid in (listing, before):
            _map_all(sid, "10", "1024")
        db.session.commit()
        sent = set()
        for i, (name, text) in enumerate(files):
            if i == mapped_at:
                for sid in (listing, before):
                    _number_added(sid)
                db.session.commit()
            if i in quiet_at:
                _long_ago()
            for sid in (listing, before):
                _upload(sid, name, text, listing=sid == listing)
            assert _books(listing) == _books(before), (i, name)
            # Listed as it came in: each once, on its own date.
            sent |= {r for r in rung if f"<TransactionID>{r[0]}<" in text}
            rows, body = _page(
                listing, list_transactions, FIRST, FIRST + timedelta(days=DAYS + 1),
            )
            assert sorted(r["transaction_no"] for r in rows) == sorted(r[0] for r in sent)
        # What came for a day already booked is due to be booked again.
        _long_ago()
        for sid in (listing, before):
            while redate_one_old_day(db.session, sid) is not None:
                db.session.commit()
        assert _books(listing) == _books(before)
        _all, body = _page(
            listing, list_transactions, FIRST, FIRST + timedelta(days=DAYS + 1),
        )
        assert round(body["total_grand"] * 100) == sum(r[3] for r in rung)
        _as_booking_writes_them(listing)
        for n in range(DAYS + 2):
            day = FIRST + timedelta(days=n)
            own = {r[0] for r in rung if r[1].date() == day}
            rows, _body = _page(listing, list_transactions, day, day)
            assert {r["transaction_no"] for r in rows} == own
            rows, _body = _page(listing, list_transaction_lines, day, day)
            assert {r["transaction_no"] for r in rows} <= own
