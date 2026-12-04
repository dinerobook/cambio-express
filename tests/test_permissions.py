"""Casbin permission system tests.

Covers the full resolution chain, permission management endpoints,
role boundary enforcement, and edge cases.
"""
from tests._app import db, db_session
from tests.conftest import login_superadmin, login_admin


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


class TestCasbinPermissions:
    """Unit-level tests for the Casbin permission service."""

    def test_superadmin_gets_all_permissions(self):
        from api.Core.Permissions import (
            RBAC_RESOURCES, actions_for, permissions_for,
        )
        perms = permissions_for("superadmin")
        for r in RBAC_RESOURCES:
            for a in actions_for(r):
                assert f"{r}.{a}" in perms

    def test_superadmin_check_always_true(self):
        from api.Core.Permissions import check_permission
        assert check_permission("superadmin", None, "anything", "read") is True
        assert check_permission("superadmin", 999, "fake", "delete") is True

    def test_defaults_returned_when_no_casbin_rules(self):
        from api.Core.Permissions import (
            RBAC_DEFAULTS, permissions_for, _get_enforcer, seed_defaults,
        )
        e = _get_enforcer()
        e.clear_policy()
        e.save_policy()
        e.load_policy()
        # Employee: the Admin follows the store's modules and never
        # reads Casbin (api/Core/Permissions/admin_modules.py).
        perms = permissions_for("employee", store_id=1)
        expected = RBAC_DEFAULTS.get("employee", [])
        for p in expected:
            assert p in perms, f"Expected {p} in permissions"
        seed_defaults()

    def test_global_rules_override_defaults(self):
        from api.Core.Permissions import (
            set_global_permissions, permissions_for, seed_defaults,
            _get_enforcer,
        )
        set_global_permissions("employee", {
            "reports": {"read": True, "create": False, "update": False, "delete": False},
        })
        perms = permissions_for("employee", store_id=1)
        assert "reports.read" in perms
        assert "transfers.read" not in perms
        e = _get_enforcer()
        e.remove_filtered_policy(0, "employee", "global")
        e.save_policy()
        seed_defaults()

    def test_store_override_takes_priority(self):
        from api.Core.Permissions import (
            set_store_permissions, permissions_for, reset_store_to_defaults,
        )
        set_store_permissions(997, "employee", {
            "reports": {"read": True, "create": False, "update": False, "delete": False},
        })
        perms = permissions_for("employee", store_id=997)
        assert "reports.read" in perms
        assert "transfers.read" not in perms
        reset_store_to_defaults(997, "employee")

    def test_check_permission_live(self):
        from api.Core.Permissions import (
            check_permission, set_store_permissions, reset_store_to_defaults,
        )
        assert check_permission("employee", 996, "transfers", "read") is True
        set_store_permissions(996, "employee", {
            "reports": {"read": True, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 996, "transfers", "read") is False
        assert check_permission("employee", 996, "reports", "read") is True
        reset_store_to_defaults(996, "employee")

    def test_reset_falls_back_to_global(self):
        from api.Core.Permissions import (
            set_store_permissions, reset_store_to_defaults,
            check_permission,
        )
        set_store_permissions(995, "employee", {
            "transfers": {"read": False, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 995, "transfers", "read") is False
        reset_store_to_defaults(995, "employee")
        assert check_permission("employee", 995, "transfers", "read") is True

    def test_cross_store_isolation(self):
        from api.Core.Permissions import (
            set_store_permissions, check_permission, reset_store_to_defaults,
        )
        set_store_permissions(994, "employee", {
            "transfers": {"read": False, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 994, "transfers", "read") is False
        assert check_permission("employee", 993, "transfers", "read") is True
        reset_store_to_defaults(994, "employee")

    def test_there_is_no_owner_role(self):
        """No owner role any more (2026-12-04): a stray "owner" row
        resolves to nothing, like any unknown role."""
        from api.Core.Permissions import RBAC_DEFAULTS, permissions_for
        assert "owner" not in RBAC_DEFAULTS
        assert permissions_for("owner", store_id=1) == []

    def test_employee_role_default_permissions(self):
        from api.Core.Permissions import permissions_for
        perms = permissions_for("employee", store_id=1)
        assert "transfers.create" in perms
        assert "transfers.read" in perms
        assert "reports.read" not in perms
        assert "settings.update" not in perms

    def test_permission_matrix_builder(self):
        from api.Core.Permissions import get_permission_matrix
        result = get_permission_matrix(1)
        assert "matrix" in result
        assert "admin" in result["matrix"]
        assert "employee" in result["matrix"]
        assert result["matrix"]["admin"]["transfers"]["read"] is True

    def test_global_matrix_builder(self):
        from api.Core.Permissions import get_global_matrix
        result = get_global_matrix()
        # The Admin follows each store's modules: no global row.
        assert "admin" not in result["matrix"]
        assert "employee" in result["matrix"]
        assert "owner" not in result["matrix"]

    def test_all_permissions_off_persists(self):
        """Setting ALL permissions off should result in zero access,
        not silently fall back to global defaults (sentinel marker)."""
        from api.Core.Permissions import (
            set_store_permissions, check_permission, reset_store_to_defaults,
            RBAC_RESOURCES, RBAC_ACTIONS,
        )
        empty_matrix = {
            r: {a: False for a in RBAC_ACTIONS} for r in RBAC_RESOURCES
        }
        set_store_permissions(992, "employee", empty_matrix)
        for r in RBAC_RESOURCES:
            for a in RBAC_ACTIONS:
                assert check_permission("employee", 992, r, a) is False, \
                    f"employee.{r}.{a} should be False"
        reset_store_to_defaults(992, "employee")

    def test_invalid_resource_ignored_in_write(self):
        from api.Core.Permissions import (
            set_store_permissions, check_permission, reset_store_to_defaults,
        )
        set_store_permissions(991, "employee", {
            "fake_resource": {"read": True, "create": True, "update": True, "delete": True},
            "transfers": {"read": True, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 991, "transfers", "read") is True
        assert check_permission("employee", 991, "fake_resource", "read") is False
        reset_store_to_defaults(991, "employee")

    def test_invalid_action_ignored_in_write(self):
        from api.Core.Permissions import (
            set_store_permissions, check_permission, reset_store_to_defaults,
        )
        set_store_permissions(990, "employee", {
            "transfers": {"read": True, "fake_action": True, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 990, "transfers", "read") is True
        assert check_permission("employee", 990, "transfers", "fake_action") is False
        reset_store_to_defaults(990, "employee")

    def test_permission_check_with_none_store_id(self):
        """No store scope resolves against the global rows / defaults."""
        from api.Core.Permissions import check_permission
        assert check_permission("owner", None, "transfers", "read") is False
        assert check_permission("admin", None, "transfers", "create") is True
        assert check_permission("employee", None, "settings", "delete") is False

    def test_reset_when_no_overrides_exist_is_noop(self):
        """Reset on a store with no overrides should not crash."""
        from api.Core.Permissions import (
            reset_store_to_defaults, check_permission,
        )
        reset_store_to_defaults(989, "employee")
        assert check_permission("employee", 989, "transfers", "read") is True

    def test_set_then_overwrite(self):
        """Saving a matrix twice should replace, not accumulate."""
        from api.Core.Permissions import (
            set_store_permissions, check_permission, reset_store_to_defaults,
        )
        set_store_permissions(988, "employee", {
            "reports": {"read": True, "create": True, "update": True, "delete": True},
        })
        assert check_permission("employee", 988, "reports", "create") is True
        set_store_permissions(988, "employee", {
            "reports": {"read": True, "create": False, "update": False, "delete": False},
        })
        assert check_permission("employee", 988, "reports", "create") is False
        assert check_permission("employee", 988, "reports", "read") is True
        reset_store_to_defaults(988, "employee")

    def test_global_change_does_not_affect_overridden_store(self):
        """A store with overrides should not be affected by global default changes."""
        from api.Core.Permissions import (
            set_store_permissions, set_global_permissions, check_permission,
            reset_store_to_defaults, _get_enforcer, seed_defaults,
        )
        set_store_permissions(987, "employee", {
            "reports": {"read": True, "create": False, "update": False, "delete": False},
        })
        set_global_permissions("employee", {
            "transfers": {"read": True, "create": True, "update": True, "delete": True},
        })
        # Store 987 still has only reports.read; global changes don't leak in
        assert check_permission("employee", 987, "reports", "read") is True
        assert check_permission("employee", 987, "transfers", "read") is False
        # Cleanup
        reset_store_to_defaults(987, "employee")
        e = _get_enforcer()
        e.remove_filtered_policy(0, "employee", "global")
        e.save_policy()
        seed_defaults()


class TestGlobalPermissionUpdate:
    """Integration tests for the superadmin global permissions endpoint."""

    def test_update_and_read_back(self, client, test_store_id):
        token = login_superadmin(client)
        cur = client.get(
            "/api/v2/superadmin/permissions", headers=_headers(token),
        ).get_json()["matrix"]["employee"]
        # Taking View away takes every write with it (the grid is
        # saved coherent, the way the SPA's toggle keeps it).
        cur["transfers"] = {a: False for a in cur["transfers"]}
        resp = client.put(
            "/api/v2/superadmin/permissions",
            json={"matrix": {"employee": cur}},
            headers=_headers(token),
        )
        assert resp.status_code == 200
        matrix = resp.get_json()["matrix"]
        assert matrix["employee"]["transfers"]["read"] is False
        cur["transfers"]["read"] = True
        resp2 = client.put(
            "/api/v2/superadmin/permissions",
            json={"matrix": {"employee": cur}},
            headers=_headers(token),
        )
        assert resp2.get_json()["matrix"]["employee"]["transfers"]["read"] is True


class TestPerStorePermissions:
    """Integration tests for per-store permission overrides."""

    def test_admin_can_read_permissions(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp = client.get(
            "/api/v2/admin/store-permissions",
            headers=_headers(token),
        )
        assert resp.status_code == 200
        assert "matrix" in resp.get_json()

    def test_admin_cannot_edit_admin_role(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {
                "admin": {"transfers": {"read": False, "create": False, "update": False, "delete": False}},
            }},
            headers=_headers(token),
        )
        assert resp.status_code == 403

    def test_admin_can_edit_employee_via_matrix(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp_get = client.get("/api/v2/admin/store-permissions", headers=_headers(token))
        current = resp_get.get_json()["matrix"]["employee"]
        current["transfers"]["create"] = False
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        assert resp.status_code == 200
        assert resp.get_json()["matrix"]["employee"]["transfers"]["create"] is False
        assert resp.get_json()["matrix"]["employee"]["transfers"]["read"] is True

    def test_partial_removal_persists(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp_get = client.get("/api/v2/admin/store-permissions", headers=_headers(token))
        current = resp_get.get_json()["matrix"]["employee"]
        current["transfers"]["create"] = False
        current["transfers"]["update"] = False
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        assert resp.status_code == 200
        m = resp.get_json()["matrix"]
        assert m["employee"]["transfers"]["read"] is True
        assert m["employee"]["transfers"]["create"] is False
        assert m["employee"]["transfers"]["update"] is False

    def test_save_idempotent(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp_get = client.get("/api/v2/admin/store-permissions", headers=_headers(token))
        current = resp_get.get_json()["matrix"]["employee"]
        current["transfers"]["create"] = False
        resp1 = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        resp2 = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        assert resp1.get_json()["matrix"] == resp2.get_json()["matrix"]

    def test_reset_then_edit(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp_get = client.get("/api/v2/admin/store-permissions", headers=_headers(token))
        current = resp_get.get_json()["matrix"]["employee"]
        current["reports"]["read"] = False
        client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        client.post(
            "/api/v2/admin/store-permissions/reset",
            json={"role": "employee"},
            headers=_headers(token),
        )
        resp_get2 = client.get("/api/v2/admin/store-permissions", headers=_headers(token))
        current2 = resp_get2.get_json()["matrix"]["employee"]
        current2["transfers"]["create"] = False
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"employee": current2}},
            headers=_headers(token),
        )
        assert resp.status_code == 200
        m = resp.get_json()["matrix"]
        assert m["employee"]["transfers"]["read"] is True
        assert m["employee"]["transfers"]["create"] is False

    def test_invalid_role_rejected(self, client, test_store_id):
        token = login_admin(client, test_store_id)
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {"superadmin": {"transfers": {"read": False}}}},
            headers=_headers(token),
        )
        assert resp.status_code == 403

    def test_empty_body_is_rejected(self, client, test_store_id):
        """Nothing to save is a 422, not a 200 that audits nothing."""
        token = login_admin(client, test_store_id)
        resp = client.put(
            "/api/v2/admin/store-permissions",
            json={"matrix": {}},
            headers=_headers(token),
        )
        assert resp.status_code == 422


class TestSuperadminPerStorePermissions:

    def test_superadmin_per_store_edit(self, client, test_store_id):
        token = login_superadmin(client)
        resp_get = client.get(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            headers=_headers(token),
        )
        assert resp_get.get_json()["editable_roles"] == ["employee"]
        current = resp_get.get_json()["matrix"]["employee"]
        current["transfers"]["create"] = False
        current["transfers"]["update"] = False
        current["transfers"]["delete"] = False
        resp = client.put(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(token),
        )
        assert resp.status_code == 200
        m = resp.get_json()["matrix"]
        assert m["employee"]["transfers"]["read"] is True
        assert m["employee"]["transfers"]["create"] is False

    def test_the_admin_row_is_not_editable(self, client, test_store_id):
        """The Admin follows the store's modules (owner, 2026-12-04):
        a superadmin edit of the Admin row is refused, and the Admin
        keeps every area of the store's modules."""
        token = login_superadmin(client)
        current = client.get(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            headers=_headers(token),
        ).get_json()["matrix"]["admin"]
        for a in ["create", "read", "update", "delete"]:
            current["transfers"][a] = False
        resp = client.put(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            json={"matrix": {"admin": current}},
            headers=_headers(token),
        )
        assert resp.status_code == 403
        admin_token = login_admin(client, test_store_id)
        resp = client.get(
            f"/api/v2/transfers?store_ids={test_store_id}",
            headers=_headers(admin_token),
        )
        assert resp.status_code == 200

    def test_live_enforcement(self, client, test_store_id):
        """Permission change via superadmin blocks an employee at once."""
        from tests.conftest import login_employee
        from api.Modules.Tenancy.Models import User
        with db_session():
            u = User(store_id=test_store_id, username="live.emp@test.com",
                     role="employee", is_active=True)
            u.set_password("pw12345678")
            db.session.add(u)
            db.session.commit()
        sa_token = login_superadmin(client)
        current = client.get(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            headers=_headers(sa_token),
        ).get_json()["matrix"]["employee"]
        for a in ["create", "read", "update", "delete"]:
            current["transfers"][a] = False
        resp = client.put(
            f"/api/v2/superadmin/stores/{test_store_id}/permissions",
            json={"matrix": {"employee": current}},
            headers=_headers(sa_token),
        )
        assert resp.status_code == 200
        emp_token = login_employee(
            client, test_store_id, "live.emp@test.com", "pw12345678",
        )
        resp = client.get(
            f"/api/v2/transfers?store_ids={test_store_id}",
            headers=_headers(emp_token),
        )
        assert resp.status_code == 403


class TestOverlayHealsNewResources:
    """The owner-reported bug: a store whose permission matrix was
    saved BEFORE a resource existed must still receive that
    resource's default grants (per-resource overlay semantics)."""

    def test_legacy_snapshot_gains_new_resource_defaults(self):
        from api.Core.Permissions import (
            _get_enforcer, check_permission, permissions_for,
            reset_store_to_defaults,
        )
        # Simulate a pre-overlay save: raw rows only, no markers —
        # exactly what set_store_permissions wrote before catalog /
        # day_close / lottery existed.
        # Employee: the Admin follows the store's modules and never
        # reads these rows.
        e = _get_enforcer()
        e.add_policy("employee", "986", "transfers", "read")
        e.add_policy("employee", "986", "reports", "read")
        e.save_policy()
        try:
            perms = permissions_for("employee", store_id=986)
            # Mentioned resources stay governed by the snapshot…
            assert "transfers.read" in perms
            assert "transfers.create" not in perms
            # …but resources the snapshot never mentioned fall back
            # to the role defaults instead of vanishing.
            assert check_permission("employee", 986, "catalog", "read") is True
            assert check_permission("employee", 986, "day_close", "read") is True
            assert check_permission("employee", 986, "lottery", "read") is True
        finally:
            reset_store_to_defaults(986, "employee")

    def test_new_save_freezes_current_resources_explicitly(self):
        from api.Core.Permissions import (
            check_permission, reset_store_to_defaults,
            set_store_permissions,
        )
        # A modern save that grants only reports.read: every other
        # CURRENT resource is explicitly off (markers), so global
        # changes to them don't leak in…
        set_store_permissions(985, "employee", {
            "reports": {"read": True},
        })
        try:
            assert check_permission("employee", 985, "reports", "read") is True
            assert check_permission("employee", 985, "catalog", "read") is False
            assert check_permission("employee", 985, "transfers", "read") is False
        finally:
            reset_store_to_defaults(985, "employee")

    def test_legacy_all_off_sentinel_still_means_no_access(self):
        from api.Core.Permissions import (
            _get_enforcer, _OVERRIDE_SENTINEL, check_permission,
            reset_store_to_defaults,
        )
        e = _get_enforcer()
        e.add_policy("employee", "984", _OVERRIDE_SENTINEL, _OVERRIDE_SENTINEL)
        e.save_policy()
        try:
            assert check_permission(
                "employee", 984, "transfers", "read",
            ) is False
        finally:
            reset_store_to_defaults(984, "employee")
