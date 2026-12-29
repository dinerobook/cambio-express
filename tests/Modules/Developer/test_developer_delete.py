"""Developer tab → Files → "Delete files" (owner, 2026-12-16).

A superadmin signed in AS the store deletes the store's staged files
whose business date (or, with none, the day they were received) falls
in a range: every kind, the row and its XML. Under test:

  * only a superadmin on an impersonation token may delete; the store's
    admin and employees, and a superadmin not signed in as the store,
    are refused,
  * the preview counts the range's files by kind and names the days
    that cannot be picked (not booked yet, the open day and later),
  * a range touching such a day is refused (409) and nothing goes,
  * only this store's files of the range go; transactions and closes
    stay,
  * the platform log and the store's log record it.

Fixtures are SYNTHETIC — no store data in the repo.
"""
from datetime import date, datetime

import pytest

from api.Modules.PosImport.Services import (
    commit_business_day, stage_journal_file, staged_events_for_day,
)
from tests._app import db, db_session
from tests.conftest import login_employee, login_superadmin
from tests.Modules.Developer.test_developer_files import (
    NOT_XML, _impersonate, _mk_user, _new_store,
)
from tests.Modules.PosImport.movement_fixtures import fgm
from tests.Modules.PosImport.test_naxml import _sale
from tests.Modules.PosImport.test_prepay_and_tax import _map_all
from tests._unique import unique

PREVIEW = "/api/v2/developer/files/delete-preview"
DELETE = "/api/v2/developer/files/delete"

D1, D2, D3, D4 = "2025-03-04", "2025-03-05", "2025-03-06", "2025-03-07"


def _stage(store_id, name, content):
    result = stage_journal_file(
        db.session, store_id, filename=name,
        content=content if isinstance(content, bytes)
        else content.encode("ISO-8859-1"),
    )
    return int(result.file.id)


def _book(store_id, day):
    d = date.fromisoformat(day)
    commit_business_day(
        db.session, store_id, d,
        events=staged_events_for_day(db.session, store_id, d),
        created_by=None,
    )


@pytest.fixture
def store():
    """D1 and D2 booked (D1 also has a day report and a broken file
    received that day), D3 staged but not booked, D4 the open day."""
    from api.Modules.PosImport.Models import PosJournalFile

    sid = _new_store(f"dev-del-{unique()}")
    with db_session():
        _map_all(sid, "17")
        _stage(sid, "D1-a.xml", _sale(business_date=D1))
        _stage(sid, "D1-b.xml", _sale(business_date=D1))
        _stage(sid, "FGM-D1.xml", fgm(business_date=D1))
        broken = _stage(sid, "BROKEN-D1.xml", NOT_XML)
        db.session.get(PosJournalFile, broken).received_at = datetime(
            2025, 3, 4, 15, 0,
        )
        _stage(sid, "D2-a.xml", _sale(business_date=D2))
        _stage(sid, "D3-a.xml", _sale(business_date=D3))
        _stage(sid, "D4-a.xml", _sale(business_date=D4))
        _book(sid, D1)
        _book(sid, D2)
        db.session.commit()
    return sid


def _files(store_id):
    from api.Modules.PosImport.Models import PosJournalFile
    with db_session():
        return sorted(
            f.filename for f in db.session.query(PosJournalFile)
            .filter_by(store_id=store_id)
        )


# ── Who may ────────────────────────────────────────────────


def test_the_store_admin_is_refused(client, store):
    _, username = _mk_user(store, role="admin")
    token = login_employee(client, store, username, "targetpass123!")
    h = {"Authorization": f"Bearer {token}"}
    assert client.get(PREVIEW, headers=h).status_code == 403
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D1})
    assert resp.status_code == 403
    assert len(_files(store)) == 7


def test_an_employee_is_refused(client, store):
    _, username = _mk_user(store, role="employee")
    token = login_employee(client, store, username, "targetpass123!")
    h = {"Authorization": f"Bearer {token}"}
    assert client.get(PREVIEW, headers=h).status_code == 403
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D1})
    assert resp.status_code == 403
    assert len(_files(store)) == 7


def test_a_superadmin_not_signed_in_as_the_store_is_refused(client, store):
    h = {"Authorization": f"Bearer {login_superadmin(client)}"}
    assert client.get(PREVIEW, headers=h).status_code == 403
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D1})
    assert resp.status_code == 403
    assert len(_files(store)) == 7


def test_a_stranger_is_refused(client):
    assert client.get(PREVIEW).status_code == 401
    assert client.post(DELETE, json={"start": D1, "end": D1}).status_code == 401


# ── The preview ────────────────────────────────────────────


def test_the_preview_counts_by_kind_and_names_the_locked_days(client, store):
    h = _impersonate(client, store)
    body = client.get(PREVIEW, headers=h).json()
    assert body["can_delete"] is True
    assert body["open_day"] == D4
    assert body["unbooked_dates"] == [D3]
    assert (body["start"], body["total"], body["blocked_dates"]) == ("", 0, [])

    resp = client.get(PREVIEW, headers=h, query_string={"start": D1, "end": D2})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["journal"], body["reports"], body["failed"], body["total"]) == (
        3, 1, 1, 5,
    )
    assert body["blocked_dates"] == []

    body = client.get(
        PREVIEW, headers=h, query_string={"start": D2, "end": "2025-03-20"},
    ).json()
    # D3 is not booked; D4 stands for the open day and every later one.
    assert body["blocked_dates"] == [D3, D4]


def test_a_pdf_day_report_goes_with_the_day_reports(client, store):
    from api.Modules.PosImport.Models import PosJournalFile

    with db_session():
        printed = _stage(store, "StoreClose20250304230614.pdf", b"%PDF-1.4\n")
        db.session.get(PosJournalFile, printed).received_at = datetime(
            2025, 3, 4, 23, 10,
        )
        db.session.commit()
    h = _impersonate(client, store)
    body = client.get(PREVIEW, headers=h, query_string={"start": D1, "end": D1}).json()
    assert (body["journal"], body["reports"], body["failed"], body["total"]) == (
        2, 2, 1, 5,
    )
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D1})
    assert resp.json()["deleted"] == 5
    assert _files(store) == ["D2-a.xml", "D3-a.xml", "D4-a.xml"]


def test_the_preview_refuses_a_backwards_range(client, store):
    h = _impersonate(client, store)
    resp = client.get(PREVIEW, headers=h, query_string={"start": D2, "end": D1})
    assert resp.status_code == 422


# ── Deleting ───────────────────────────────────────────────


@pytest.mark.parametrize("start,end", [(D3, D3), (D2, D3), (D4, D4), (D1, D4)])
def test_a_range_touching_a_day_not_booked_is_refused(client, store, start, end):
    h = _impersonate(client, store)
    resp = client.post(DELETE, headers=h, json={"start": start, "end": end})
    assert resp.status_code == 409
    assert "not booked yet" in resp.json()["detail"]
    assert len(_files(store)) == 7


def test_deletes_only_this_stores_files_of_the_range(client, store):
    from api.Modules.DayClose.Models import RegisterClose
    from api.Modules.PosImport.Models import PosTransaction

    other = _new_store(f"dev-del-other-{unique()}")
    with db_session():
        _stage(other, "OTHER-D1.xml", _sale(business_date=D1))
        db.session.commit()
    with db_session():
        txns_before = db.session.query(PosTransaction).filter_by(
            store_id=store,
        ).count()
        closes_before = db.session.query(RegisterClose).filter_by(
            store_id=store,
        ).count()
    assert txns_before == 3 and closes_before > 0

    h = _impersonate(client, store)
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D1})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "start": D1, "end": D1, "deleted": 4,
        "journal": 2, "reports": 1, "failed": 1,
    }
    assert _files(store) == ["D2-a.xml", "D3-a.xml", "D4-a.xml"]
    assert _files(other) == ["OTHER-D1.xml"]
    # Booked data stays as it was.
    with db_session():
        assert db.session.query(PosTransaction).filter_by(
            store_id=store,
        ).count() == txns_before
        assert db.session.query(RegisterClose).filter_by(
            store_id=store,
        ).count() == closes_before


def test_the_delete_is_audited_in_both_logs(client, store):
    from api.Modules.Audit.Models import OperatorAuditLog, SuperadminAuditLog

    h = _impersonate(client, store)
    resp = client.post(DELETE, headers=h, json={"start": D1, "end": D2})
    assert resp.status_code == 200, resp.text
    with db_session():
        row = (
            db.session.query(OperatorAuditLog)
            .filter_by(store_id=store, action="delete_register_files")
            .one()
        )
        assert row.target_id == f"{D1}..{D2}"
        assert "5 register file(s)" in row.summary
        assert "(via superadmin" in row.user_name
        platform = (
            db.session.query(SuperadminAuditLog)
            .filter_by(action="delete_register_files", target_id=str(store))
            .one()
        )
        assert f"{D1} to {D2}" in platform.details


def test_an_empty_range_deletes_nothing_and_logs_nothing(client, store):
    from api.Modules.Audit.Models import OperatorAuditLog

    h = _impersonate(client, store)
    resp = client.post(
        DELETE, headers=h, json={"start": "2024-01-01", "end": "2024-01-31"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["deleted"] == 0
    assert len(_files(store)) == 7
    with db_session():
        assert db.session.query(OperatorAuditLog).filter_by(
            store_id=store, action="delete_register_files",
        ).count() == 0


@pytest.mark.parametrize("body", [
    {"start": D2, "end": D1},
    {"start": "yesterday!", "end": D1},
    {"start": D1},
])
def test_a_bad_range_is_refused(client, store, body):
    h = _impersonate(client, store)
    assert client.post(DELETE, headers=h, json=body).status_code == 422
    assert len(_files(store)) == 7
