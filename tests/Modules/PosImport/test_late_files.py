"""A register file that arrives after its business day was booked
re-books that day (owner, 2026-12-16).

The day is marked when the late file is staged (``mark_late_day``)
and booked again by ``redate_one_old_day`` on a later upload, once
none of its files arrived for ``LATE_FILE_QUIET`` — the same path as a
prepay completed late or a day report arriving. Under test:

  * three late files: after the next upload the day's closes and
    transactions hold them, each counted once,
  * a burst of late files is ONE re-book, not one per file,
  * a re-sent file (same name) changes nothing,
  * the open (newest) day is never "late", even once booked.

Fixtures are SYNTHETIC — no store data in the repo.
"""
from datetime import date, timedelta

from api.Core.Clock import utc_now
from api.Modules.PosImport.Services.agent import LATE_FILES_WHY
from tests._app import db, db_session
from tests.Modules.PosImport.test_agent import (
    _admin, _agent_upload, _issue_key,
)
from tests.Modules.PosImport.test_ingest import (
    _book, _map_codes, _mk_department,
)
from tests.Modules.PosImport.test_naxml import _sale

D1 = "2025-02-03"
D2 = "2025-02-04"


def _setup(client, store_id):
    h = _admin(client, store_id)
    key = _issue_key(client, h)["key"]
    dept = _mk_department(client, h, "Misc late")
    _map_codes(client, h, {"17": dept["id"]})
    return h, key


def _gross(client, h, day):
    closes = client.get(f"/api/v2/dayclose/day/{day}", headers=h).json()["closes"]
    return round(sum(c["gross_sales"] for c in closes), 2)


def _transactions(store_id, day):
    """The day's BOOKED transactions; one that only came in is listed
    already (test_arrivals.py) and is in no day's books."""
    from api.Modules.PosImport.Models import PosTransaction
    with db_session():
        return sorted(
            t.source_file for t in db.session.query(PosTransaction)
            .filter_by(
                store_id=store_id, business_date=date.fromisoformat(day),
                unbooked=False,
            )
        )


def _late_rebooks(store_id, day):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return (
            db.session.query(OperatorAuditLog)
            .filter_by(
                store_id=store_id, target_id=day,
                action="commit_pos_import_auto",
            )
            .filter(OperatorAuditLog.summary.contains(LATE_FILES_WHY))
            .count()
        )


def _quiet(store_id):
    """Let the files settle: as if they arrived a while ago."""
    from api.Modules.PosImport.Models import PosJournalFile
    with db_session():
        db.session.query(PosJournalFile).filter_by(store_id=store_id).update(
            {PosJournalFile.received_at: utc_now() - timedelta(seconds=30)},
        )
        db.session.commit()


def _booked_day_one(client, store_id):
    """D1 booked by the day roll with two sales; D2 is the open day."""
    h, key = _setup(client, store_id)
    _agent_upload(client, key, "D1-001.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D1-002.xml", _sale(business_date=D1))
    _agent_upload(client, key, "D2-001.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 5.98
    assert _transactions(store_id, D1) == ["D1-001.xml", "D1-002.xml"]
    return h, key


def test_late_files_rebook_their_day_once_on_a_later_upload(
    client, test_store_id,
):
    h, key = _booked_day_one(client, test_store_id)
    for i, amount in enumerate(("1.00", "2.00", "3.00")):
        resp = _agent_upload(client, key, f"D1-LATE-{i}.xml", _sale(
            business_date=D1, amount=amount, tax_collected="0",
            tendered=amount, change="0",
        ))
        assert resp.status_code == 200, resp.text
        assert resp.json()["staged"] is True
    # The burst is still arriving: nothing re-booked yet.
    assert _gross(client, h, D1) == 5.98
    assert _late_rebooks(test_store_id, D1) == 0

    _quiet(test_store_id)
    _agent_upload(client, key, "D2-002.xml", _sale(business_date=D2))
    # One re-book took all three in, each counted once.
    assert _gross(client, h, D1) == 5.98 + 6.00
    assert _transactions(test_store_id, D1) == [
        "D1-001.xml", "D1-002.xml",
        "D1-LATE-0.xml", "D1-LATE-1.xml", "D1-LATE-2.xml",
    ]
    assert _late_rebooks(test_store_id, D1) == 1

    # Later uploads leave the day alone: it was booked once.
    _agent_upload(client, key, "D2-003.xml", _sale(business_date=D2))
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-004.xml", _sale(business_date=D2))
    assert _late_rebooks(test_store_id, D1) == 1
    assert _gross(client, h, D1) == 11.98


def test_a_resent_file_changes_nothing(client, test_store_id):
    from api.Modules.PosImport.Models import PosTransaction

    h, key = _booked_day_one(client, test_store_id)
    body = _agent_upload(
        client, key, "D1-002.xml", _sale(business_date=D1),
    ).json()
    assert body["duplicate"] is True
    with db_session():
        assert db.session.query(PosTransaction).filter_by(
            store_id=test_store_id, dated_by_period=False,
        ).count() == 0
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-002.xml", _sale(business_date=D2))
    assert _late_rebooks(test_store_id, D1) == 0
    assert _gross(client, h, D1) == 5.98
    assert _transactions(test_store_id, D1) == ["D1-001.xml", "D1-002.xml"]


def test_the_open_day_is_never_late(client, test_store_id):
    from api.Modules.PosImport.Models import PosTransaction

    h, key = _booked_day_one(client, test_store_id)
    # Even booked (by hand here), the newest day's own files are not
    # late: the day is still open.
    _book(test_store_id, D2)
    resp = _agent_upload(client, key, "D2-002.xml", _sale(business_date=D2))
    assert resp.status_code == 200, resp.text
    with db_session():
        assert db.session.query(PosTransaction).filter_by(
            store_id=test_store_id, dated_by_period=False,
        ).count() == 0
    _quiet(test_store_id)
    _agent_upload(client, key, "D2-003.xml", _sale(business_date=D2))
    assert _late_rebooks(test_store_id, D2) == 0
    assert _transactions(test_store_id, D2) == ["D2-001.xml"]


def test_staging_reports_the_late_day():
    from api.Modules.PosImport.Services import (
        commit_business_day, stage_journal_file, staged_events_for_day,
    )
    from tests.Modules.PosImport.test_prepay_and_tax import _map_all, _store

    with db_session():
        sid = _store("late-file-service")
        _map_all(sid, "17")

        def stage(name, day):
            return stage_journal_file(
                db.session, sid, filename=name,
                content=_sale(business_date=day).encode("ISO-8859-1"),
            )

        assert stage("S-1.xml", D1).late_days == []   # not booked yet
        stage("S-2.xml", D2)
        d1 = date.fromisoformat(D1)
        commit_business_day(
            db.session, sid, d1,
            events=staged_events_for_day(db.session, sid, d1),
            created_by=None,
        )
        assert stage("S-3.xml", D1).late_days == [d1]
        assert stage("S-4.xml", D2).late_days == []    # the open day
        db.session.rollback()


def test_days_older_than_the_auto_book_window_are_booked_one_per_upload(
    client, test_store_id,
):
    """A fresh computer sends a backlog: days older than auto-commit's
    3-day look-back were booked from the import page's "Book day"
    button, now gone. Each upload books one such day, newest first, so
    nothing the register sent stays unbooked (owner, 2026-12-16)."""
    from api.Modules.PosImport.Models import PosJournalFile
    h, key = _setup(client, test_store_id)
    # The newest day first, then the backlog behind it (outside the
    # 3-day window, so auto-commit never books it).
    _agent_upload(client, key, "NEW-0.xml", _sale(business_date="2025-02-01"))
    for i, day in enumerate(["2025-01-01", "2025-01-02"]):
        _agent_upload(client, key, f"OLD-{i}.xml", _sale(business_date=day))
    assert _transactions(test_store_id, "2025-01-02") == []
    with db_session():
        # Not "just arrived": the quiet wait must not hold them back.
        db.session.query(PosJournalFile).filter_by(store_id=test_store_id).update(
            {PosJournalFile.received_at: utc_now() - timedelta(minutes=5)},
        )
        db.session.commit()
    _agent_upload(client, key, "NEW-1.xml", _sale(business_date="2025-02-02"))
    assert _transactions(test_store_id, "2025-01-02") == ["OLD-1.xml"]
    assert _transactions(test_store_id, "2025-01-01") == []
    with db_session():
        db.session.query(PosJournalFile).filter_by(store_id=test_store_id).update(
            {PosJournalFile.received_at: utc_now() - timedelta(minutes=5)},
        )
        db.session.commit()
    _agent_upload(client, key, "NEW-2.xml", _sale(business_date="2025-02-02"))
    assert _transactions(test_store_id, "2025-01-01") == ["OLD-0.xml"]


def test_a_day_with_an_unmapped_number_is_read_again_only_once_it_is_mapped(
    client, test_store_id, monkeypatch,
):
    from api.Modules.PosImport.Services import agent, ingest
    h = _admin(client, test_store_id)
    key = _issue_key(client, h)["key"]
    tried = []
    real = ingest.commit_business_day
    monkeypatch.setattr(ingest, "commit_business_day", lambda db_, sid, day, **kw: (
        tried.append(day), real(db_, sid, day, **kw))[1])
    _agent_upload(client, key, "D1-001.xml", _sale(business_date=D1))
    for i in range(3):
        _agent_upload(client, key, f"D2-00{i}.xml", _sale(business_date=D2))
    first = date.fromisoformat(D1)
    assert tried == [first]
    assert agent._REFUSED[test_store_id, first] == {"17"}

    dept = _mk_department(client, h, "Misc mapped")
    _map_codes(client, h, {"17": dept["id"]})
    _agent_upload(client, key, "D2-009.xml", _sale(business_date=D2))
    assert _gross(client, h, D1) == 2.99
    assert (test_store_id, first) not in agent._REFUSED
