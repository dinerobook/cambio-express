"""What's new: the newest entry a person has read
(``User.whats_new_seen``, saved through the profile). Their own login
only, never backwards, and never by somebody signed in as them."""
import pathlib

import pytest

from tests._app import db, db_session
from tests.conftest import (
    AsgiTestClient, login_admin, login_superadmin, make_employee_client,
)

URL = "/api/v2/auth/profile"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _stored(username="admin@test.com"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        return db.session.query(User).filter_by(username=username).first().whats_new_seen


def test_never_opened_reads_as_zero(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(URL, headers=h).json()["whats_new_seen"] == 0
    assert _stored() is None


def test_a_person_saves_their_own_only(client, test_store_id):
    who, token = make_employee_client(test_store_id)
    resp = who.put(URL, json={"whats_new_seen": 9}, headers=_h(token))
    assert resp.status_code == 200
    assert resp.json()["whats_new_seen"] == 9
    assert who.get(URL, headers=_h(token)).json()["whats_new_seen"] == 9
    assert _stored() is None


def test_it_never_goes_back_and_other_saves_leave_it(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, json={"whats_new_seen": 9}, headers=h)
    assert client.put(URL, json={"whats_new_seen": 4}, headers=h).json()["whats_new_seen"] == 9
    assert client.put(URL, json={"language": "es"}, headers=h).json()["whats_new_seen"] == 9
    assert _stored() == 9


@pytest.mark.parametrize("value", [-1, 100_001, "new", 1.5])
def test_a_bad_number_is_refused(client, test_store_id, value):
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, json={"whats_new_seen": value}, headers=h).status_code == 422
    assert _stored() is None


def test_signed_out_is_refused(client):
    assert client.put(URL, json={"whats_new_seen": 1}).status_code == 401


def test_signed_in_as_somebody_marks_nothing(client, test_store_id, test_admin_id):
    sa = _h(login_superadmin(client))
    resp = client.post(f"/api/v2/superadmin/impersonate/{test_admin_id}", headers=sa)
    assert resp.status_code == 200, resp.text
    as_them = AsgiTestClient()
    saved = as_them.put(URL, json={"whats_new_seen": 9}, headers=_h(resp.json()["token"]))
    assert saved.status_code == 200
    assert saved.json()["whats_new_seen"] == 0
    assert _stored() is None


def test_it_is_in_the_persons_data_export(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    client.put(URL, json={"whats_new_seen": 3}, headers=h)
    text = client.get("/api/v2/auth/account/export", headers=h).get_data(as_text=True)
    assert '"whats_new_seen": 3' in text


def test_migration_imports_no_app_code_and_is_nullable():
    source = (
        pathlib.Path(__file__).resolve().parents[3]
        / "alembic" / "versions" / "e5a8c2f7d4b1_add_user_whats_new_seen.py"
    ).read_text()
    assert "import api" not in source and "from api" not in source
    assert "sa.Integer(), nullable=True" in source
