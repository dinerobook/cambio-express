"""The Admin role follows the store's modules (owner, 2026-12-04).

"jese ek store ha us per msb ka module ha aur retail ka nahi ha toh
admin ko srif msb ki permission milegi aur baki jo msb se link nahi
jese users ya team jo bhi tha". Pinned
(``api/Core/Permissions/admin_modules.py``):

* an msb_hybrid store's Admin holds the MSB areas, not the Retail ones
  or the opt-in check desk; a cstore's Admin the other way round;
* the areas of no module are always the Admin's;
* turning a module on or off through the real superadmin override
  route changes the Admin at once, both ways;
* a store row for "admin" changes nothing, and the store's own Roles &
  access cannot edit the Admin row (403) while the Employee row still
  saves (the superadmin's store grid went, 2026-12-08: the store page
  makes saved roles instead, and those hold only the Admin's boxes);
* an Employee's grants do not follow modules, but for money services
  switched off, whose boxes close for everybody at the store (owner,
  2026-12-30); a per-user overlay on an Admin still applies.
"""
from api.Core.Permissions import RBAC_ACTIONS, RBAC_RESOURCES, actions_for
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

NO_MODULE = ("users", "settings", "reports", "time_clock", "day_lock")
# Each business has its own P&L (owner, 2026-12-30: two modules).
MSB = ("transfers", "customers", "batches", "daily_book", "return_checks",
       "monthly", "month_close", "profit_split")


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _store(slug, business_type):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic",
                  business_type=business_type)
        db.session.add(s)
        db.session.commit()
        return s.id


def _admin_can(store_id, resource, action="read"):
    from api.Core.Permissions import check_permission
    return check_permission("admin", store_id, resource, action)


def _all(store_id, resource):
    return all(_admin_can(store_id, resource, a) for a in actions_for(resource))


def _all_but_delete(store_id, resource):
    """Every Retail Delete starts off (``ADMIN_OFF_BY_DEFAULT``)."""
    return all(
        _admin_can(store_id, resource, a) is (a != "delete")
        for a in actions_for(resource)
    )


def _ensure_flag(key):
    """The flag registry row the override route needs."""
    from api.Modules.Billing.Models import FeatureFlag
    with db_session():
        if db.session.query(FeatureFlag).filter_by(key=key).first() is None:
            db.session.add(FeatureFlag(key=key, label=key,
                                       enabled_by_default=False))
            db.session.commit()


def test_msb_store_admin_has_msb_areas_and_not_retail(test_store_id):
    for resource in MSB:
        assert _all(test_store_id, resource), resource
    for resource in ("day_close", "catalog", "purchases", "retail_pl",
                     "expenses", "expense_categories", "check_cashing",
                     "check_cashing_manage"):
        assert not any(
            _admin_can(test_store_id, resource, a) for a in actions_for(resource)
        ), resource


def test_cstore_admin_has_retail_and_not_msb():
    sid = _store("follow-cstore", "cstore")
    for resource in MSB:
        assert not any(
            _admin_can(sid, resource, a) for a in actions_for(resource)
        ), resource
    for resource in ("day_close", "retail_pl"):
        assert _all(sid, resource), resource
    for resource in ("catalog", "purchases", "expenses", "expense_categories"):
        assert _all_but_delete(sid, resource), resource


def test_areas_of_no_module_are_always_the_admins(test_store_id):
    sid = _store("follow-cstore-2", "cstore")
    for store in (test_store_id, sid):
        for resource in NO_MODULE:
            assert _all(store, resource), (store, resource)


def test_a_module_switch_changes_the_admin_at_once(client, test_store_id):
    _ensure_flag("module_price_book")
    sa = login_superadmin(client)
    url = f"/api/v2/feature-flags/module_price_book/stores/{test_store_id}"
    assert not _admin_can(test_store_id, "catalog")

    r = client.put(url, headers=_h(sa), json={"enabled": True})
    assert r.status_code == 200, r.text
    assert _all_but_delete(test_store_id, "catalog")
    admin = login_admin(client, test_store_id)
    assert client.get("/api/v2/catalog/vendors",
                      headers=_h(admin)).status_code == 200

    r = client.put(url, headers=_h(sa), json={"enabled": False})
    assert r.status_code == 200, r.text
    assert not _admin_can(test_store_id, "catalog")
    assert client.get("/api/v2/catalog/vendors",
                      headers=_h(admin)).status_code == 403

    # Clearing the override goes back to the business type's default
    # (msb_hybrid: price book off).
    r = client.put(url, headers=_h(sa), json={"enabled": True})
    assert _admin_can(test_store_id, "catalog")
    assert client.delete(url, headers=_h(sa)).status_code == 204
    assert not _admin_can(test_store_id, "catalog")


def test_a_store_row_for_admin_changes_nothing(test_store_id):
    from api.Core.Permissions import (
        permissions_for, reset_store_to_defaults, set_store_permissions,
    )
    before = sorted(permissions_for("admin", store_id=test_store_id))
    set_store_permissions(test_store_id, "admin", {
        r: {a: False for a in RBAC_ACTIONS} for r in RBAC_RESOURCES
    })
    try:
        assert sorted(permissions_for("admin", store_id=test_store_id)) == before
        assert _all(test_store_id, "transfers")
    finally:
        reset_store_to_defaults(test_store_id, "admin")


def test_the_admin_row_is_never_edited_but_the_employee_row_saves(
    client, test_store_id,
):
    admin = login_admin(client, test_store_id)
    url = "/api/v2/admin/store-permissions"
    got = client.get(url, headers=_h(admin)).json()
    assert got["editable_roles"] == ["employee"]
    assert "admin" not in got["has_overrides"]
    # The page shows what the Admin really holds: the store's modules.
    assert got["matrix"]["admin"]["transfers"]["delete"] is True
    assert got["matrix"]["admin"]["catalog"]["read"] is False

    off = {r: {a: False for a in RBAC_ACTIONS} for r in RBAC_RESOURCES}
    assert client.put(url, headers=_h(admin),
                      json={"matrix": {"admin": off}}).status_code == 403
    assert _all(test_store_id, "transfers")

    employee = got["matrix"]["employee"]
    employee["reports"] = {a: True for a in RBAC_ACTIONS}
    r = client.put(url, headers=_h(admin),
                   json={"matrix": {"employee": employee}})
    assert r.status_code == 200, r.text
    assert r.json()["matrix"]["employee"]["reports"]["read"] is True


def test_an_employee_does_not_follow_modules(test_store_id):
    """msb_hybrid has the price book off, yet the Employee keeps the
    price book grants its role gives it: only the Admin follows modules."""
    from api.Core.Permissions import check_permission
    assert check_permission("employee", test_store_id, "catalog", "read") is True
    assert check_permission("employee", test_store_id, "transfers", "delete") is False


def test_a_per_user_overlay_on_an_admin_still_applies(test_store_id):
    from api.Core.Permissions import (
        clear_user_permissions, resolve_user_grants, set_user_permissions,
    )
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=test_store_id, username="overlay.admin@x.com",
                 role="admin", is_active=True)
        u.set_password("pw12345678")
        db.session.add(u)
        db.session.commit()
        uid = u.id
    assert ("transfers", "delete") in resolve_user_grants(
        uid, "admin", test_store_id,
    )
    # An overlay is that person's whole access (every area written).
    set_user_permissions(test_store_id, uid, {
        "transfers": {"read": True},
    })
    try:
        grants = resolve_user_grants(uid, "admin", test_store_id)
        assert ("transfers", "read") in grants
        assert ("transfers", "delete") not in grants
        assert ("customers", "read") not in grants
    finally:
        clear_user_permissions(test_store_id, uid)
