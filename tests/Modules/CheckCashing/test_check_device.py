"""Check cashing runs on one activated computer per store (owner,
2026-11-09) — api/Modules/CheckCashing/INVARIANTS.md ("One computer").

The rules under test:
  * every check cashing route refuses a request without the store's
    live computer key, even with a valid sign-in, and says why;
  * only the manage switch activates or switches off; a cashier can't;
  * activating another computer switches the old one off;
  * a phone cannot be activated;
  * only the Check Desk Windows app can be activated: it signs a fresh
    challenge with a key that stays in the computer, and gets a proof
    for a few minutes (httpOnly, SameSite=Strict, check cashing API
    only, one per store), so a copied browser soon opens nothing;
  * a computer activated in a browser before the app keeps working;
  * a store moves check cashing once in 30 days; sooner needs the
    platform's OK (audited), which is good for one move;
  * the back office is untouched, the superadmin is exempt (support);
  * every activation and switch-off is audited; devices purge with
    the store.
"""
import hashlib

import pytest

from tests._app import db, db_session
from tests.conftest import (
    _starlette_client, login_admin, login_employee, login_superadmin,
)
from tests.Modules.CheckCashing.test_check_cashing import (  # noqa: F401
    BASE, THIS_PC, Computer, _activate, _audit_actions, _employee, _flag, _h, _link_owner,
    _new_store, on,
)

DESKTOP = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130"}
PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Mobile/15E148"}
GATED = (
    ("get", "/settings"), ("get", "/customers"), ("get", "/companies"),
    ("get", "/checks"), ("post", "/checks/review"),
)
CASHIER = {"check_cashing": {"create": True, "read": True, "update": True}}


def _call(client, method, path, h):
    if method == "post":
        return client.post(BASE + path, headers=h, json={"amount": 1})
    return client.get(BASE + path, headers=h)


def _new_computer():
    """Another browser: same sign-in, empty cookie jar."""
    _starlette_client.cookies.clear()


def _key(store_id):
    return _starlette_client.cookies.get(f"db_check_device_{store_id}")


@pytest.fixture
def manager(client, on):
    return _h(login_admin(client, on))


class TestLock:
    def test_nothing_works_before_activation(self, client, manager):
        for method, path in GATED:
            resp = _call(client, method, path, manager)
            assert resp.status_code == 403, path
            assert resp.json()["detail"] == "This computer is not activated for check cashing."
        state = client.get(f"{BASE}/device", headers=manager).json()
        assert state["state"] == "none" and state["name"] == ""

    def test_activated_computer_works(self, client, manager, on):
        out = _activate(client, manager, "Front counter")
        assert out["state"] == "this" and out["name"] == "Front counter"
        assert out["activated_by"] == "Test Admin"
        for method, path in GATED:
            assert _call(client, method, path, manager).status_code == 200, path
        assert client.get(f"{BASE}/device", headers=manager).json()["state"] == "this"
        assert _audit_actions(on)[-1] == "activate_check_device"

    def test_another_computer_is_locked_out(self, client, manager, on):
        _activate(client, manager, "Front counter")
        _new_computer()
        h = _h(login_admin(client, on))
        resp = client.get(f"{BASE}/customers", headers=h)
        assert resp.status_code == 403
        assert "locked to Front counter" in resp.json()["detail"]
        state = client.get(f"{BASE}/device", headers=h).json()
        assert (state["state"], state["name"]) == ("other", "Front counter")
        # The back office keeps working on that computer.
        assert client.get("/api/v2/auth/session-status", headers=h).status_code == 200

    def test_a_password_alone_is_not_enough(self, client, on):
        """A cashier signed in somewhere else cannot cash checks."""
        manager = _h(login_admin(client, on))
        _activate(client, manager)
        _new_computer()
        cashier, _ = _employee(client, on, "cc_dev_cash", CASHIER)
        assert client.get(f"{BASE}/customers", headers=cashier).status_code == 403

    def test_moving_it_switches_the_old_one_off(self, client, manager, on):
        _activate(client, manager, "Old PC")
        old_key = _key(on)
        _new_computer()
        h = _h(login_admin(client, on))
        out = _activate(client, h, "New PC", Computer())
        assert out["name"] == "New PC"
        assert client.get(f"{BASE}/customers", headers=h).status_code == 200
        # The old computer's key no longer opens anything.
        _new_computer()
        _starlette_client.cookies.set(
            f"db_check_device_{on}", old_key, path="/api/v2/check-cashing",
        )
        resp = client.get(f"{BASE}/customers", headers=h)
        assert resp.status_code == 403
        assert "locked to New PC" in resp.json()["detail"]
        proved = client.post(f"{BASE}/device/prove", headers=h,
                             json=THIS_PC.proof(client, h)).json()
        assert (proved["state"], proved["name"]) == ("other", "New PC")
        assert client.get(f"{BASE}/customers", headers=h).status_code == 403
        from api.Modules.Audit.Models import OperatorAuditLog
        with db_session():
            row = db.session.query(OperatorAuditLog).filter_by(
                action="activate_check_device").order_by(OperatorAuditLog.id.desc()).first()
            assert "replaces Old PC" in row.summary

    def test_switch_off(self, client, manager, on):
        _activate(client, manager)
        resp = client.post(f"{BASE}/device/switch-off", headers=manager)
        assert resp.status_code == 200, resp.text
        assert resp.json()["state"] == "none"
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 403
        assert _audit_actions(on)[-1] == "switch_off_check_device"
        assert client.post(f"{BASE}/device/switch-off", headers=manager).status_code == 409

    def test_one_key_per_store(self, client, manager, on):
        _activate(client, manager)
        sibling = _new_store("cc-dev-sib")
        _flag(sibling, True)
        _link_owner(on, sibling)
        h = _h(login_admin(client, sibling))
        resp = client.get(f"{BASE}/customers", headers=h)
        assert resp.status_code == 403
        assert "not activated" in resp.json()["detail"]
        _activate(client, h, "Sibling PC")
        # Both stores can share the same computer, each with its own key.
        assert client.get(f"{BASE}/customers", headers=h).status_code == 200
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 200


class TestActivation:
    def test_needs_the_manage_switch(self, client, manager, on):
        cashier, uid = _employee(client, on, "cc_dev_emp", CASHIER)
        mine = Computer()
        resp = client.post(f"{BASE}/device/activate", headers=cashier,
                           json={"name": "Mine", "proof": mine.proof(client, cashier)})
        assert resp.status_code == 403
        _activate(client, manager)
        assert client.post(f"{BASE}/device/switch-off",
                           headers=cashier).status_code == 403
        # A cashier may still ask whether this is the computer.
        assert client.get(f"{BASE}/device", headers=cashier).json()["state"] == "this"
        from api.Core.Permissions import set_user_permissions
        set_user_permissions(on, uid, {**CASHIER, "check_cashing_manage": {"update": True}})
        assert client.post(f"{BASE}/device/activate", headers=cashier,
                           json={"name": "Counter 2",
                                 "proof": mine.proof(client, cashier)}).status_code == 200

    def test_a_phone_cannot_be_activated(self, client, manager):
        resp = client.post(f"{BASE}/device/activate", headers={**manager, **PHONE},
                           json={"name": "My phone", "proof": THIS_PC.proof(client, manager)})
        assert resp.status_code == 409
        assert "desktop" in resp.json()["detail"]
        assert client.post(f"{BASE}/device/activate", headers={**manager, **DESKTOP},
                           json={"name": "PC", "proof": THIS_PC.proof(client, manager)},
                           ).status_code == 200

    def test_needs_a_name(self, client, manager):
        for name in ("", "x" * 61):
            assert client.post(f"{BASE}/device/activate", headers=manager,
                               json={"name": name}).status_code == 422

    def test_the_proof_is_a_short_scoped_httponly_cookie(self, client, manager, on):
        resp = client.post(f"{BASE}/device/activate", headers=manager, json={
            "name": "PC", "proof": THIS_PC.proof(client, manager)})
        cookie = resp.headers.get("set-cookie", "").lower()
        assert cookie.startswith(f"db_check_device_{on}=")
        for part in ("httponly", "samesite=strict", "path=/api/v2/check-cashing", "max-age=900"):
            assert part in cookie
        from api.Modules.CheckCashing.Models import CheckDevice
        with db_session():
            row = db.session.query(CheckDevice).one()
            assert row.public_key == THIS_PC.public_key

    def test_last_seen_is_kept(self, client, manager, on):
        from datetime import timedelta

        from api.Modules.CheckCashing.Models import CheckDevice
        _activate(client, manager)
        with db_session():
            row = db.session.query(CheckDevice).one()
            row.last_seen_at = row.last_seen_at - timedelta(hours=1)
            db.session.commit()
            before = row.last_seen_at
        client.get(f"{BASE}/customers", headers=manager)
        with db_session():
            assert db.session.query(CheckDevice).one().last_seen_at > before


def _later(monkeypatch, **delta):
    """The check cashing lock's clock, moved on."""
    from datetime import timedelta

    from api.Core.Clock import utc_now
    now = utc_now() + timedelta(**delta)
    monkeypatch.setattr("api.Modules.CheckCashing.Services.device.utc_now", lambda: now)


def _prove(client, h, pc=THIS_PC, **over):
    return client.post(f"{BASE}/device/prove", headers=h,
                       json={**pc.proof(client, h), **over})


class TestOwnKey:
    def test_a_browser_cannot_be_activated(self, client, manager, on):
        resp = client.post(f"{BASE}/device/activate", headers=manager, json={"name": "PC"})
        assert resp.status_code == 409
        assert "Check Desk app" in resp.json()["detail"]
        assert client.get(f"{BASE}/device", headers=manager).json()["state"] == "none"

    def test_the_computer_proves_itself_again(self, client, manager, on):
        _activate(client, manager)
        _starlette_client.cookies.delete(f"db_check_device_{on}")
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 403
        assert _prove(client, manager).json()["state"] == "this"
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 200

    def test_a_copied_cookie_soon_opens_nothing(self, client, manager, on):
        from api.Modules.CheckCashing.Models import CheckDevice
        from api.Modules.CheckCashing.Services import device as svc
        _activate(client, manager)
        with db_session():
            row = db.session.query(CheckDevice).one()
            assert svc.device_state(db.session, on, _key(on)).state == "this"
            real = svc.PROOF_TTL
            try:
                svc.PROOF_TTL = -real
                old = svc.new_proof(row)
            finally:
                svc.PROOF_TTL = real
            assert svc.device_state(db.session, on, old).state == "other"

    def test_another_computer_with_the_same_sign_in_stays_out(self, client, manager):
        _activate(client, manager)
        _new_computer()
        assert _prove(client, manager, Computer()).json()["state"] == "other"
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 403

    def test_a_signature_that_is_not_right_is_refused(self, client, manager, on, monkeypatch):
        _activate(client, manager)
        other = Computer()
        good = THIS_PC.proof(client, manager)
        bad = [
            {**good, "signature": other.sign(good["challenge"])["signature"]},
            {**good, "signature": "not base64!"},
            {**good, "public_key": "AAAA"},
            THIS_PC.sign(good["challenge"], purpose=""),
            THIS_PC.sign("made up"),
        ]
        for body in bad:
            resp = client.post(f"{BASE}/device/prove", headers=manager, json=body)
            assert resp.status_code == 409, body
            assert client.post(f"{BASE}/device/activate", headers=manager,
                               json={"name": "PC", "proof": body}).status_code == 409

    def test_an_old_or_foreign_challenge_is_refused(self, client, manager, on, monkeypatch):
        from datetime import timedelta

        from api.Modules.CheckCashing.Services import device as svc
        foreign = svc.new_challenge(on + 1)
        monkeypatch.setattr(svc, "CHALLENGE_TTL", timedelta(seconds=-1))
        for challenge in (foreign, svc.new_challenge(on), _key(on) or "x"):
            resp = client.post(f"{BASE}/device/prove", headers=manager,
                               json=THIS_PC.sign(challenge))
            assert resp.status_code == 409

    def test_a_proof_is_no_sign_in(self, client, manager, on):
        _activate(client, manager)
        proof = _key(on)
        _new_computer()
        assert client.get(f"{BASE}/device", headers=_h(proof)).status_code == 401

    def test_a_computer_from_before_the_app_keeps_working(self, client, manager, on):
        from api.Modules.CheckCashing.Models import CheckDevice
        with db_session():
            db.session.add(CheckDevice(
                store_id=on, name="Browser PC",
                token_hash=hashlib.sha256(b"old-key").hexdigest()))
            db.session.commit()
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 403
        _starlette_client.cookies.set(
            f"db_check_device_{on}", "old-key", path="/api/v2/check-cashing")
        assert client.get(f"{BASE}/customers", headers=manager).status_code == 200
        # Going over to the app is not a move, so a real one is still free.
        _activate(client, manager, "App PC")
        assert _prove(client, manager, Computer()).json()["next_move_at"] == ""


class TestMoving:
    PLATFORM = "/api/v2/superadmin/stores"

    def _move(self, client, h, pc, name="Elsewhere"):
        return client.post(f"{BASE}/device/activate", headers=h,
                           json={"name": name, "proof": pc.proof(client, h)})

    def test_once_in_thirty_days(self, client, manager, on, monkeypatch):
        second, third = Computer(), Computer()
        _activate(client, manager)
        assert _prove(client, manager, second).json()["next_move_at"] == ""
        assert self._move(client, manager, second).status_code == 200
        for pc in (third, THIS_PC):  # going back is a move too
            assert _prove(client, manager, pc).json()["next_move_at"] != ""
            resp = self._move(client, manager, pc)
            assert resp.status_code == 409
            assert "less than 30 days ago" in resp.json()["detail"]
        # Refused changes nothing: the second computer still works.
        assert _prove(client, manager, second).json()["state"] == "this"
        with monkeypatch.context() as m:
            _later(m, days=30, minutes=1)
            assert self._move(client, manager, third).status_code == 200

    def test_switching_off_is_no_way_around_it(self, client, manager):
        second = Computer()
        _activate(client, manager)
        self._move(client, manager, second)
        client.post(f"{BASE}/device/switch-off", headers=manager)
        assert self._move(client, manager, THIS_PC).status_code == 409
        assert client.get(f"{BASE}/device", headers=manager).json()["next_move_at"] != ""
        # The same computer again is not a move.
        assert self._move(client, manager, second).status_code == 200

    def test_the_platform_lets_it_move_once_more(self, client, manager, on):
        second, third = Computer(), Computer()
        _activate(client, manager)
        self._move(client, manager, second, "Second")
        url = f"{self.PLATFORM}/{on}/check-computer"
        sa = _h(login_superadmin(client))
        seen = client.get(url, headers=sa).json()
        assert seen["name"] == "Second" and seen["next_move_at"] != ""
        out = client.post(f"{url}/allow-move", headers=sa)
        assert out.status_code == 200 and out.json()["next_move_at"] == ""
        assert client.post(f"{url}/allow-move", headers=sa).status_code == 409
        from api.Modules.Audit.Models import SuperadminAuditLog
        with db_session():
            row = db.session.query(SuperadminAuditLog).order_by(
                SuperadminAuditLog.id.desc()).first()
            assert (row.action, row.target_id) == ("allow_check_device_move", str(on))
        # Setting the same computer up again does not use it up.
        assert self._move(client, manager, second).status_code == 200
        assert self._move(client, manager, third).status_code == 200
        assert self._move(client, manager, second).status_code == 409

    def test_only_the_platform_may(self, client, manager, on):
        url = f"{self.PLATFORM}/{on}/check-computer"
        assert client.get(url, headers=manager).status_code == 403
        assert client.post(f"{url}/allow-move", headers=manager).status_code == 403
        sa = _h(login_superadmin(client))
        assert client.get(f"{self.PLATFORM}/999999/check-computer", headers=sa).status_code == 404
        assert client.post(f"{self.PLATFORM}/999999/check-computer/allow-move",
                           headers=sa).status_code == 404
        # Nothing to allow: the store can move by itself.
        assert client.post(f"{url}/allow-move", headers=sa).status_code == 409

    def test_a_staff_login_needs_its_box(self, client, manager, on, monkeypatch):
        from api.Modules.Staff.Services import NOT_ALLOWED
        from tests.Modules.Staff.test_staff import _login, _role, _staff
        sa = _h(login_superadmin(client))
        rid = _role(client, sa, "Lookers", ["sa_stores.read"])
        _staff(client, sa, "looker", rid)
        staff = _login(client, "looker")
        url = f"{self.PLATFORM}/{on}/check-computer"
        assert client.get(url, headers=staff).status_code == 200
        resp = client.post(f"{url}/allow-move", headers=staff)
        assert resp.status_code == 403 and resp.json()["detail"] == NOT_ALLOWED


class TestGates:
    ROUTES = (("get", "/device"), ("get", "/device/challenge"),
              ("post", "/device/prove"), ("post", "/device/activate"),
              ("post", "/device/switch-off"))

    def _hit(self, client, method, path, h):
        if path.endswith("activate"):
            return client.post(BASE + path, headers=h, json={"name": "PC"})
        if path.endswith("prove"):
            return client.post(BASE + path, headers=h, json=THIS_PC.sign("x"))
        return getattr(client, method)(BASE + path, headers=h)

    def test_refused_while_the_module_is_off(self, client, test_store_id):
        h = _h(login_admin(client, test_store_id))
        for method, path in self.ROUTES:
            resp = self._hit(client, method, path, h)
            assert resp.status_code == 403, path
            assert "not turned on" in resp.json()["detail"]

    def test_refused_without_rights_or_signed_out(self, client, on):
        nobody, _ = _employee(client, on, "cc_dev_none", {"time_clock": {"read": True}})
        for method, path in self.ROUTES:
            assert self._hit(client, method, path, nobody).status_code == 403, path
        _new_computer()  # drops the sign-in cookie too
        for method, path in self.ROUTES:
            assert self._hit(client, method, path, None).status_code == 401, path

    def test_accountant_refused(self, client, on):
        from api.Modules.Tenancy.Models import User
        with db_session():
            u = User(store_id=on, username="cc-dev-acct@x.com",
                     full_name="Acct", role="accountant")
            u.set_password("acctpass1234")
            db.session.add(u)
            db.session.commit()
        h = _h(login_employee(client, on, "cc-dev-acct@x.com", "acctpass1234"))
        for method, path in self.ROUTES:
            assert self._hit(client, method, path, h).status_code == 403, path

    def test_superadmin_is_exempt(self):
        from api.Modules.CheckCashing.Controllers import require_check_device
        assert require_check_device(
            request=None, db=None, claims={"role": "superadmin"},  # type: ignore[arg-type]
        ) is None


def test_devices_purge_with_the_store(client, manager, on):
    from datetime import timedelta

    from api.Core.Clock import utc_now
    from api.Modules.Billing.Services.retention import (
        _store_owned_models, purge_expired_stores,
    )
    from api.Modules.CheckCashing.Models import CheckDevice
    from api.Modules.Tenancy.Models import Store
    assert (CheckDevice, "store_id") in _store_owned_models()
    _activate(client, manager)
    with db_session():
        store = db.session.get(Store, on)
        store.plan = "inactive"
        store.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        assert purge_expired_stores(db.session) == 1
        assert db.session.query(CheckDevice).count() == 0
