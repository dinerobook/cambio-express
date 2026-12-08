"""Superadmin login controls end the person's sessions the way the
store-admin paths already do (PR #925): a password reset, giving a
saved role from the store page, or a disable leaves no live refresh
row behind, so the old device is signed out on its next call instead
of keeping access. (The Users page's "Change role" went, owner
2026-12-08.)
"""

import pytest

from tests._app import db, db_session
from tests.conftest import login_superadmin
from api.Core.Clock import utc_now


@pytest.fixture
def sa_token(client):
    return login_superadmin(client)


@pytest.fixture
def sa_headers(sa_token):
    return {"Authorization": f"Bearer {sa_token}"}


def _mk_user(store_id, *, role="admin", password="pw12345678"):
    from api.Modules.Tenancy.Models import User
    stamp = utc_now().timestamp()
    with db_session():
        u = User(
            store_id=store_id, role=role, is_active=True,
            username=f"ctl-{role}-{store_id}-{stamp}@test.com",
        )
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        return u.id, u.username


def _login(client, username, store_id, password="pw12345678"):
    r = client.post("/api/v2/auth/login", json={
        "username": username, "password": password, "store_id": store_id,
    })
    assert r.status_code == 200, r.text
    return r.get_json()["access_token"]


def _live_refresh_rows(user_id):
    from api.Modules.Auth.Models import RefreshToken
    with db_session():
        return (
            db.session.query(RefreshToken)
            .filter(RefreshToken.user_id == user_id,
                    RefreshToken.revoked_at.is_(None))
            .count()
        )


class TestSessionsEnd:
    def test_force_password_reset_signs_the_person_out(
        self, client, sa_headers, test_store_id,
    ):
        uid, username = _mk_user(test_store_id)
        _login(client, username, test_store_id)
        assert _live_refresh_rows(uid) == 1
        resp = client.post(
            f"/api/v2/superadmin/users/{uid}/force-password-reset",
            headers=sa_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["temp_password"]
        assert _live_refresh_rows(uid) == 0

    def test_disable_signs_the_person_out(
        self, client, sa_headers, test_store_id,
    ):
        uid, username = _mk_user(test_store_id)
        _login(client, username, test_store_id)
        resp = client.post(
            f"/api/v2/superadmin/users/{uid}/toggle-active",
            headers=sa_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["is_active"] is False
        assert _live_refresh_rows(uid) == 0

    def test_giving_a_store_role_signs_the_person_out(
        self, client, sa_headers, test_store_id,
    ):
        uid, username = _mk_user(test_store_id, role="employee")
        _login(client, username, test_store_id)
        assert _live_refresh_rows(uid) == 1
        made = client.post(
            f"/api/v2/superadmin/stores/{test_store_id}/roles",
            headers=sa_headers,
            json={"name": "Ctl", "matrix": {"transfers": {"read": True}}},
        )
        assert made.status_code == 201, made.text
        resp = client.put(
            f"/api/v2/superadmin/stores/{test_store_id}/users/{uid}/role",
            headers=sa_headers, json={"role_id": made.json()["id"]},
        )
        assert resp.status_code == 200, resp.text
        assert _live_refresh_rows(uid) == 0
