"""Tests for Tier 2 superadmin features: billing overview, email log,
store deep-drill, change-role action."""
import pytest
from tests._app import db, db_session
from tests.conftest import login_superadmin


@pytest.fixture
def sa_token(client):
    return login_superadmin(client)


@pytest.fixture
def sa_headers(sa_token):
    return {"Authorization": f"Bearer {sa_token}"}


class TestBillingOverview:
    def test_returns_billing_data(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/billing-overview", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "expiring_soon" in data
        assert "in_grace" in data
        assert "retention_queue" in data
        assert "recent_cancels" in data
        assert "webhook_stats" in data
        assert isinstance(data["expiring_soon"], list)

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/billing-overview")
        assert resp.status_code in (401, 403)


class TestEmailLog:
    def test_returns_email_log(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/email-log", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "rows" in data
        assert "total" in data
        assert "page" in data
        assert "total_pages" in data
        assert "suppressed" in data

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/email-log")
        assert resp.status_code in (401, 403)

    def test_pagination(self, client, sa_headers):
        resp = client.get(
            "/api/v2/superadmin/email-log?page=1&per_page=10",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["page"] == 1


class TestStoreDrill:
    def test_returns_store_data(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import Store
            store = db.session.query(Store).first()
            assert store is not None
            store_id = store.id
        resp = client.get(
            f"/api/v2/superadmin/stores/{store_id}/drill",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["store"]["id"] == store_id
        assert "team" in data
        # The store's own data (roster, transfers, activity) is read by
        # signing in as the store, not from the platform page.
        assert "roster" not in data
        assert "recent_transfers" not in data
        assert "stats_30d" in data
        assert "transfer_count" in data["stats_30d"]
        assert "volume" in data["stats_30d"]

    def test_404_for_missing_store(self, client, sa_headers):
        resp = client.get(
            "/api/v2/superadmin/stores/99999/drill",
            headers=sa_headers,
        )
        assert resp.status_code == 404

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/stores/1/drill")
        assert resp.status_code in (401, 403)


class TestChangeRole:
    def test_change_role(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            user = db.session.query(User).filter(
                User.role.in_(["employee", "admin"]),
                User.store_id.isnot(None),
            ).first()
            if user is None:
                pytest.skip("No store user in test DB")
            user_id = user.id
            original_role = user.role

        new_role = "admin" if original_role == "employee" else "employee"
        resp = client.post(
            f"/api/v2/superadmin/users/{user_id}/change-role",
            headers=sa_headers,
            json={"role": new_role},
        )
        assert resp.status_code == 200
        assert resp.json()["role"] == new_role

        # Restore original role
        client.post(
            f"/api/v2/superadmin/users/{user_id}/change-role",
            headers=sa_headers,
            json={"role": original_role},
        )

    def test_cannot_change_superadmin_role(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            sa = db.session.query(User).filter_by(role="superadmin").first()
            sa_id = sa.id
        resp = client.post(
            f"/api/v2/superadmin/users/{sa_id}/change-role",
            headers=sa_headers,
            json={"role": "admin"},
        )
        assert resp.status_code == 403

    def test_invalid_role_rejected(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            user = db.session.query(User).filter(
                User.role != "superadmin", User.store_id.isnot(None),
            ).first()
            if user is None:
                pytest.skip("No non-superadmin user")
            user_id = user.id
        resp = client.post(
            f"/api/v2/superadmin/users/{user_id}/change-role",
            headers=sa_headers,
            json={"role": "hacker"},
        )
        assert resp.status_code == 422

    def test_requires_superadmin(self, client):
        resp = client.post(
            "/api/v2/superadmin/users/1/change-role",
            json={"role": "admin"},
        )
        assert resp.status_code in (401, 403)


class TestToggleActive:
    def test_toggle_user(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            user = db.session.query(User).filter(
                User.role != "superadmin", User.store_id.isnot(None),
            ).first()
            if user is None:
                pytest.skip("No store user")
            user_id = user.id
            was_active = user.is_active
        resp = client.post(
            f"/api/v2/superadmin/users/{user_id}/toggle-active",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["is_active"] == (not was_active)
        # Restore
        client.post(
            f"/api/v2/superadmin/users/{user_id}/toggle-active",
            headers=sa_headers,
        )

    def test_cannot_disable_superadmin(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            sa = db.session.query(User).filter_by(role="superadmin").first()
            sa_id = sa.id
        resp = client.post(
            f"/api/v2/superadmin/users/{sa_id}/toggle-active",
            headers=sa_headers,
        )
        assert resp.status_code == 403


class TestForcePasswordReset:
    def test_resets_password(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            user = db.session.query(User).filter(
                User.role != "superadmin", User.store_id.isnot(None),
            ).first()
            if user is None:
                pytest.skip("No store user")
            user_id = user.id
        resp = client.post(
            f"/api/v2/superadmin/users/{user_id}/force-password-reset",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert len(data["temp_password"]) > 8

    def test_cannot_reset_superadmin(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            sa = db.session.query(User).filter_by(role="superadmin").first()
            sa_id = sa.id
        resp = client.post(
            f"/api/v2/superadmin/users/{sa_id}/force-password-reset",
            headers=sa_headers,
        )
        assert resp.status_code == 403


class TestImpersonate:
    def test_impersonate_returns_token(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            user = db.session.query(User).filter(
                User.role != "superadmin", User.store_id.isnot(None),
            ).first()
            if user is None:
                pytest.skip("No store user")
            user_id = user.id
            username = user.username
        resp = client.post(
            f"/api/v2/superadmin/impersonate/{user_id}",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "token" in data
        assert data["user"]["username"] == username

    def test_cannot_impersonate_superadmin(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import User
            sa = db.session.query(User).filter_by(role="superadmin").first()
            sa_id = sa.id
        resp = client.post(
            f"/api/v2/superadmin/impersonate/{sa_id}",
            headers=sa_headers,
        )
        assert resp.status_code == 403

    def test_404_for_missing_user(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/impersonate/99999",
            headers=sa_headers,
        )
        assert resp.status_code == 404


class TestPermissions:
    def test_get_permissions_matrix(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/permissions", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "roles" in data
        assert "resources" in data
        assert "actions" in data
        assert "matrix" in data
        # The Admin follows each store's modules: no global row.
        assert "admin" not in data["matrix"]
        assert data["roles"] == ["employee"]
        assert "employee" in data["matrix"]
        assert "owner" not in data["matrix"]

    def test_update_permissions(self, client, sa_headers):
        cur = client.get(
            "/api/v2/superadmin/permissions", headers=sa_headers,
        ).json()["matrix"]["employee"]
        cur["settings"]["delete"] = True
        resp = client.put(
            "/api/v2/superadmin/permissions",
            headers=sa_headers, json={"matrix": {"employee": cur}},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["matrix"]["employee"]["settings"]["delete"] is True
        # Revert
        cur["settings"]["delete"] = False
        client.put(
            "/api/v2/superadmin/permissions",
            headers=sa_headers, json={"matrix": {"employee": cur}},
        )

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/permissions")
        assert resp.status_code in (401, 403)


class TestDashboard:
    def test_returns_dashboard_data(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/dashboard", headers=sa_headers)
        assert resp.status_code == 200
        # The five store counts and nothing else: revenue, signups,
        # churn, volume and activity left the dashboard (2026-12-04).
        assert set(resp.json()) == {
            "total_stores", "active_count", "trial_count",
            "paid_count", "inactive_count",
        }

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/dashboard")
        assert resp.status_code in (401, 403)


class TestSystemHealth:
    def test_returns_health_data(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/system-health", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "db" in data
        assert "stripe" in data
        assert "email" in data
        assert "queue" in data
        assert "env" in data
        assert data["db"]["ok"] is True

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/system-health")
        assert resp.status_code in (401, 403)


class TestMaintenanceMode:
    def test_get_maintenance(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/maintenance", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "enabled" in data
        assert "message" in data

    def test_toggle_maintenance(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/maintenance",
            headers=sa_headers,
            json={"enabled": True, "message": "Test maintenance"},
        )
        assert resp.status_code == 200
        assert resp.json()["enabled"] is True
        # Turn it off
        client.post(
            "/api/v2/superadmin/maintenance",
            headers=sa_headers,
            json={"enabled": False, "message": ""},
        )

    def test_public_status_endpoint(self, client):
        resp = client.get("/api/v2/maintenance-status")
        assert resp.status_code == 200
        assert "enabled" in resp.json()

    def test_requires_superadmin(self, client):
        resp = client.post("/api/v2/superadmin/maintenance", json={"enabled": True})
        assert resp.status_code in (401, 403)


class TestUserList:
    def test_list_users(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/users", headers=sa_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "rows" in data
        assert "total" in data
        assert data["total"] > 0

    def test_search_filter(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/users?q=admin", headers=sa_headers)
        assert resp.status_code == 200

    def test_role_filter(self, client, sa_headers):
        resp = client.get("/api/v2/superadmin/users?role=superadmin", headers=sa_headers)
        assert resp.status_code == 200
        for row in resp.json()["rows"]:
            assert row["role"] == "superadmin"

    def test_requires_superadmin(self, client):
        resp = client.get("/api/v2/superadmin/users")
        assert resp.status_code in (401, 403)


class TestBulkAction:
    def test_bulk_enable(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import Store
            store = db.session.query(Store).first()
            store_id = store.id
        resp = client.post(
            "/api/v2/superadmin/bulk-action",
            headers=sa_headers,
            json={"store_ids": [store_id], "action": "enable"},
        )
        assert resp.status_code == 200
        assert resp.json()["count"] == 1

    def test_invalid_action(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/bulk-action",
            headers=sa_headers,
            json={"store_ids": [1], "action": "delete"},
        )
        assert resp.status_code == 422

    def test_empty_store_ids(self, client, sa_headers):
        resp = client.post(
            "/api/v2/superadmin/bulk-action",
            headers=sa_headers,
            json={"store_ids": [], "action": "enable"},
        )
        assert resp.status_code == 422

    def test_requires_superadmin(self, client):
        resp = client.post("/api/v2/superadmin/bulk-action",
                           json={"store_ids": [1], "action": "enable"})
        assert resp.status_code in (401, 403)


class TestExtendTrial:
    def test_extend_trial(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import Store
            store = db.session.query(Store).filter(Store.plan == "trial").first()
            if store is None:
                pytest.skip("No trial store")
            store_id = store.id
        resp = client.post(
            f"/api/v2/superadmin/stores/{store_id}/extend-trial",
            headers=sa_headers,
            json={"days": 7},
        )
        assert resp.status_code == 200
        assert "trial_ends_at" in resp.json()

    def test_requires_superadmin(self, client):
        resp = client.post("/api/v2/superadmin/stores/1/extend-trial",
                           json={"days": 7})
        assert resp.status_code in (401, 403)


class TestToggleStoreActive:
    def test_toggle_store(self, client, sa_headers):
        with db_session():
            from api.Modules.Tenancy.Models import Store
            store = db.session.query(Store).first()
            store_id = store.id
            was_active = store.is_active
        resp = client.post(
            f"/api/v2/superadmin/stores/{store_id}/toggle-active",
            headers=sa_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["is_active"] == (not was_active)
        # Restore
        client.post(
            f"/api/v2/superadmin/stores/{store_id}/toggle-active",
            headers=sa_headers,
        )
