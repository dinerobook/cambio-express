"""HTTP integration tests for the Superadmin Controllers.

Mounts at /api/v2/superadmin/*. First slice ships the stores list.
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


def _login_superadmin(client):
    """Wraps the SPA two-step login (password → TOTP exchange)
    using the seeded superadmin's pre-enrolled TOTP secret. See
    tests/conftest.py for the secret + helper definition."""
    from tests.conftest import login_superadmin
    return login_superadmin(client)


# ── Auth gating ─────────────────────────────────────────────


def test_stores_requires_jwt(client):
    resp = client.get("/api/v2/superadmin/stores")
    assert resp.status_code == 401


def test_stores_rejects_admin_role(client, test_store_id):
    token = _login_admin(client, test_store_id)
    resp = client.get(
        "/api/v2/superadmin/stores",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


# ── Happy paths ─────────────────────────────────────────────


def test_stores_returns_seeded_test_store(client, test_store_id):
    token = _login_superadmin(client)
    resp = client.get(
        "/api/v2/superadmin/stores",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["total"] >= 1
    slugs = {r["slug"] for r in body["rows"]}
    assert "test-store" in slugs
    seeded = next(r for r in body["rows"] if r["slug"] == "test-store")
    assert seeded["plan"] == "trial"
    assert seeded["is_active"] is True
    assert seeded["store_id"] == test_store_id


def test_stores_lists_multiple_in_created_desc(client, test_store_id):
    """Creation order — newest first."""
    from api.Modules.Tenancy.Models import Store
    from tests._app import db
    with db_session():
        db.session.add(Store(name="Alpha", slug="alpha", plan="basic"))
        db.session.add(Store(name="Beta",  slug="beta",  plan="pro"))
        db.session.commit()
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/superadmin/stores",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    slugs = [r["slug"] for r in body["rows"]]
    # newest first; the two we just inserted should both appear after
    # the seeded test-store row was created (test-store is older).
    assert "alpha" in slugs
    assert "beta" in slugs
    assert slugs.index("beta") < slugs.index("test-store")
    assert slugs.index("alpha") < slugs.index("test-store")


def test_stores_includes_billing_and_retention_fields(client, test_store_id):
    """Confirm the response carries the fields the UI needs to
    render the trial/billing/retention cells without a follow-up
    fetch."""
    _ = test_store_id
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/superadmin/stores",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    row = body["rows"][0]
    assert {
        "store_id", "name", "slug", "email", "phone", "plan",
        "billing_cycle", "is_active", "created_at",
        "trial_ends_at", "grace_ends_at", "data_retention_until",
        "stripe_customer_id", "stripe_subscription_id",
    } == set(row.keys())


# ── /superadmin/audit-log ────────────────────────────────────


def _seed_audit(action="extend_trial", target_type="store", target_id="42",
                details="", admin_name="Super Admin"):
    from api.Modules.Audit.Models import SuperadminAuditLog
    from tests._app import db
    row = SuperadminAuditLog(
        admin_id=None, admin_name=admin_name,
        action=action, target_type=target_type, target_id=target_id,
        details=details,
    )
    db.session.add(row); db.session.commit()
    return row.id


def test_audit_log_requires_jwt(client):
    resp = client.get("/api/v2/superadmin/audit-log")
    assert resp.status_code == 401


def test_audit_log_rejects_admin_role(client, test_store_id):
    token = _login_admin(client, test_store_id)
    resp = client.get(
        "/api/v2/superadmin/audit-log",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403


def test_audit_log_returns_paginated_envelope(client):
    with db_session():
        for i in range(3):
            _seed_audit(action=f"act_{i}")
    token = _login_superadmin(client)
    resp = client.get(
        "/api/v2/superadmin/audit-log",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert set(body.keys()) == {
        "rows", "total", "page", "per_page", "total_pages",
    }
    assert body["total"] == 3
    assert body["page"] == 1
    assert body["per_page"] == 50
    assert body["total_pages"] == 1


def test_audit_log_orders_newest_first(client):
    with db_session():
        oldest = _seed_audit(action="oldest")
        newest = _seed_audit(action="newest")
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/superadmin/audit-log",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    ids = [r["id"] for r in body["rows"]]
    assert ids[0] == newest
    assert ids[-1] == oldest


def test_audit_log_filters_by_action(client):
    with db_session():
        _seed_audit(action="extend_trial")
        _seed_audit(action="comp_plan")
        _seed_audit(action="extend_trial")
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/superadmin/audit-log?action=extend",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    assert body["total"] == 2
    assert all("extend" in r["action"] for r in body["rows"])


def test_audit_log_pagination(client):
    with db_session():
        for i in range(5):
            _seed_audit(action=f"act_{i}")
    token = _login_superadmin(client)
    body = client.get(
        "/api/v2/superadmin/audit-log?page=2&per_page=2",
        headers={"Authorization": f"Bearer {token}"},
    ).get_json()
    assert body["total"] == 5
    assert body["page"] == 2
    assert body["total_pages"] == 3
    assert len(body["rows"]) == 2


def _audit_rows(client, query=""):
    token = _login_superadmin(client)
    resp = client.get(
        f"/api/v2/superadmin/audit-log{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.get_json()["rows"]


def test_audit_log_search_reads_like_a_person(client):
    """M5: the box matches who did it, the details, the target and
    the action with a space for "_"."""
    with db_session():
        _seed_audit(action="disable_user", target_type="user", target_id="7",
                    details="User maria", admin_name="Sara Staff")
        _seed_audit(action="extend_trial", target_id="42", details="Corner Mart")
        _seed_audit(action="comp_plan", target_type="store", target_id="99")
    by = lambda q: {r["action"] for r in _audit_rows(client, q)}  # noqa: E731
    assert by("?q=disable+user") == {"disable_user"}
    assert by("?q=sara") == {"disable_user"}
    assert by("?q=corner") == {"extend_trial"}
    assert by("?q=99") == {"comp_plan"}
    assert by("?q=user") >= {"disable_user"}
    # The page sends the slugs whose words (here Spanish) hold the
    # search: "desactivado" names disable_user in the reader's words.
    assert by("?q=desactivado&actions=disable_user,disable_store") == {"disable_user"}
    assert by("?q=desactivado") == set()


def test_audit_log_names_its_targets_and_fixes_old_user_rows(client, test_store_id):
    """M5: a login action written before 2026-12-17 said target
    "store" with the login's id; the log reads it as the login, by
    username, with its store for the link."""
    from api.Modules.Tenancy.Models import Store, User
    with db_session():
        user = db.session.query(User).filter_by(store_id=test_store_id, role="admin").first()
        uid, uname = user.id, user.username
        store_name = db.session.get(Store, test_store_id).name
        _seed_audit(action="disable_user", target_type="store", target_id=str(uid))
        _seed_audit(action="extend_trial", target_type="store", target_id=str(test_store_id))
        _seed_audit(action="maintenance_mode_toggle", target_type="store", target_id="platform")
    rows = {r["action"]: r for r in _audit_rows(client)}
    assert rows["disable_user"]["target_type"] == "user"
    assert rows["disable_user"]["target_name"] == uname
    assert rows["disable_user"]["target_store_id"] == test_store_id
    assert rows["extend_trial"]["target_type"] == "store"
    assert rows["extend_trial"]["target_name"] == store_name
    assert rows["maintenance_mode_toggle"]["target_type"] == "platform"


def test_audit_log_names_a_store_switch_by_label_and_store(client, test_store_id):
    """A store switch row reads "<switch label> · <store>", not
    "#fuel_book:<id>" (browser pass 2, 2026-12-18); an unknown flag
    falls back to its key."""
    from api.Modules.Billing.Models import FeatureFlag
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store_name = db.session.get(Store, test_store_id).name
        if not db.session.query(FeatureFlag).filter_by(key="audit_switch_x").first():
            db.session.add(FeatureFlag(key="audit_switch_x", label="Switch X"))
            db.session.commit()
        _seed_audit(action="set_feature_override", target_type="feature_flag",
                    target_id=f"audit_switch_x:{test_store_id}")
        _seed_audit(action="clear_feature_override", target_type="feature_flag",
                    target_id=f"no_such_flag:{test_store_id}")
    rows = {r["action"]: r for r in _audit_rows(client)}
    assert rows["set_feature_override"]["target_name"] == f"Switch X · {store_name}"
    assert rows["set_feature_override"]["target_store_id"] == test_store_id
    assert rows["clear_feature_override"]["target_name"] == f"no_such_flag · {store_name}"


def test_user_actions_now_record_a_user_target(client, test_store_id):
    from api.Modules.Audit.Models import SuperadminAuditLog
    from api.Modules.Tenancy.Models import User
    with db_session():
        uid = db.session.query(User).filter_by(store_id=test_store_id, role="admin").first().id
    token = _login_superadmin(client)
    resp = client.post(
        f"/api/v2/superadmin/users/{uid}/revoke-sessions",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    with db_session():
        row = db.session.query(SuperadminAuditLog).filter_by(action="revoke_user_sessions").one()
        assert (row.target_type, row.target_id) == ("user", str(uid))
