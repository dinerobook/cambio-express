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
from api.Modules.PosImport.Services import boinbox
from api.Modules.PosImport.Services.boinbox import describe, without_secrets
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


CASHIERS = (
    '<EmployeeMaintenance xmlns:p="urn:p">\r\n<EMTDetail>'
    "<EmployeeID>7</EmployeeID><SecurityCode type='x'>4321</SecurityCode>"
    "<p:Password><![CDATA[hunter2]]></p:Password><PIN>\r\n99</PIN>"
    '<Login userPassword="s3cret" name="Ana"/><SecurityCode/>'
    "<SecurityLevel>2</SecurityLevel></EMTDetail>\r\n</EmployeeMaintenance>"
)
CASHIERS_KEPT = (
    '<EmployeeMaintenance xmlns:p="urn:p">\r\n<EMTDetail>'
    "<EmployeeID>7</EmployeeID><SecurityCode type='x'></SecurityCode>"
    "<p:Password></p:Password><PIN></PIN>"
    '<Login userPassword="" name="Ana"/><SecurityCode/>'
    "<SecurityLevel>2</SecurityLevel></EMTDetail>\r\n</EmployeeMaintenance>"
)


def test_a_password_is_never_kept(client, test_store_id):
    """An EmployeeMaintenance file carries the cashiers' register codes."""
    import gzip
    import hashlib
    key = _key(client, test_store_id)
    assert _send(client, key, "EMT_1.XML", CASHIERS).json()["staged"] is True
    # The hash is of what is kept: a short code could be guessed from it.
    assert _send(client, key, "EMT_1.XML", CASHIERS).json()["duplicate"] is True
    with db_session():
        row = db.session.query(PosBoInBoxFile).filter_by(
            store_id=test_store_id).one()
        kept = gzip.decompress(row.content_gz)
        assert kept.decode() == CASHIERS_KEPT
        assert row.content_sha256 == hashlib.sha256(kept).hexdigest()
        assert row.document == "EmployeeMaintenance"


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_secrets_go_in_every_encoding(encoding):
    cleaned = without_secrets(CASHIERS.encode(encoding))
    assert cleaned.decode(encoding) == CASHIERS_KEPT
    assert b"4" not in without_secrets(CASHIERS.encode(encoding) + b"\x20")


def test_secrets_go_from_a_file_cut_off_in_the_middle():
    assert without_secrets(b"<E><SecurityCode>43") == b"<E><SecurityCode>"


@pytest.mark.parametrize("raw", [
    ITEM.encode(), b"", b"\x00", b"\xff\xfe\x00\xd8x", bytes(range(256)) * 3,
])
def test_a_file_without_secrets_stays_as_it_came(raw):
    assert without_secrets(raw) == raw


def test_one_file_sent_twice_at_the_same_moment(client, test_store_id, monkeypatch):
    """The other upload saves it after this one looked: a duplicate,
    not a 500."""
    key = _key(client, test_store_id)
    looked = boinbox.one_row_made

    def the_other_first(db_, model, which, **first):
        class Late:
            """Finds nothing the first time it is asked."""
            asked = False

            def query(self, *a):
                q = db_.query(*a)
                if not self.asked:
                    self.asked = True
                    db_.add(model(**which, **first))
                    db_.flush()
                    return q.filter(model.id == -1)
                return q

            def __getattr__(self, name):
                return getattr(db_, name)

        return looked(Late(), model, which, **first)

    monkeypatch.setattr(boinbox, "one_row_made", the_other_first)
    answer = _send(client, key, "ITT_1.XML", ITEM)
    assert answer.status_code == 200, answer.text
    assert answer.json()["duplicate"] is True
    assert len(_rows(test_store_id)) == 1


def test_register_files_of_a_store_are_staged_one_after_another(
    client, test_store_id, monkeypatch,
):
    """Two files with one ticket sent together must not both be
    counted: the store's lock is taken after the key's heartbeat is
    saved and before the file is looked at, and BOInBox never takes it."""
    from api.Modules.PosImport import Controllers
    done: list[str] = []
    stage = Controllers.stage_journal_file

    def staged(db_, store_id, **kw):
        done.append("stage")
        return stage(db_, store_id, **kw)

    def locked(db_, store_id):
        cred = db_.query(PosAgentCredential).filter_by(store_id=store_id).one()
        assert cred.last_used_at is not None and not db_.dirty
        done.append(f"lock {store_id}")

    monkeypatch.setattr(Controllers, "stage_journal_file", staged)
    monkeypatch.setattr(Controllers, "wait_for_staging", locked)
    key = _key(client, test_store_id)
    assert _send(client, key, "ITT_1.XML", ITEM).status_code == 200
    assert done == []
    sale = _sale(business_date="2025-03-04")
    assert _agent_upload(client, key, "PJR1.xml", sale).status_code == 200
    assert done == [f"lock {test_store_id}", "stage"]


def test_the_staging_lock_is_the_stores_own_and_only_on_postgres():
    from types import SimpleNamespace
    from api.Modules.PosImport.Services.agent import wait_for_staging
    for dialect, expected in (
        ("sqlite", []),
        ("postgresql", [(
            "SELECT pg_advisory_xact_lock(hashtext(:key))",
            {"key": "pos-stage-5"},
        )]),
    ):
        ran: list = []
        wait_for_staging(SimpleNamespace(  # type: ignore[arg-type]
            get_bind=lambda d=dialect: SimpleNamespace(
                dialect=SimpleNamespace(name=d)),
            execute=lambda sql, args: ran.append((str(sql), args)),
        ), 5)
        assert ran == expected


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
