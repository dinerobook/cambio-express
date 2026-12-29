"""One date for a register day (owner, 2026-12-16: "ek din ki ek date").

A register day is shown on ONE date everywhere: its day close's
majority date, the date the Daily book and the Fuel book already use.
Every transaction of that day takes the same date, so Retail →
Transactions, the Dashboard's register closes and hourly chart, and
Store reports → Item movement show the day where the Daily book does.
Passport's BusinessDate stays on each transaction as its booking link.

The cases are the real ones the sample stores carry: a day that opens
just before midnight (Store B), a day close report that arrives after
the day was booked, a skipped close (two periods under one
BusinessDate), an early close (two BusinessDates on one date), a
store that sends no day close report, and days booked before this
change.
"""
from datetime import date, datetime

from api.Modules.PosImport.Services.reporting_date import (
    Period, date_for, majority_date, provisional_date,
)
from tests.Modules.PosImport.movement_fixtures import mcm
from tests.Modules.PosImport.test_agent import (
    _admin, _agent_upload, _issue_key,
)
from tests.Modules.PosImport.test_hourly import _buckets, _passport
from tests.Modules.PosImport.test_ingest import (
    _book, _map_codes, _mk_department,
)
from tests._app import db, db_session


def _setup(client, test_store_id):
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]
    dept = _mk_department(client, h, "Misc RD")
    # 17 = the sales' code; 10 / 1024 = the codes the MCM fixture
    # reports (mapping them keeps the missing-department bell quiet).
    _map_codes(client, h, {"17": dept["id"], "10": dept["id"], "1024": dept["id"]})
    return h, key


def _sale_at(at, business_date, amount="2.99"):
    return _passport(
        at, end=at, receipt=at, business_date=business_date,
        period=f"{business_date} 00:00:00", amount=amount,
        tendered="100.00",
        change=f"-{100 - float(amount) - 0.25:.2f}",
    )


def _report(business_date, begin, end):
    b_day, b_clock = begin.split(" ")
    e_day, e_clock = end.split(" ")
    return mcm(
        business_date=business_date, begin_date=b_day, begin_time=b_clock,
        end_date=e_day, end_time=e_clock,
    )


def _closes(client, h, day):
    body = client.get(f"/api/v2/dayclose/day/{day}", headers=h).json()
    return [round(c["gross_sales"], 2) for c in body["closes"]]


def _transactions(client, h, day):
    body = client.get(
        f"/api/v2/posimport/transactions?start={day}&end={day}", headers=h,
    ).json()
    return body["rows"]


def _items(client, h, day):
    body = client.get(
        f"/api/v2/posimport/item-movement?start={day}&end={day}", headers=h,
    ).json()
    return body["total"]


def _commit(store_id, day):
    """Book business day ``day`` from its staged files, the path the
    day roll takes (``commit_business_day``)."""
    return _book(store_id, day)


# ── The rules, on their own ─────────────────────────────────


def test_majority_date_and_tie():
    # Store B: 5 Dec 23:50 → 6 Dec 23:50 is almost all 6 Dec.
    assert majority_date(
        date(2025, 12, 5), datetime(2025, 12, 5, 23, 50),
        datetime(2025, 12, 6, 23, 50),
    ) == date(2025, 12, 6)
    # A 6 AM store: 6:00 → 6:00 next day is its own day.
    assert majority_date(
        date(2025, 12, 5), datetime(2025, 12, 5, 6), datetime(2025, 12, 6, 6),
    ) == date(2025, 12, 5)
    # Exactly half and half goes to the later day.
    assert majority_date(
        date(2025, 12, 5), datetime(2025, 12, 5, 12), datetime(2025, 12, 6, 12),
    ) == date(2025, 12, 6)


def test_open_day_is_estimated_from_the_previous_close():
    prev = Period(
        business_date=date(2025, 12, 4),
        begin=datetime(2025, 12, 4, 23, 50), end=datetime(2025, 12, 5, 23, 50),
        book_date=date(2025, 12, 5),
    )
    # 5 Dec is still open: it began when 4 Dec closed, and runs about
    # as long, so it will be 6 Dec — Today's sales is right all day.
    guess = provisional_date(date(2025, 12, 5), [prev], [])
    assert guess == date(2025, 12, 6)
    assert date_for(
        date(2025, 12, 5), datetime(2025, 12, 5, 23, 55), [prev], guess,
    ) == date(2025, 12, 6)
    # No close report ever: the span of the day's own sales decides.
    assert provisional_date(date(2025, 12, 5), [], [
        datetime(2025, 12, 5, 23, 55), datetime(2025, 12, 6, 20, 0),
    ]) == date(2025, 12, 6)
    # Nothing to go by: the business date.
    assert provisional_date(date(2025, 12, 5), [], []) == date(2025, 12, 5)


# ── Booked days, end to end ─────────────────────────────────


def test_store_b_day_shows_on_its_majority_date_everywhere(
    client, test_store_id,
):
    """The prompt's example: 5 Dec 23:50 → 6 Dec 23:50, with a $10
    sale at 5 Dec 23:55. Daily book, the register close and item
    movement all show the day on 6 Dec, and 5 Dec gets nothing from it.
    Transactions alone lists each sale under its own date (owner,
    2026-12-28)."""
    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "MCM-5.xml", _report(
        "2025-12-05", "2025-12-05 23:50:00", "2025-12-06 23:50:00",
    ))
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2025-12-05 23:55:00", "2025-12-05", amount="10.00",
    ))
    _agent_upload(client, key, "PJR-b.xml", _sale_at(
        "2025-12-06 14:15:00", "2025-12-05",
    ))
    _agent_upload(client, key, "PJR-b2.xml", _sale_at(
        "2025-12-06 23:30:00", "2025-12-05", amount="5.00",
    ))
    # The next register day starts: 5 Dec is booked.
    _agent_upload(client, key, "PJR-c.xml", _sale_at(
        "2025-12-06 23:55:00", "2025-12-06",
    ))

    assert _closes(client, h, "2025-12-06") == [17.99]
    assert _closes(client, h, "2025-12-05") == []
    of_the_day = [
        r for d in ("2025-12-05", "2025-12-06")
        for r in _transactions(client, h, d) if r["business_date"] == "2025-12-05"
    ]
    assert len(of_the_day) == 3
    assert {r["reporting_date"] for r in of_the_day} == {"2025-12-06"}
    assert [r["ended_at"][:16] for r in _transactions(client, h, "2025-12-05")] == [
        "2025-12-05T23:55",
    ]
    assert [r["ended_at"][:16] for r in _transactions(client, h, "2025-12-06")] == [
        "2025-12-06T23:55", "2025-12-06T23:30", "2025-12-06T14:15",
    ]
    assert _items(client, h, "2025-12-06") == 1
    assert _items(client, h, "2025-12-05") == 0
    # The chart runs in time order: 11 PM on 5 Dec is slot -1, 11 PM on
    # 6 Dec is slot 23 — two nights, never added together (owner,
    # 2026-12-16), and the bars add up to the day's sales.
    assert _buckets(test_store_id, "2025-12-06") == {-1: 1000, 14: 299, 23: 500}

    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    body = client.get("/api/v2/dashboard/summary", headers=h).json()
    hourly = body["sales"]["hourly"]
    # The live 6 Dec register day (its first sale at 23:55) is "current",
    # on 7 Dec; the booked one is "previous", on 6 Dec.
    assert hourly["current_date"] == "2025-12-07"
    assert hourly["previous_date"] == "2025-12-06"
    assert hourly["slots"][0] == -1 and hourly["slots"][-1] == 23
    assert hourly["slots"] == sorted(hourly["slots"])
    by_slot = dict(zip(hourly["slots"], hourly["previous"]))
    assert by_slot[-1] == 10.0 and by_slot[23] == 5.0
    assert hourly["previous_total"] == 17.99


def test_close_report_after_booking_moves_the_day(client, test_store_id):
    """Normal order at a store: the next day's first sale books the
    day, its close report lands a moment later. The report re-dates
    the booked day, and a drawer count typed on it goes with it."""
    from api.Modules.DayClose.Models import RegisterClose
    from api.Modules.PosImport.Models import PosTransaction

    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2025-12-05 20:00:00", "2025-12-05",
    ))
    _agent_upload(client, key, "PJR-b.xml", _sale_at(
        "2025-12-05 23:00:00", "2025-12-05",
    ))
    _agent_upload(client, key, "PJR-c.xml", _sale_at(
        "2025-12-06 20:00:00", "2025-12-06",
    ))
    # No report yet: both sales are on 5 Dec, so the day is guessed 5 Dec.
    assert _closes(client, h, "2025-12-05") == [5.98]
    with db_session():
        db.session.query(RegisterClose).filter_by(
            store_id=test_store_id, report_date=date(2025, 12, 5),
        ).update({RegisterClose.cash_counted_cents: 600})
        db.session.commit()

    # The close report: the day ran 5 Dec 19:00 → 6 Dec 19:00.
    _agent_upload(client, key, "MCM-5.xml", _report(
        "2025-12-05", "2025-12-05 19:00:00", "2025-12-06 19:00:00",
    ))
    assert _closes(client, h, "2025-12-05") == []
    assert _closes(client, h, "2025-12-06") == [5.98]
    with db_session():
        moved = db.session.query(RegisterClose).filter_by(
            store_id=test_store_id, report_date=date(2025, 12, 6),
        ).one()
        assert moved.cash_counted_cents == 600
        dates = {
            (t.business_date, t.reporting_date)
            for t in db.session.query(PosTransaction).filter_by(
                store_id=test_store_id, business_date=date(2025, 12, 5),
            )
        }
    assert dates == {(date(2025, 12, 5), date(2025, 12, 6))}
    # The same report again (re-sent) changes nothing.
    _agent_upload(client, key, "MCM-5-again.xml", _report(
        "2025-12-05", "2025-12-05 19:00:00", "2025-12-06 19:00:00",
    ))
    assert _closes(client, h, "2025-12-06") == [5.98]


def test_skipped_close_splits_one_business_date(client, test_store_id):
    """Store B, 31 May 2025: two periods under one BusinessDate. Each
    transaction goes to the period that holds its time."""
    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "MCM-p1.xml", _report(
        "2025-05-31", "2025-05-31 00:00:13", "2025-05-31 23:54:15",
    ))
    _agent_upload(client, key, "MCM-p2.xml", _report(
        "2025-05-31", "2025-05-31 23:54:15", "2025-06-01 23:50:00",
    ))
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2025-05-31 10:00:00", "2025-05-31",
    ))
    _agent_upload(client, key, "PJR-b.xml", _sale_at(
        "2025-06-01 10:00:00", "2025-05-31", amount="5.00",
    ))
    _commit(test_store_id, "2025-05-31")
    assert _closes(client, h, "2025-05-31") == [2.99]
    assert _closes(client, h, "2025-06-01") == [5.0]
    assert [r["reporting_date"] for r in _transactions(client, h, "2025-06-01")] == [
        "2025-06-01",
    ]


def test_early_close_puts_two_business_dates_on_one_date(
    client, test_store_id,
):
    """An early close: BusinessDate 23 Jan runs to 24 Jan 17:00 and
    BusinessDate 24 Jan only to 23:00 — both are 24 Jan. One close per
    register holds both, and booking either day again keeps both."""
    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "MCM-23.xml", _report(
        "2026-01-23", "2026-01-23 23:50:00", "2026-01-24 17:00:00",
    ))
    _agent_upload(client, key, "MCM-24.xml", _report(
        "2026-01-24", "2026-01-24 17:00:00", "2026-01-24 23:00:00",
    ))
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2026-01-24 10:00:00", "2026-01-23",
    ))
    _agent_upload(client, key, "PJR-b.xml", _sale_at(
        "2026-01-24 20:00:00", "2026-01-24", amount="5.00",
    ))
    _commit(test_store_id, "2026-01-23")
    _commit(test_store_id, "2026-01-24")
    assert _closes(client, h, "2026-01-24") == [7.99]
    assert _closes(client, h, "2026-01-23") == []
    _commit(test_store_id, "2026-01-23")
    assert _closes(client, h, "2026-01-24") == [7.99]
    assert len(_transactions(client, h, "2026-01-24")) == 2


def test_old_days_move_to_their_date_one_per_upload(client, test_store_id):
    """A day booked before reporting dates existed carries its
    BusinessDate. The next agent upload re-books it onto its date."""
    from datetime import timedelta

    from api.Core.Clock import utc_now
    from api.Modules.PosImport.Models import PosJournalFile, PosTransaction
    from api.Modules.PosImport.Services import stage_journal_file

    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2025-12-05 20:00:00", "2025-12-05",
    ))
    _commit(test_store_id, "2025-12-05")
    assert _closes(client, h, "2025-12-05") == [2.99]
    with db_session():
        # As the migration leaves an old day: not dated by its period.
        db.session.query(PosTransaction).filter_by(
            store_id=test_store_id,
        ).update({PosTransaction.dated_by_period: False})
        # Its close report, stored without the agent's re-booking.
        stage_journal_file(
            db.session, test_store_id, filename="MCM-5.xml",
            content=_report(
                "2025-12-05", "2025-12-05 19:00:00", "2025-12-06 19:00:00",
            ).encode(),
        )
        # An old day's files are old: a day whose file arrived in the
        # last seconds waits (``LATE_FILE_QUIET``).
        db.session.query(PosJournalFile).filter_by(
            store_id=test_store_id,
        ).update({PosJournalFile.received_at: utc_now() - timedelta(minutes=5)})
        db.session.commit()
    assert _closes(client, h, "2025-12-05") == [2.99]

    _agent_upload(client, key, "PJR-z.xml", _sale_at(
        "2025-12-07 09:00:00", "2025-12-07",
    ))
    assert _closes(client, h, "2025-12-05") == []
    assert _closes(client, h, "2025-12-06") == [2.99]
    with db_session():
        left = db.session.query(PosTransaction).filter_by(
            store_id=test_store_id, dated_by_period=False,
        ).count()
    assert left == 0


def test_daily_book_reads_the_same_date(client, test_store_id):
    """The day close report itself sits on 6 Dec too (book_date), so
    the Daily book has one date for the report and the transactions."""
    from api.Modules.PosImport.Models import PosMerchandiseCodeMovement

    h, key = _setup(client, test_store_id)
    _agent_upload(client, key, "MCM-5.xml", _report(
        "2025-12-05", "2025-12-05 23:50:00", "2025-12-06 23:50:00",
    ))
    _agent_upload(client, key, "PJR-a.xml", _sale_at(
        "2025-12-05 23:55:00", "2025-12-05",
    ))
    _commit(test_store_id, "2025-12-05")
    with db_session():
        book_dates = {
            r.book_date for r in db.session.query(PosMerchandiseCodeMovement)
            .filter_by(store_id=test_store_id)
        }
    assert book_dates == {date(2025, 12, 6)}
    assert [r["reporting_date"] for r in _transactions(client, h, "2025-12-05")] == [
        "2025-12-06",
    ]
