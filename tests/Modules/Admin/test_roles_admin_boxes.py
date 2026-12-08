"""Nobody at a store is given more than the store's Admin holds.

Owner, 2026-12-06: "role banate waqt srif admin ke hi permission
dikhen gay". The Admin follows the store's modules
(``admin_modules.admin_grants``), so a saved role, the Employee row and
a person's own grid never get a box of a module the store does not
have. What a role or person ALREADY had stays: a module switched off
and on again loses nothing (``ranks.grants_beyond_admin(kept=...)``).

The test store is MSB only, so Lottery (Retail) is a box its Admin
does not hold.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _admin_has(store_id, resource, action):
    from api.Core.Permissions import RBAC_RESOURCES
    from api.Core.Permissions.admin_modules import admin_grants
    return (resource, action) in admin_grants(int(store_id), RBAC_RESOURCES)


def _employee(store_id, username):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, full_name=username,
                 email=username, role="employee", is_active=True)
        u.set_password("pw12345678")
        db.session.add(u)
        db.session.commit()
        return u.id


def test_the_test_store_admin_has_no_lottery(test_store_id):
    assert _admin_has(test_store_id, "transfers", "read")
    assert not _admin_has(test_store_id, "lottery", "read")


def test_roles_list_carries_the_admins_boxes(client, test_store_id):
    tok = login_admin(client, test_store_id)
    body = client.get("/api/v2/admin/roles", headers=_h(tok)).get_json()
    assert "transfers.read" in body["admin_grants"]
    assert "lottery.read" not in body["admin_grants"]


def test_a_new_role_gets_only_the_admins_boxes(client, test_store_id):
    from api.Modules.Tenancy.Models import StoreRole
    tok = login_admin(client, test_store_id)
    r = client.post(
        "/api/v2/admin/roles", headers=_h(tok),
        json={"name": "Lotto", "matrix": {"lottery": {"read": True}}},
    )
    assert r.status_code == 403, r.text
    assert "lottery.read" in r.get_json()["detail"]
    with db_session():
        assert db.session.query(StoreRole).filter_by(name="Lotto").count() == 0
    ok = client.post(
        "/api/v2/admin/roles", headers=_h(tok),
        json={"name": "Teller", "matrix": {"transfers": {"read": True}}},
    )
    assert ok.status_code == 201, ok.text


def test_an_edited_role_keeps_a_box_it_already_had(client, test_store_id):
    """A role made while Retail was on keeps its Lottery box; it just
    cannot be given a NEW one."""
    from api.Modules.Admin.Services.roles import create_role
    with db_session():
        role = create_role(
            db.session, test_store_id, name="Old lotto",
            matrix={"lottery": {"read": True}}, created_by=None,
        )
        db.session.commit()
        role_id = role.id
    tok = login_admin(client, test_store_id)
    kept = client.put(
        f"/api/v2/admin/roles/{role_id}", headers=_h(tok),
        json={"name": "Old lotto", "matrix": {
            "lottery": {"read": True}, "transfers": {"read": True},
        }},
    )
    assert kept.status_code == 200, kept.text
    widened = client.put(
        f"/api/v2/admin/roles/{role_id}", headers=_h(tok),
        json={"matrix": {
            "lottery": {"read": True, "update": True},
            "transfers": {"read": True},
        }},
    )
    assert widened.status_code == 403, widened.text
    assert "lottery.update" in widened.get_json()["detail"]


def test_the_employee_row_gets_only_the_admins_boxes(client, test_store_id):
    from api.Core.Permissions import _resolve_grants
    tok = login_admin(client, test_store_id)
    grid = client.get(
        "/api/v2/admin/store-permissions", headers=_h(tok),
    ).get_json()["matrix"]["employee"]
    had_lottery = ("lottery", "update") in _resolve_grants("employee", test_store_id)
    grid["lottery"] = {**grid.get("lottery", {}), "read": True, "update": True}
    r = client.put(
        "/api/v2/admin/store-permissions", headers=_h(tok),
        json={"matrix": {"employee": grid}},
    )
    if had_lottery:
        assert r.status_code == 200, r.text
    else:
        assert r.status_code == 403, r.text
        assert "lottery.update" in r.get_json()["detail"]
    # Saving the row as it is always works, whatever it held before.
    same = client.get(
        "/api/v2/admin/store-permissions", headers=_h(tok),
    ).get_json()["matrix"]["employee"]
    assert client.put(
        "/api/v2/admin/store-permissions", headers=_h(tok),
        json={"matrix": {"employee": same}},
    ).status_code == 200


def test_a_persons_own_grid_gets_only_the_admins_boxes(client, test_store_id):
    uid = _employee(test_store_id, "boxes.emp@test.com")
    tok = login_admin(client, test_store_id)
    r = client.put(
        f"/api/v2/admin/users/{uid}/permissions", headers=_h(tok),
        json={"matrix": {
            "transfers": {"read": True},
            "lottery": {"read": True, "update": True, "create": True},
        }},
    )
    assert r.status_code == 403, r.text
    # Lottery View / Add are in the Employee row already (kept); Edit is new.
    assert "lottery.update" in r.get_json()["detail"]
    ok = client.put(
        f"/api/v2/admin/users/{uid}/permissions", headers=_h(tok),
        json={"matrix": {"transfers": {"read": True}}},
    )
    assert ok.status_code == 200, ok.text


def test_the_superadmin_store_page_gets_only_the_admins_boxes(
    client, test_store_id,
):
    """The superadmin makes a store's roles on its page (2026-12-08);
    those too hold only the store Admin's boxes."""
    from api.Modules.Tenancy.Models import StoreRole
    sa = login_superadmin(client)
    url = f"/api/v2/superadmin/stores/{test_store_id}/roles"
    listed = client.get(url, headers=_h(sa)).get_json()
    assert "transfers.read" in listed["admin_grants"]
    assert "lottery.read" not in listed["admin_grants"]
    r = client.post(url, headers=_h(sa), json={
        "name": "SA lotto",
        "matrix": {"transfers": {"read": True},
                   "lottery": {"read": True, "delete": True}},
    })
    assert r.status_code == 403, r.text
    assert "lottery.delete" in r.get_json()["detail"]
    with db_session():
        assert db.session.query(StoreRole).filter_by(
            name="SA lotto",
        ).count() == 0
