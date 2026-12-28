"""HTTP integration tests for the subscription add-on switch.

  POST /api/v2/admin/addons/{key}/toggle

Mirrors the legacy /admin/subscription/addons/<key> form handler.
"""
from tests._app import db, db_session


def _login_admin(client, store_id):
    resp = client.post(
        "/api/v2/auth/login",
        json={
            "username": "admin@test.com",
            "password": "testpass123!",
            "store_id": store_id,
        },
    )
    return resp.get_json()["access_token"]


def _set_paid_plan(store_id, plan="basic"):
    """Flip the seeded test store onto a paid plan so the toggle
    endpoint accepts the request (legacy contract: add-ons need
    Basic or Pro)."""
    from api.Modules.Tenancy.Models import Store
    from tests._app import db
    with db_session():
        s = db.session.query(Store).filter_by(id=store_id).first()
        s.plan = plan
        db.session.commit()


# ── Auth ────────────────────────────────────────────────────


def test_toggle_requires_jwt(client):
    resp = client.post("/api/v2/admin/addons/tv_display/toggle")
    assert resp.status_code == 401


# ── List ────────────────────────────────────────────────────


# ── Toggle ──────────────────────────────────────────────────


def test_toggle_409_on_trial_plan(client, test_store_id):
    """Trial stores can't activate add-ons — must subscribe first."""
    token = _login_admin(client, test_store_id)
    resp = client.post(
        "/api/v2/admin/addons/tv_display/toggle",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 409


def test_toggle_404_on_unknown_addon(client, test_store_id):
    _set_paid_plan(test_store_id, "basic")
    token = _login_admin(client, test_store_id)
    resp = client.post(
        "/api/v2/admin/addons/nonexistent_addon/toggle",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404


def test_toggle_flips_addon_state_for_paid_store(client, test_store_id):
    _set_paid_plan(test_store_id, "basic")
    token = _login_admin(client, test_store_id)
    # Toggle on
    resp = client.post(
        "/api/v2/admin/addons/tv_display/toggle",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["addon"]["is_active"] is True
    # Toggle off
    resp = client.post(
        "/api/v2/admin/addons/tv_display/toggle",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["addon"]["is_active"] is False
