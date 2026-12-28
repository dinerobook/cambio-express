"""The code that opens Advanced settings in DineroBook Manager (owner,
2026-12-27: "subka same honga", shown to the superadmin on Devices).

  * one code for every store computer, the same on every look, and a
    look writes nothing;
  * the Manager asks without signing in: yes, or one 401 that says
    nothing about the right code; a store's connect code is not it;
  * a new code ends the old one at once and is in the platform's log,
    which does not hold the code;
  * only the superadmin, or staff with that box, sees it or makes one;
    a store's login never does;
  * the code is never in the database, and another server key gives
    another code.
"""
import re

import pytest

from api.Modules.Superadmin.Models import PlatformSetting
from tests._app import db, db_session
from tests.conftest import _starlette_client, login_superadmin
from tests.Modules.PosImport.test_agent import _admin
from tests.Modules.PosImport.test_agent_pairing import _make_code
from tests.Modules.Staff.test_staff import _login, _role, _staff

SEE = "/api/v2/superadmin/advanced-code"
NEW = "/api/v2/superadmin/advanced-code/new"
ASK = "/api/v2/posimport/agent/advanced-code"
CODE = re.compile(r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")


@pytest.fixture
def sa(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


def _see(client, h):
    resp = client.get(SEE, headers=h)
    assert resp.status_code == 200, resp.text
    return resp.json()["code"]


def _opens(client, code):
    # The Manager signs in with nothing at all.
    _starlette_client.cookies.clear()
    resp = client.post(ASK, json={"code": code})
    assert resp.status_code in (200, 401), resp.text
    return resp.status_code == 200


def _marks():
    with db_session():
        return [(r.key, r.value) for r in db.session.query(PlatformSetting).order_by(PlatformSetting.id)]


def test_there_is_a_code_from_the_first_look_and_looking_writes_nothing(client, sa):
    before = _marks()
    code = _see(client, sa)
    assert CODE.match(code), code
    assert _see(client, sa) == code
    assert _opens(client, code)
    assert _marks() == before


def test_the_code_reads_however_it_is_typed(client, sa):
    code = _see(client, sa)
    for typed in (code.lower(), code.replace("-", ""), f" {code.replace('-', ' ')} ", code.lower().replace("-", "")):
        assert _opens(client, typed), typed


def test_anything_else_is_one_answer(client, sa, test_store_id):
    code = _see(client, sa)
    connect = _make_code(client, _admin(client, test_store_id))["code"]
    said = set()
    for wrong in ("K", "-", "K7M4-Q2XP-9HD3", connect, code[:-1], code + "A", "ñandú", "x' OR 1=1"):
        _starlette_client.cookies.clear()
        resp = client.post(ASK, json={"code": wrong})
        assert resp.status_code == 401, (wrong, resp.text)
        said.add(resp.text)
    assert len(said) == 1
    assert code not in said.pop()


def test_a_new_code_ends_the_old_one_and_is_in_the_log(client, sa):
    from api.Modules.Audit.Models import SuperadminAuditLog

    old = _see(client, sa)
    resp = client.post(NEW, headers=sa)
    assert resp.status_code == 200, resp.text
    new = resp.json()["code"]
    assert CODE.match(new) and new != old
    assert _see(client, sa) == new
    assert _opens(client, new) and not _opens(client, old)
    with db_session():
        rows = db.session.query(SuperadminAuditLog).filter_by(action="new_advanced_code").all()
        assert rows and rows[-1].target_id == "platform"
        assert not any(new in (r.details or "") or old in (r.details or "") for r in rows)


def test_a_store_login_never_sees_it(client, test_store_id):
    h = _admin(client, test_store_id)
    for call in (client.get(SEE, headers=h), client.post(NEW, headers=h)):
        assert call.status_code == 403, call.text
    assert client.get(SEE).status_code in (401, 403)


def test_staff_need_the_box(client, sa):
    _staff(client, sa, "advsee", _role(client, sa, "AdvSee role", ["sa_advanced_code.read"]))
    _staff(client, sa, "advnone", _role(client, sa, "AdvNone role", ["sa_dashboard.read"]))
    see, none = _login(client, "advsee"), _login(client, "advnone")
    assert CODE.match(_see(client, see))
    assert client.post(NEW, headers=see).status_code == 403
    assert client.get(SEE, headers=none).status_code == 403


def test_the_database_alone_does_not_give_the_code(client, sa, monkeypatch):
    from api.Core.Config import settings

    client.post(NEW, headers=sa)
    code = _see(client, sa)
    kept = " ".join(v for _k, v in _marks()).upper()
    assert code not in kept and code.replace("-", "") not in kept
    monkeypatch.setattr(settings, "secret_key", "another server's key")
    assert not _opens(client, code)
