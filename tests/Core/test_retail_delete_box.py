"""Every Retail Delete is a box of its own that no store holds until
the platform turns it on (owner, 2026-12-25)."""
import pytest

from api.Core.Permissions import actions_for, check_permission
from api.Core.Permissions.admin_modules import ADMIN_OFF_BY_DEFAULT
from tests._app import db, db_session
from tests._modules import turn_on_retail
from tests.conftest import login_admin, login_superadmin

AREAS = (
    "departments", "chart_of_accounts", "fuel_setup", "fuel_invoices",
    "retail_pl", "catalog", "lottery", "purchases",
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _fuel_on(store_id):
    from tests._modules import set_store_modules
    turn_on_retail(store_id)
    set_store_modules(store_id, "fuel_book", "register_day_book")


def test_the_list_of_deletes_a_store_starts_without():
    assert {f"{a}.delete" for a in AREAS} == set(
        box if isinstance(box, str) else ".".join(box)
        for box in ADMIN_OFF_BY_DEFAULT
    )
    assert all("delete" in actions_for(a) for a in AREAS)


@pytest.mark.parametrize("area", AREAS)
def test_nobody_in_the_store_holds_it_until_it_is_given(
    client, test_store_id, area,
):
    _fuel_on(test_store_id)
    for role in ("admin", "employee"):
        assert not check_permission(role, test_store_id, area, "delete"), role
    sa = _h(login_superadmin(client))
    url = f"/api/v2/superadmin/stores/{test_store_id}/admin-role"
    held = set(client.get(url, headers=sa).json()["held"])
    assert f"{area}.delete" not in held
    given = client.put(url, headers=sa, json={
        "grants": sorted(held | {f"{area}.delete"}),
    })
    assert given.status_code == 200, given.text
    assert check_permission("admin", test_store_id, area, "delete")
    # One box, no other delete with it.
    assert [a for a in AREAS
            if check_permission("admin", test_store_id, a, "delete")] == [area]
    # And taken back.
    client.put(url, headers=sa, json={"grants": sorted(held)})
    assert not check_permission("admin", test_store_id, area, "delete")


def test_the_stores_admin_cannot_give_it_to_themselves(client, test_store_id):
    _fuel_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.put(
        f"/api/v2/superadmin/stores/{test_store_id}/admin-role", headers=h,
        json={"grants": ["catalog.delete"]},
    ).status_code == 403


def test_old_ticks_are_taken_off_once(test_store_id):
    """The Price book, Lottery and Purchases had a Delete box before: a
    grid saved then may hold a tick that did nothing since. It starts
    unticked, and a tick given later stays."""
    from api.Core.Permissions import (
        get_permission_matrix, reset_store_to_defaults, set_store_permissions,
    )
    from api.Core.Permissions.split_resources import CLEARED_ACTIONS, split_store_boxes
    from api.Modules.Superadmin.Models import PlatformSetting
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    marker = CLEARED_ACTIONS[0][0]

    def tick():
        m = get_permission_matrix(
            test_store_id, ["employee"], ["employee"],
        )["matrix"]["employee"]
        m["catalog"] = {"read": True, "delete": True}
        m["purchases"] = {"delete": True}
        set_store_permissions(test_store_id, "employee", m)

    def may(resource, action):
        return check_permission("employee", test_store_id, resource, action)

    with db_session():
        # Everything else this function does has run already.
        split_store_boxes(db.session)
        db.session.query(PlatformSetting).filter_by(key=marker).delete()
        role = StoreRole(store_id=test_store_id, name="Old clerk")
        role.permissions = [
            StoreRolePermission(store_id=test_store_id, resource=r, action=a)
            for r, a in (("catalog", "read"), ("lottery", "delete"))
        ]
        db.session.add(role)
        db.session.commit()
        role_id = role.id
    try:
        tick()
        assert may("catalog", "delete") and may("purchases", "delete")
        with db_session():
            assert split_store_boxes(db.session) is True
        assert may("catalog", "read")
        for area in ("catalog", "purchases", "lottery"):
            assert not may(area, "delete"), area
        with db_session():
            role = db.session.get(StoreRole, role_id)
            assert {(p.resource, p.action) for p in role.permissions} == {
                ("catalog", "read"),
            }
        tick()
        with db_session():
            assert split_store_boxes(db.session) is False
        assert may("catalog", "delete")
    finally:
        reset_store_to_defaults(test_store_id, "employee")


def test_an_area_left_with_no_box_is_written_off():
    """Never handed back by the row for all stores underneath."""
    from api.Core.Permissions.split_resources import without_boxes
    boxes = frozenset({("lottery", "delete")})
    assert without_boxes(
        [("lottery", "delete"), ("catalog", "read")], boxes,
    ) == [("catalog", "read"), ("lottery", "__none__")]
    assert without_boxes(
        [("lottery", "delete"), ("lottery", "read")], boxes,
    ) == [("lottery", "read")]
