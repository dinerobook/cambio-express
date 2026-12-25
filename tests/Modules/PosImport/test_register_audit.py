"""Register files: the faults the retail audit of 2026-12-23 found, each
as a store would meet it."""
from __future__ import annotations

import re
from datetime import date

from api.Modules.DayClose.Models import Department, RegisterClose
from tests._app import db, db_session
from tests.Modules.Developer.test_developer_files import _impersonate
from tests.Modules.PosImport.test_agent import _admin, _agent_upload, _issue_key
from tests.Modules.PosImport.test_combined_and_repeats import _wrap
from tests.Modules.PosImport.test_ingest import _map_codes, _mk_department
from tests.Modules.PosImport.test_late_files import _gross, _quiet, _transactions
from tests.Modules.PosImport.test_naxml import _sale
from tests.Modules.PosImport.test_prepay_and_tax import (
    DAY, DAY2, _close, _cross_day_completion, _cross_day_deposit,
)
from tests.Modules.PosImport.test_reporting_date import _closes, _report, _sale_at

D1, D2, D3 = "2025-02-03", "2025-02-04", "2025-02-05"


def _setup(client, sid, codes=("17",)):
    h = _admin(client, sid)
    key = _issue_key(client, h)["key"]
    dept = _mk_department(client, h, "Misc")
    _map_codes(client, h, {c: dept["id"] for c in codes})
    return h, key, dept


def _ticket(day, amount, **kw):
    return _sale(
        business_date=day, amount=amount, tax_collected="0",
        tendered=amount, change="0", **kw,
    )


def _event(xml):
    return re.search(r"<SaleEvent>.*</SaleEvent>", xml, re.S).group(0)


def _night_day(client, key, bd, shown):
    """A store that closes at 11:50 PM: the day's books are the next
    date's."""
    _agent_upload(client, key, f"{bd}-a.xml", _sale_at(f"{shown} 10:00:00", bd))
    _agent_upload(
        client, key, f"MCM-{bd}.xml",
        _report(bd, f"{bd} 23:50:00", f"{shown} 23:50:00"),
    )


def test_a_cut_off_file_is_replaced_by_the_whole_one(client, test_store_id):
    h, key, _d = _setup(client, test_store_id)
    good = _ticket(D1, "100.00")
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    half = _agent_upload(client, key, "D1-2.xml", good[:len(good) // 2]).json()
    assert half["parse_error"]
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 2.99
    # The same broken copy again changes nothing.
    again = _agent_upload(client, key, "D1-2.xml", good[:len(good) // 2]).json()
    assert again["duplicate"] is True
    whole = _agent_upload(client, key, "D1-2.xml", good).json()
    assert (whole["staged"], whole["parse_error"]) == (True, "")
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-2.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 102.99
    # A good copy is never replaced.
    assert _agent_upload(client, key, "D1-2.xml", _ticket(D1, "5.00")).json()["duplicate"]


def test_one_bad_event_does_not_lose_the_others(client, test_store_id):
    _h, key, _d = _setup(client, test_store_id)
    events = [
        _event(_sale(business_date=D1, event_dt=f"{D1}T10:0{i}:00"))
        for i in range(4)
    ]
    bad = [*events]
    bad[1] = bad[1].replace(
        "<SalesQuantity>1</SalesQuantity>", "<SalesQuantity>x</SalesQuantity>",
    )
    body = _agent_upload(
        client, key, "CPJR1.xml", _wrap(*bad).decode("ISO-8859-1"),
    ).json()
    assert body["parse_error"].startswith("1 of 4 events not read")
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    assert _transactions(test_store_id, D1) == [
        "CPJR1.xml", "CPJR1.xml#3", "CPJR1.xml#4",
    ]
    # The whole file comes: only what was missing is new.
    _agent_upload(client, key, "CPJR1.xml", _wrap(*events).decode("ISO-8859-1"))
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-2.xml", _sale(business_date=D2))
    assert _transactions(test_store_id, D1) == [
        "CPJR1.xml", "CPJR1.xml#2", "CPJR1.xml#3", "CPJR1.xml#4",
    ]


def test_a_late_file_waits_for_its_number(client, test_store_id):
    h, key, dept = _setup(client, test_store_id)
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    _agent_upload(client, key, "D1-late.xml", _ticket(D1, "50.00", merch="55"))
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-2.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 2.99
    resp = client.put(
        f"/api/v2/dayclose/departments/{dept['id']}", headers=h,
        json={"pos_codes": ["17", "55"]},
    )
    assert resp.status_code == 200, resp.text
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-3.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 52.99


def test_a_ticket_that_lands_while_its_day_is_booked(client, test_store_id):
    from api.Modules.PosImport.Services import (
        book_after_upload, commit_business_day, stage_journal_file,
        staged_events_for_day,
    )
    h, key, _d = _setup(client, test_store_id)
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    day = date.fromisoformat(D1)
    with db_session():
        s = db.session
        stage_journal_file(
            s, test_store_id, filename="D2-1.xml",
            content=_sale(business_date=D2).encode(),
        )
        read = staged_events_for_day(s, test_store_id, day)
        late = stage_journal_file(
            s, test_store_id, filename="D1-last.xml",
            content=_ticket(D1, "80.00").encode(),
        )
        assert late.late_days == []             # not booked when it came
        commit_business_day(s, test_store_id, day, events=read, created_by=None)
        s.commit()
        book_after_upload(s, test_store_id, late)
        s.commit()
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-2.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 82.99


# ── Two uploads at once ───────────────────────────────────────
#
# Passport's files come many at a time. ``other`` is staged while the
# upload of ``first`` is booking ``day`` and has read all it needs; its
# own booking then runs after that one, as ``lock_store`` orders them.


def _at_once(monkeypatch, client, sid, key, first, other, day):
    from api.Modules.PosImport.Models import PosJournalFile
    from api.Modules.PosImport.Services import (
        book_after_upload, ingest, stage_journal_file,
    )
    real, held = ingest.rebuild_transactions, []

    def booking(s, store, d, events):
        if d == day and not held:
            held.append(stage_journal_file(
                s, sid, filename=other[0], content=other[1].encode("ISO-8859-1"),
            ))
        return real(s, store, d, events)

    monkeypatch.setattr(ingest, "rebuild_transactions", booking)
    assert _agent_upload(client, key, *first).status_code == 200
    monkeypatch.setattr(ingest, "rebuild_transactions", real)
    with db_session():
        held[0].file = db.session.query(PosJournalFile).filter_by(
            store_id=sid, filename=other[0],
        ).one()
        book_after_upload(db.session, sid, held[0])
        db.session.commit()


def test_a_prepay_completed_while_its_day_is_booked(monkeypatch, client, test_store_id):
    sid = test_store_id
    _h, key, _d = _setup(client, sid, ("10", "17", "1024"))
    _agent_upload(client, key, "P1.xml", _cross_day_deposit())
    _agent_upload(client, key, "P2.xml", _sale(business_date=str(DAY)))
    _at_once(
        monkeypatch, client, sid, key, ("P3.xml", _sale(business_date=str(DAY2))),
        ("P4.xml", _cross_day_completion()), DAY,
    )
    with db_session():
        assert _close(sid, DAY).gross_sales_cents == 299        # the deposit is gone


def test_two_late_tickets_at_once(monkeypatch, client, test_store_id):
    sid = test_store_id
    h, key, _d = _setup(client, sid)
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    _agent_upload(client, key, "D1-late1.xml", _ticket(D1, "10.00"))
    _quiet(sid)
    _at_once(
        monkeypatch, client, sid, key, ("D2-2.xml", _sale(business_date=D2)),
        ("D1-late2.xml", _ticket(D1, "80.00")), date.fromisoformat(D1),
    )
    _quiet(sid)
    _agent_upload(client, key, "D2-3.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 92.99


def test_a_day_report_that_lands_while_its_day_is_booked(monkeypatch, client, test_store_id):
    sid = test_store_id
    h, key, _d = _setup(client, sid)
    _agent_upload(client, key, "a.xml", _sale_at("2025-12-05 20:00:00", "2025-12-05"))
    _agent_upload(client, key, "b.xml", _sale_at("2025-12-05 23:00:00", "2025-12-05"))
    _at_once(
        monkeypatch, client, sid, key,
        ("c.xml", _sale_at("2025-12-06 20:00:00", "2025-12-06")),
        ("MCM-5.xml", _report("2025-12-05", "2025-12-05 19:00:00", "2025-12-06 19:00:00")),
        date(2025, 12, 5),
    )
    assert _closes(client, h, "2025-12-06") == [5.98]
    assert _closes(client, h, "2025-12-05") == []


def test_a_better_copy_with_one_bad_event_is_taken(client, test_store_id):
    _h, key, _d = _setup(client, test_store_id)
    events = [
        _event(_sale(business_date=D1, event_dt=f"{D1}T10:0{i}:00"))
        for i in range(4)
    ]
    events[1] = events[1].replace(
        "<SalesQuantity>1</SalesQuantity>", "<SalesQuantity>x</SalesQuantity>",
    )
    whole = _wrap(*events).decode("ISO-8859-1")
    _agent_upload(client, key, "CPJR1.xml", whole[:len(whole) // 2])
    assert _agent_upload(client, key, "CPJR1.xml", whole).json()["staged"] is True
    # As many readable as the one we have: no better.
    same = whole.replace(">x</SalesQuantity>", ">y</SalesQuantity>")
    assert _agent_upload(client, key, "CPJR1.xml", same).json()["duplicate"] is True
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    assert len(_transactions(test_store_id, D1)) == 3


def test_deleting_old_files_never_stops_the_next_day(client, test_store_id):
    _h, key, _d = _setup(client, test_store_id, ("17", "10", "1024"))
    _night_day(client, key, "2025-12-03", "2025-12-04")
    _night_day(client, key, "2025-12-04", "2025-12-05")
    _agent_upload(client, key, "5.xml", _sale_at("2025-12-06 10:00:00", "2025-12-05"))
    gone = client.post(
        "/api/v2/developer/files/delete", headers=_impersonate(client, test_store_id),
        json={"start": "2025-12-03", "end": "2025-12-04"},
    )
    assert gone.status_code == 200, gone.text
    _night_day(client, key, "2025-12-05", "2025-12-06")
    _night_day(client, key, "2025-12-06", "2025-12-07")
    _agent_upload(client, key, "7.xml", _sale_at("2025-12-08 10:00:00", "2025-12-07"))
    for day in ("2025-12-04", "2025-12-05", "2025-12-06"):
        assert _transactions(test_store_id, day), day


def test_the_drawer_count_stays_on_its_day(client, test_store_id):
    _h, key, _d = _setup(client, test_store_id, ("17", "10", "1024"))
    _night_day(client, key, "2025-12-04", "2025-12-05")
    _night_day(client, key, "2025-12-05", "2025-12-06")
    with db_session():
        close = db.session.query(RegisterClose).filter_by(store_id=test_store_id).one()
        close.cash_counted, close.notes = 480, "Drawer short"
        db.session.commit()
    _night_day(client, key, "2025-12-06", "2025-12-07")
    with db_session():
        rows = [
            (c.report_date.day, c.cash_counted, c.notes == "Drawer short")
            for c in db.session.query(RegisterClose).filter_by(
                store_id=test_store_id,
            ).order_by(RegisterClose.report_date)
        ]
    assert [(d, None if c is None else float(c), n) for d, c, n in rows] == [
        (5, 480.0, True), (6, None, False),
    ]


def test_a_combined_file_stays_until_its_last_day_is_booked(client, test_store_id):
    h, key, _d = _setup(client, test_store_id)
    both = _wrap(
        _event(_ticket(D1, "10.00", event_dt=f"{D1}T22:00:00")),
        _event(_ticket(D2, "70.00", event_dt=f"{D1}T23:00:00")),
    ).decode("ISO-8859-1")
    _agent_upload(client, key, "CPJR1.xml", both)
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2, event_dt=f"{D2}T09:00:00"))
    dh = _impersonate(client, test_store_id)

    def delete():
        return client.post(
            "/api/v2/developer/files/delete", headers=dh,
            json={"start": D1, "end": D1},
        ).json()["deleted"]

    assert delete() == 0
    _agent_upload(client, key, "D3-1.xml", _sale(business_date=D3, event_dt=f"{D3}T09:00:00"))
    assert _gross(client, h, D2) == 72.99
    assert delete() == 1


def test_a_training_ticket_is_no_sale(client, test_store_id):
    h, key, _d = _setup(client, test_store_id)
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D1-2.xml", _ticket(D1, "500.00").replace(
        "<CashierID>", '<TrainingModeFlag value="yes"/><CashierID>', 1,
    ))
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 2.99
    listed = client.get(
        f"/api/v2/posimport/transactions?start={D1}&end={D1}", headers=h,
    ).json()
    # Still shown, marked.
    assert sorted(r["training_mode"] for r in listed["rows"]) == [False, True]


def test_a_stuck_old_day_never_holds_back_the_others(client, test_store_id):
    _h, key, _d = _setup(client, test_store_id)
    _agent_upload(client, key, "now.xml", _sale(business_date="2025-03-01"))
    old = [f"2025-01-{n:02d}" for n in (2, 3, 4, 5, 6)]
    for day in old:
        _agent_upload(client, key, f"{day}.xml", _sale(
            business_date=day, merch="99" if day == old[-1] else "17",
        ))
    for i in range(12):
        _quiet(test_store_id)
        _agent_upload(client, key, f"n{i}.xml", _sale(business_date="2025-03-01"))
    assert [d for d in old if not _transactions(test_store_id, d)] == [old[-1]]


def test_the_price_book_reads_booked_tickets_and_waiting_files(client, test_store_id):
    from api.Modules.PosImport.Services import harvest_price_book
    _h, key, _d = _setup(client, test_store_id)
    _agent_upload(client, key, "D1-1.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D2-1.xml", _sale(business_date=D2))
    with db_session():
        items = harvest_price_book(db.session, test_store_id)
        assert [(i.last_seen.isoformat(), i.seen_count) for i in items] == [(D2, 2)]
        assert db.session.query(Department).count() >= 1
