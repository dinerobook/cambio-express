"""Every store-log write made during "Sign in as" carries
"(via superadmin X)", not only the modules #969 moved.

Transfers, Batches, ReturnChecks, TVDisplay, BankSync, Customers,
the store switch and TimeClock used to call
``record_operator_action`` with the plain claims or the loaded user
row, so support's actions there read as the customer's own. They
now go through ``api.Core.Audit.audit_operator`` (``actor=`` for
routes that already loaded the user) or, for TimeClock's explicit
punch user, ``operator_display_name``.
"""
from pathlib import Path

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin
from tests.Modules.Transfers.test_transfers_controllers import _seed_transfer
from tests._unique import unique


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _mk_user(store_id, role="admin"):
    from api.Modules.Tenancy.Models import User
    stamp = unique()
    with db_session():
        u = User(
            username=f"imp-every-{stamp}@test.com", role=role,
            full_name="Imp Every", store_id=store_id, is_active=True,
        )
        u.set_password("targetpass123!")
        db.session.add(u)
        db.session.commit()
        return u.id


def _impersonate(client, user_id):
    sa = login_superadmin(client)
    resp = client.post(
        f"/api/v2/superadmin/impersonate/{user_id}", headers=_h(sa),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def _last_row(store_id, action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        row = (
            db.session.query(OperatorAuditLog)
              .filter_by(store_id=store_id, action=action)
              .order_by(OperatorAuditLog.id.desc())
              .first()
        )
        assert row is not None, f"no audit row for {action}"
        return row.user_id, row.user_name, row.user_role


def _count(store_id, action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return db.session.query(OperatorAuditLog).filter_by(
            store_id=store_id, action=action,
        ).count()


def _delete_transfer(client, h, store_id):
    with db_session():
        tid = _seed_transfer(store_id, sender_name="Imp S",
                             recipient_name="Imp R")
    return client.delete(f"/api/v2/transfers/{tid}", headers=h)


def _create_batch(client, h, store_id):
    return client.post("/api/v2/batches", headers=h, json={
        "ach_date": "2026-01-01", "company": "Intermex",
        "batch_ref": "IMP-1", "ach_amount": 1.0,
    })


def _create_return_check(client, h, store_id):
    return client.post("/api/v2/return-checks", headers=h, json={
        "bounced_on": "2026-01-01", "customer_name": "Imp",
        "company_name": "Imp Co",
        "amount": 1.0,
    })


def _save_tv_settings(client, h, store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = db.session.get(Store, store_id)
        s.plan = "basic"
        s.addons = "tv_display"
        db.session.commit()
    return client.post("/api/v2/tv-display/settings", headers=h, json={
        "title": "Rates", "subtitle": "", "orientation": "auto",
        "theme": "dark",
    })


_WRITES = [
    pytest.param(_delete_transfer, "delete", (204, 200), id="transfer"),
    pytest.param(_create_batch, "create", (201,), id="batch"),
    pytest.param(_create_return_check, "create_return_check", (201,), id="returncheck"),
    pytest.param(_save_tv_settings, "update_tv_settings", (204,), id="tv"),
]


@pytest.mark.parametrize("write, action, ok", _WRITES)
def test_impersonated_write_names_the_superadmin(
    client, test_store_id, write, action, ok,
):
    uid = _mk_user(test_store_id)
    token = _impersonate(client, uid)
    resp = write(client, _h(token), test_store_id)
    assert resp.status_code in ok, resp.text
    user_id, user_name, _ = _last_row(test_store_id, action)
    assert user_id == uid
    assert user_name.startswith("imp-every-")
    assert "(via superadmin" in user_name


@pytest.mark.parametrize("write, action, ok", _WRITES)
def test_plain_write_has_no_superadmin_suffix(
    client, test_store_id, write, action, ok,
):
    resp = write(client, _h(login_admin(client, test_store_id)),
                 test_store_id)
    assert resp.status_code in ok, resp.text
    _, user_name, _ = _last_row(test_store_id, action)
    assert user_name == "admin@test.com"


class TestMemberSwitch:
    """The store switch of a person who works at several stores loads
    their User row and passes it as ``actor``: the row keeps their name
    and role, and an impersonated session adds the superadmin mark."""

    def _member(self, own_store_id, username):
        from api.Modules.Tenancy.Models import Store, StoreMember, User
        with db_session():
            other = Store(name=f"Imp {username}", slug=f"imp-{username[:12]}",
                          is_active=True)
            db.session.add(other)
            db.session.flush()
            u = User(username=username, email=username, full_name="Multi Store",
                     role="employee", store_id=own_store_id, is_active=True)
            u.set_password("memberpass123")
            db.session.add(u)
            db.session.flush()
            db.session.add(StoreMember(user_id=u.id, store_id=other.id,
                                       role="admin"))
            db.session.commit()
            return u.id, other.id

    def _login(self, client, store_id, username):
        return client.post("/api/v2/auth/login", json={
            "username": username, "password": "memberpass123",
            "store_id": store_id,
        }).get_json()["access_token"]

    def test_member_switch_plain(self, client, test_store_id):
        uid, other = self._member(test_store_id, "mem-plain@x.com")
        token = self._login(client, test_store_id, "mem-plain@x.com")
        resp = client.post("/api/v2/auth/switch-store", headers=_h(token),
                           json={"store_id": other})
        assert resp.status_code == 200, resp.text
        user_id, user_name, role = _last_row(other, "member_switch_store")
        assert (user_id, user_name, role) == (uid, "Multi Store", "employee")

    def test_member_switch_impersonated(self, client, test_store_id):
        uid, other = self._member(test_store_id, "mem-imp@x.com")
        token = _impersonate(client, uid)
        resp = client.post("/api/v2/auth/switch-store", headers=_h(token),
                           json={"store_id": other})
        assert resp.status_code == 200, resp.text
        user_id, user_name, role = _last_row(other, "member_switch_store")
        assert user_id == uid
        assert user_name.startswith("Multi Store (via superadmin")

    def test_member_cannot_enter_a_store_they_do_not_work_at(
        self, client, test_store_id,
    ):
        from api.Modules.Tenancy.Models import Store
        with db_session():
            stranger = Store(name="Imp Stranger", slug="imp-stranger",
                             is_active=True)
            db.session.add(stranger)
            db.session.commit()
            stranger_id = stranger.id
        self._member(test_store_id, "mem-deny@x.com")
        token = self._login(client, test_store_id, "mem-deny@x.com")
        before = _count(stranger_id, "member_switch_store")
        resp = client.post("/api/v2/auth/switch-store", headers=_h(token),
                           json={"store_id": stranger_id})
        assert resp.status_code == 404
        assert _count(stranger_id, "member_switch_store") == before


class TestAuditOperatorActor:
    def test_actor_supplies_id_name_role(self, test_store_id):
        from api.Core.Audit import audit_operator
        from api.Modules.Tenancy.Models import User
        with db_session():
            actor = User(id=987654, username="u@x.com", full_name="Full N",
                         role="admin")
            row = audit_operator(
                db.session, {"sub": "1", "role": "admin"},
                store_id=test_store_id, actor=actor,
                action="probe", target_type="store",
            )
            assert (row.user_id, row.user_name, row.user_role) == (
                987654, "Full N", "admin")
            db.session.rollback()

    def test_actor_keeps_impersonation_mark(self, test_store_id):
        from api.Core.Audit import audit_operator
        from api.Modules.Tenancy.Models import User
        with db_session():
            actor = User(id=987655, username="u2@x.com", full_name="",
                         role="admin")
            row = audit_operator(
                db.session,
                {"sub": "987655", "impersonated_by": 1,
                 "impersonator_name": "Support"},
                store_id=test_store_id, actor=actor,
                action="probe", target_type="store",
            )
            assert row.user_name == "u2@x.com (via superadmin Support)"
            db.session.rollback()


def test_no_controller_writes_operator_audit_around_the_helper():
    """Only ``api/Core/Audit.py`` calls the raw recorder, plus
    three known exceptions: TimeClock (its punch rows name an explicit
    user and use ``operator_display_name``), DineroBook Processor with
    its connect code, and the start's joining of old logins (system
    actors with no claims)."""
    root = Path(__file__).resolve().parents[2] / "api"
    allowed = {
        "Core/Audit.py",
        "Modules/TimeClock/Controllers/__init__.py",
        "Modules/Admin/Services/people_at_start.py",
        "Modules/PosImport/Services/agent.py",
        "Modules/PosImport/Services/pairing.py",
        "Modules/Audit/Services/__init__.py",
        "Modules/Audit/Services/recorder.py",
    }
    offenders = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel in allowed:
            continue
        if "record_operator_action(" in path.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert offenders == [], offenders
    tc = (root / "Modules/TimeClock/Controllers/__init__.py").read_text(encoding="utf-8")
    assert "user_name=operator_display_name(claims)" in tc
