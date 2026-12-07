"""The tickets-only team member: a staff login with the Support role.

There is no "support" role any more (owner, 2026-12-05: one Users
page, the team made in one place). Every old support login becomes
staff with a staff role holding Tickets view and reply at boot
(``api/Modules/Staff/Services/support_conversion.py``). Pinned here:

  1. **Conversion** — role, grants, audit row, sessions ended, a
     no-op once none is left, one shared role, a taken name.
  2. **Login** — password only (no TOTP hop) and the 7-day refresh
     chain, unchanged from the support role.
  3. **Scope** — full access to tickets, 403 everywhere else on the
     platform surface; the old create route is gone.
  4. **Claiming** — the same claim / release rules.
  5. **Ticket emails** — the superadmin and every staff login whose
     role shows Tickets, nobody else.
"""
import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin


SUPPORT_PASSWORD = "supportpass123!"


@pytest.fixture
def sa_headers(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


@pytest.fixture
def admin_headers(client):
    with db_session():
        from api.Modules.Tenancy.Models import Store
        store_id = db.session.query(Store).first().id
    return {"Authorization": f"Bearer {login_admin(client, store_id)}"}


def _old_support_row(username="support-ana", full_name="Ana Support"):
    """A login as the removed POST /superadmin/platform-users made it."""
    with db_session():
        from api.Modules.Tenancy.Models import User
        user = User(
            username=username, full_name=full_name,
            email=f"{username}@example.com", role="support",
            store_id=None, is_active=True,
        )
        user.set_password(SUPPORT_PASSWORD)
        db.session.add(user)
        db.session.commit()
        return int(user.id)


def _convert():
    with db_session():
        from api.Modules.Staff.Services.support_conversion import (
            convert_support_to_staff,
        )
        return convert_support_to_staff(db.session)


def _support_login(username="support-ana", full_name="Ana Support"):
    uid = _old_support_row(username, full_name)
    assert uid in _convert()
    return uid


def _login_support(client, username="support-ana"):
    resp = client.post(
        "/api/v2/auth/login",
        json={
            "username": username, "password": SUPPORT_PASSWORD,
            "store_id": None,
        },
    )
    assert resp.status_code == 200, resp.get_json()
    body = resp.json()
    # Password-only: no TOTP hop, as before.
    assert not body.get("requires_totp")
    assert body["role"] == "staff"
    return body


def _make_ticket(client, headers, subject="Support-role test"):
    resp = client.post("/api/v2/tickets", headers=headers, json={
        "category": "question", "subject": subject, "body": "Help please.",
    })
    assert resp.status_code == 201
    return resp.json()["ticket"]["id"]


class TestConversion:
    def test_support_login_becomes_staff_with_tickets_role(self):
        uid = _support_login()
        with db_session():
            from api.Modules.Audit.Models import SuperadminAuditLog
            from api.Modules.Staff.Models import StaffRole
            from api.Modules.Tenancy.Models import User
            row = db.session.get(User, uid)
            assert row.role == "staff"
            assert row.store_id is None
            assert row.is_active is True
            assert row.check_password(SUPPORT_PASSWORD)
            role = db.session.get(StaffRole, row.staff_role_id)
            assert role.name == "Support"
            assert {(g.area, g.action) for g in role.grants} == {
                ("sa_tickets", "read"), ("sa_tickets", "update"),
            }
            audit = (
                db.session.query(SuperadminAuditLog)
                .filter_by(action="convert_support_to_staff", target_id=str(uid))
                .first()
            )
            assert audit is not None
            assert "support -> staff" in audit.details

    def test_nothing_left_is_a_no_op(self):
        _support_login()
        assert _convert() == []

    def test_logins_share_one_role(self):
        a = _old_support_row("support-a")
        b = _old_support_row("support-b")
        assert set(_convert()) == {a, b}
        with db_session():
            from api.Modules.Tenancy.Models import User
            assert (
                db.session.get(User, a).staff_role_id
                == db.session.get(User, b).staff_role_id
            )

    def test_an_existing_role_with_the_same_boxes_is_reused(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/staff-roles", headers=sa_headers,
            json={"name": "Help desk", "grants": [
                "sa_tickets.read",
                "sa_tickets.update",
            ]},
        )
        assert resp.status_code == 201, resp.text
        role_id = resp.get_json()["role"]["id"]
        uid = _support_login()
        with db_session():
            from api.Modules.Tenancy.Models import User
            assert db.session.get(User, uid).staff_role_id == role_id

    def test_a_taken_name_gets_another(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/staff-roles", headers=sa_headers,
            json={"name": "Support", "grants": [
                "sa_stores.read",
            ]},
        )
        assert resp.status_code == 201, resp.text
        uid = _support_login()
        with db_session():
            from api.Modules.Staff.Models import StaffRole
            from api.Modules.Tenancy.Models import User
            role = db.session.get(StaffRole, db.session.get(User, uid).staff_role_id)
            assert role.name == "Support tickets"

    def test_open_sessions_end(self, client):
        uid = _old_support_row()
        client.post(
            "/api/v2/auth/login",
            json={"username": "support-ana", "password": SUPPORT_PASSWORD,
                  "store_id": None},
        )
        _convert()
        with db_session():
            from api.Modules.Auth.Models import RefreshToken
            live = (
                db.session.query(RefreshToken)
                .filter_by(user_id=uid, revoked_at=None)
                .count()
            )
            assert live == 0

    def test_the_team_tab_lists_the_converted_login(self, client, sa_headers):
        _support_login()
        staff = client.get("/api/v2/superadmin/staff", headers=sa_headers).get_json()["staff"]
        row = next(s for s in staff if s["username"] == "support-ana")
        assert row["role_name"] == "Support"


class TestLoginAndExpiry:
    def test_password_only_login_carries_tickets(self, client):
        _support_login()
        body = _login_support(client)
        perms = body.get("permissions") or []
        assert "sa_tickets.read" in perms
        assert "sa_tickets.update" in perms

    def test_refresh_chain_is_seven_days(self, client):
        """The refresh row expires 7 days after login — and reuse()
        never extends it, so that IS the absolute window."""
        from datetime import timedelta
        uid = _support_login("support-ttl")
        _login_support(client, "support-ttl")
        with db_session():
            from api.Modules.Auth.Models import RefreshToken
            row = (
                db.session.query(RefreshToken)
                .filter_by(user_id=uid)
                .order_by(RefreshToken.id.desc())
                .first()
            )
            assert row is not None
            lifetime = row.expires_at - row.created_at
            assert lifetime == timedelta(days=7)

    def test_admin_refresh_chain_stays_fourteen_days(
        self, client, admin_headers,
    ):
        from datetime import timedelta
        with db_session():
            from api.Modules.Auth.Models import RefreshToken
            row = (
                db.session.query(RefreshToken)
                .order_by(RefreshToken.id.desc())
                .first()
            )
            assert row is not None
            assert row.expires_at - row.created_at == timedelta(days=14)


class TestScope:
    @pytest.fixture
    def support_headers(self, client):
        _support_login("support-scope")
        body = _login_support(client, "support-scope")
        return {"Authorization": f"Bearer {body['access_token']}"}

    def test_support_sees_all_tickets(
        self, client, admin_headers, support_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        resp = client.get("/api/v2/tickets/all", headers=support_headers)
        assert resp.status_code == 200
        assert any(t["id"] == tid for t in resp.json()["tickets"])
        # The bare /tickets list delegates to /all for platform staff.
        resp = client.get("/api/v2/tickets", headers=support_headers)
        assert resp.status_code == 200

    def test_support_reply_is_staff_and_audited(
        self, client, admin_headers, support_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/messages", headers=support_headers,
            json={"body": "Support here, looking into it."},
        )
        assert resp.status_code == 201
        thread = client.get(
            f"/api/v2/tickets/{tid}/messages", headers=admin_headers,
        ).json()
        assert thread["messages"][-1]["author_kind"] == "staff"
        detail = client.get(
            f"/api/v2/tickets/{tid}", headers=admin_headers,
        ).json()["ticket"]
        assert detail["admin_reply"] == "Support here, looking into it."
        with db_session():
            from api.Modules.Audit.Models import SuperadminAuditLog
            row = (
                db.session.query(SuperadminAuditLog)
                .filter_by(
                    action="reply_support_ticket", target_id=str(tid),
                )
                .first()
            )
            assert row is not None

    def test_support_can_update_status(
        self, client, admin_headers, support_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        resp = client.put(
            f"/api/v2/tickets/{tid}", headers=support_headers,
            json={"status": "in_progress"},
        )
        assert resp.status_code == 200
        assert resp.json()["ticket"]["status"] == "in_progress"

    def test_support_blocked_from_superadmin_surface(
        self, client, support_headers,
    ):
        for path in (
            "/api/v2/superadmin/stores",
            "/api/v2/superadmin/users",
            "/api/v2/superadmin/audit-log",
        ):
            assert client.get(
                path, headers=support_headers,
            ).status_code == 403, path

    def test_the_old_create_route_is_gone(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/platform-users", headers=sa_headers,
            json={"username": "support-two", "password": SUPPORT_PASSWORD},
        )
        assert resp.status_code in (404, 405)

    def test_support_cannot_create_tickets(self, client, support_headers):
        """No store scope → no ticket creation (support answers
        tickets, it doesn't file them)."""
        resp = client.post(
            "/api/v2/tickets", headers=support_headers,
            json={
                "category": "question", "subject": "x", "body": "y",
            },
        )
        assert resp.status_code in (400, 403)


class TestClaiming:
    @pytest.fixture
    def support_headers(self, client):
        _support_login("support-claim")
        body = _login_support(client, "support-claim")
        return {"Authorization": f"Bearer {body['access_token']}"}

    @pytest.fixture
    def support2_headers(self, client):
        _support_login("support-claim2", "Bo Support")
        body = _login_support(client, "support-claim2")
        return {"Authorization": f"Bearer {body['access_token']}"}

    def test_claim_marks_owner_and_audits(
        self, client, admin_headers, support_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/claim", headers=support_headers,
        )
        assert resp.status_code == 200
        t = resp.json()["ticket"]
        assert t["assigned_to_name"] == "Ana Support"
        assert t["assigned_to_user_id"] is not None
        with db_session():
            from api.Modules.Audit.Models import SuperadminAuditLog
            row = (
                db.session.query(SuperadminAuditLog)
                .filter_by(
                    action="claim_support_ticket", target_id=str(tid),
                )
                .first()
            )
            assert row is not None

    def test_support_cannot_steal_claim(
        self, client, admin_headers, support_headers, support2_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        client.post(f"/api/v2/tickets/{tid}/claim", headers=support_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/claim", headers=support2_headers,
        )
        assert resp.status_code == 409

    def test_superadmin_can_reassign(
        self, client, admin_headers, support_headers, sa_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        client.post(f"/api/v2/tickets/{tid}/claim", headers=support_headers)
        resp = client.post(f"/api/v2/tickets/{tid}/claim", headers=sa_headers)
        assert resp.status_code == 200

    def test_release_own_claim(self, client, admin_headers, support_headers):
        tid = _make_ticket(client, admin_headers)
        client.post(f"/api/v2/tickets/{tid}/claim", headers=support_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/release", headers=support_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["ticket"]["assigned_to_user_id"] is None

    def test_release_unclaimed_is_409(
        self, client, admin_headers, support_headers,
    ):
        tid = _make_ticket(client, admin_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/release", headers=support_headers,
        )
        assert resp.status_code == 409

    def test_store_admin_cannot_claim(self, client, admin_headers):
        tid = _make_ticket(client, admin_headers)
        resp = client.post(
            f"/api/v2/tickets/{tid}/claim", headers=admin_headers,
        )
        assert resp.status_code == 403


class TestNotificationRecipients:
    def _names(self):
        with db_session():
            from api.Modules.Notifications.Services.ticket_updates import (
                platform_recipients,
            )
            return {u.username for u in platform_recipients(db.session)}

    def test_converted_support_joins_platform_recipients(self):
        _support_login("support-notify")
        with db_session():
            from api.Modules.Tenancy.Models import User
            sa = db.session.query(User).filter_by(role="superadmin").first()
            sa.email = "owner@platform.test"
            sa_name = sa.username
            db.session.commit()
        names = self._names()
        assert "support-notify" in names
        assert sa_name in names

    def test_staff_without_tickets_hear_nothing(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/staff-roles", headers=sa_headers,
            json={"name": "Stores only", "grants": [
                "sa_stores.read",
            ]},
        )
        role_id = resp.get_json()["role"]["id"]
        resp = client.post(
            "/api/v2/superadmin/staff", headers=sa_headers,
            json={"full_name": "Sam",
                  "email": "sam@staff.test", "password": SUPPORT_PASSWORD,
                  "role_id": role_id},
        )
        assert resp.status_code == 201, resp.text
        # A staff login signs in with its email (owner, 2026-12-06).
        assert "sam@staff.test" not in self._names()

    def test_a_switched_off_login_hears_nothing(self):
        uid = _support_login("support-off")
        with db_session():
            from api.Modules.Tenancy.Models import User
            db.session.get(User, uid).is_active = False
            db.session.commit()
        assert "support-off" not in self._names()


def test_the_users_list_holds_store_logins_only(client, sa_headers):
    """The Users page's Stores tab: no superadmin, no staff row,
    even for the superadmin (the team is on the Team tab)."""
    _support_login("support-hidden")
    resp = client.get(
        "/api/v2/superadmin/users?per_page=200", headers=sa_headers,
    )
    assert resp.status_code == 200
    roles = {r["role"] for r in resp.get_json()["rows"]}
    assert roles <= {"admin", "employee", "accountant"}
    assert roles
