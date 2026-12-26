"""The files of Passport's BOInBox folder (owner, 2026-12-25): sent by
DineroBook Processor to a route of their own, kept to be looked at,
and never part of the books.

Fixtures are SYNTHETIC, in the shapes a back office really writes.
"""
import base64

import pytest

from api.Core.Clock import utc_now
from api.Modules.PosImport.Models import (
    PosAgentCredential, PosBoInBoxFile, PosJournalFile, PosTransaction,
)
from api.Modules.PosImport.Services.boinbox import describe
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session
from tests.Modules.PosImport.test_agent import _admin, _agent_upload, _issue_key
from tests.Modules.PosImport.test_naxml import _sale
from tests.conftest import _starlette_client

URL = "/api/v2/posimport/agent/upload-boinbox"

# No XML declaration and no wrapper, as the real ones.
ITEM = (
    '<ItemMaintenance>\r\n<TableAction type="update"></TableAction>\r\n'
    "<ITTDetail><ItemCode><POSCode>012345678905</POSCode></ItemCode>"
    "<ITTData><RegularSellPrice>2.69</RegularSellPrice></ITTData>"
    "</ITTDetail>\r\n</ItemMaintenance>"
)
FUEL = "<FuelGradeMaintenance><FGTDetail/></FuelGradeMaintenance>"
REQUEST = (
    "<MSMEODSHIFTREQUESTV320><Detail><Period>1</Period></Detail>"
    "</MSMEODSHIFTREQUESTV320>"
)


def _key(client, store_id):
    key = _issue_key(client, _admin(client, store_id))["key"]
    _starlette_client.cookies.clear()
    return key


def _send(client, key, name, text):
    return client.post(URL, headers={"X-Agent-Key": key}, json={
        "filename": name,
        "content_base64": base64.b64encode(text.encode()).decode(),
    })


def _rows(store_id):
    with db_session():
        return [
            (r.filename, r.kind, r.document) for r in
            db.session.query(PosBoInBoxFile)
            .filter_by(store_id=store_id).order_by(PosBoInBoxFile.id)
        ]


@pytest.mark.parametrize("text,expected", [
    (ITEM, ("item", "ItemMaintenance")),
    (FUEL, ("fuel_price", "FuelGradeMaintenance")),
    (REQUEST, ("report_request", "MSMEODSHIFTREQUESTV320")),
    ("<TPMBYTANKREQV333/>", ("report_request", "TPMBYTANKREQV333")),
    ("<DATAREREQUESTV320/>", ("report_request", "DATAREREQUESTV320")),
    ("<NAXML-MaintenanceRequest><TransmissionHeader/><ItemMaintenance/>"
     "</NAXML-MaintenanceRequest>", ("item", "ItemMaintenance")),
    ('<x:NAXML-MaintenanceRequest xmlns:x="urn:n"><x:FuelPriceMaintenance/>'
     "</x:NAXML-MaintenanceRequest>", ("fuel_price", "FuelPriceMaintenance")),
    ("<NAXML-MaintenanceRequest/>", ("other", "NAXML-MaintenanceRequest")),
    ("<MixMatchMaintenance/>", ("other", "MixMatchMaintenance")),
    ("not xml", ("other", "")),
    ('<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>', ("other", "")),
])
def test_what_a_file_is(text, expected):
    assert describe(text.encode()) == expected


def test_a_file_is_kept_once_and_books_nothing(client, test_store_id):
    key = _key(client, test_store_id)
    first = _send(client, key, "ITT_1.XML", ITEM)
    assert first.status_code == 200, first.text
    assert first.json() == {
        "staged": True, "duplicate": False,
        "business_date": None, "parse_error": "",
    }
    again = _send(client, key, "ITT_1.XML", ITEM)
    assert again.json()["duplicate"] is True
    assert _rows(test_store_id) == [("ITT_1.XML", "item", "ItemMaintenance")]
    with db_session():
        assert db.session.query(PosJournalFile).filter_by(
            store_id=test_store_id).count() == 0


def test_the_same_name_with_other_content_is_another_file(client, test_store_id):
    key = _key(client, test_store_id)
    _send(client, key, "price.xml", ITEM)
    assert _send(client, key, "price.xml", FUEL).json()["staged"] is True
    assert [k for _, k, _ in _rows(test_store_id)] == ["item", "fuel_price"]


def test_a_sale_in_boinbox_never_reaches_the_books(client, test_store_id):
    """Even a real register file, put in the wrong folder, is only
    kept; and the same name in both folders is two files."""
    key = _key(client, test_store_id)
    sale = _sale(business_date="2025-03-04")
    assert _send(client, key, "PJR1.xml", sale).json()["business_date"] is None
    with db_session():
        assert db.session.query(PosJournalFile).filter_by(
            store_id=test_store_id).count() == 0
        assert db.session.query(PosTransaction).filter_by(
            store_id=test_store_id).count() == 0
    out = _agent_upload(client, key, "PJR1.xml", sale)
    assert out.json()["staged"] is True
    assert out.json()["business_date"] == "2025-03-04"


def test_refusals_match_the_register_route(client, test_store_id):
    assert _send(client, "pak_wrong", "a.xml", ITEM).status_code == 401
    key = _key(client, test_store_id)
    bad = client.post(URL, headers={"X-Agent-Key": key}, json={
        "filename": "a.xml", "content_base64": "!"})
    assert bad.status_code == 422
    assert bad.json()["detail"] == "content_base64 is not valid base64."
    assert _send(client, key, "folder/", ITEM).status_code == 422
    with db_session():
        db.session.get(Store, test_store_id).is_active = False
        db.session.commit()
    closed = _send(client, key, "a.xml", ITEM)
    assert closed.status_code == 403, closed.text
    assert _rows(test_store_id) == []


@pytest.mark.parametrize("url", [URL, "/api/v2/posimport/agent/upload"])
def test_the_heartbeat_is_saved_before_the_file_is_worked_on(
    client, test_store_id, url,
):
    """Both folders send with one key: an upload that kept the key's row
    locked until it was done would hold up the other folder's. A refused
    file (nothing after it commits) shows the row was let go before."""
    key = _key(client, test_store_id)
    answer = client.post(url, headers={"X-Agent-Key": key}, json={
        "filename": "folder/", "content_base64": "eA==",
    })
    assert answer.status_code == 422
    with db_session():
        cred = db.session.query(PosAgentCredential).filter_by(
            store_id=test_store_id,
        ).one()
        assert cred.last_used_at is not None


def test_a_purged_store_takes_its_boinbox_files_along(client, test_store_id):
    from datetime import timedelta
    from api.Modules.Billing.Services.retention import purge_expired_stores
    key = _key(client, test_store_id)
    _send(client, key, "ITT_1.XML", ITEM)
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.plan = "inactive"
        store.canceled_at = utc_now() - timedelta(days=200)
        store.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        purge_expired_stores(db.session)
    assert _rows(test_store_id) == []


def test_migration_makes_the_models_table():
    """The table is spelled out in the migration: it must be the
    model's, and import no application code."""
    from pathlib import Path
    from sqlalchemy import inspect
    source = next(
        (Path(__file__).resolve().parents[3] / "alembic" / "versions")
        .glob("b3d9f6a1c8e4_*.py")
    ).read_text(encoding="utf-8")
    assert "from api" not in source and "import api" not in source
    with db_session():
        columns = {
            c["name"]: c["nullable"] for c in
            inspect(db.session.get_bind()).get_columns("retail_pos_boinbox_file")
        }
    table = PosBoInBoxFile.__table__
    assert columns == {c.name: bool(c.nullable) for c in table.columns}
