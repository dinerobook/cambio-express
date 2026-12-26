"""Developer → Files, the BOInBox tab: what a back office wrote for the
store's Passport, for a superadmin signed in AS the store. Same gate as
the BOOutBox tab. Fixtures are SYNTHETIC."""
from datetime import datetime

import pytest

from api.Modules.PosImport.Services.boinbox import stage_boinbox_file
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee, login_superadmin
from tests.Modules.Developer.test_developer_files import (
    _impersonate, _mk_user, _new_store, _stage,
)
from tests.Modules.PosImport.test_boinbox_upload import FUEL, ITEM, REQUEST

LIST = "/api/v2/developer/boinbox-files"


def _put(store_id, name, text, at=None):
    with db_session():
        row = stage_boinbox_file(
            db.session, store_id, filename=name, content=text.encode(),
        ).file
        if at is not None:
            row.received_at = at
        db.session.commit()
        return int(row.id)


@pytest.fixture
def files(test_store_id):
    return {
        "item": _put(test_store_id, "ITT_1.XML", ITEM, datetime(2025, 3, 4, 12)),
        "fuel": _put(test_store_id, "FGT_1.XML", FUEL, datetime(2025, 3, 5, 12)),
        "request": _put(test_store_id, "DATA1.xml", REQUEST, datetime(2025, 3, 6, 3)),
    }


def _names(client, h, qs=""):
    resp = client.get(LIST + qs, headers=h)
    assert resp.status_code == 200, resp.text
    return [r["filename"] for r in resp.json()["rows"]]


def test_lists_only_boinbox_files_newest_first(client, test_store_id, files):
    _stage(test_store_id, "PJR-other-folder.xml", b"x")
    h = _impersonate(client, test_store_id)
    body = client.get(LIST, headers=h).json()
    assert [r["filename"] for r in body["rows"]] == [
        "DATA1.xml", "FGT_1.XML", "ITT_1.XML"]
    assert body["rows"][2]["kind"] == "item"
    assert body["rows"][2]["size_bytes"] == len(ITEM)
    assert {k: body["summary"][k] for k in (
        "files", "item", "fuel_price", "report_request",
    )} == {"files": 3, "item": 1, "fuel_price": 1, "report_request": 1}
    assert body["summary"]["last_received_at"].startswith("2025-03-06T03")
    # And the other tab does not list these.
    out = client.get("/api/v2/developer/files", headers=h).json()
    assert [r["filename"] for r in out["rows"]] == ["PJR-other-folder.xml"]


def test_filters(client, test_store_id, files):
    h = _impersonate(client, test_store_id)
    assert _names(client, h, "?kind=fuel_price") == ["FGT_1.XML"]
    assert _names(client, h, "?q=itemmaint") == ["ITT_1.XML"]
    assert _names(client, h, "?sort=filename&direction=asc")[0] == "DATA1.xml"
    assert _names(client, h, "?page=2&per_page=2") == ["ITT_1.XML"]
    for bad in ("kind=nope", "sort=nope", "direction=nope",
                "start=2025-03-06&end=2025-03-04", "start=nope"):
        assert client.get(f"{LIST}?{bad}", headers=h).status_code == 422, bad


def test_dates_are_the_stores_own_days(client, test_store_id, files):
    """3:00 UTC on the 6th is still the 5th in Texas."""
    with db_session():
        db.session.get(Store, test_store_id).timezone = "America/Chicago"
        db.session.commit()
    h = _impersonate(client, test_store_id)
    assert _names(client, h, "?start=2025-03-05&end=2025-03-05") == [
        "DATA1.xml", "FGT_1.XML"]


def test_opens_one_file(client, test_store_id, files):
    h = _impersonate(client, test_store_id)
    one = client.get(f"{LIST}/{files['item']}", headers=h).json()
    assert one["file"]["document"] == "ItemMaintenance"
    assert one["xml"] == ITEM and one["size_bytes"] == len(ITEM)
    raw = client.get(f"{LIST}/{files['item']}/raw", headers=h)
    assert raw.headers["content-type"].startswith("text/plain")
    assert raw.content == ITEM.encode()
    saved = client.get(f"{LIST}/{files['item']}/raw?download=1", headers=h)
    assert 'filename="ITT_1.XML"' in saved.headers["content-disposition"]


def test_a_code_kept_before_it_was_known_is_not_shown(client, test_store_id):
    import gzip
    from api.Modules.PosImport.Models import PosBoInBoxFile
    old = _put(test_store_id, "EMT_1.XML", "<EmployeeMaintenance/>")
    with db_session():
        db.session.get(PosBoInBoxFile, old).content_gz = gzip.compress(
            b"<EmployeeMaintenance><SecurityCode>4321</SecurityCode>"
            b"</EmployeeMaintenance>")
        db.session.commit()
    h = _impersonate(client, test_store_id)
    for path in (f"{LIST}/{old}", f"{LIST}/{old}/raw"):
        out = client.get(path, headers=h)
        assert "<SecurityCode></SecurityCode>" in out.text
        assert "4321" not in out.text


def test_another_stores_file_is_not_found(client, test_store_id, files):
    theirs = _put(_new_store("boinbox-other"), "ITT_9.XML", ITEM)
    h = _impersonate(client, test_store_id)
    assert client.get(f"{LIST}/{theirs}", headers=h).status_code == 404
    assert client.get(f"{LIST}/{theirs}/raw", headers=h).status_code == 404
    assert "ITT_9.XML" not in _names(client, h)


def test_only_a_superadmin_inside_the_store(client, test_store_id, files):
    paths = [LIST, f"{LIST}/{files['item']}", f"{LIST}/{files['item']}/raw"]
    _, employee = _mk_user(test_store_id, role="employee")
    tokens = [
        login_admin(client, test_store_id),
        login_employee(client, test_store_id, employee, "targetpass123!"),
        login_superadmin(client),
    ]
    for token in tokens:
        for path in paths:
            resp = client.get(path, headers={"Authorization": f"Bearer {token}"})
            assert resp.status_code == 403, path
