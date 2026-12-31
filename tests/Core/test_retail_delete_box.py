"""Every Retail Delete is a box of its own that no store holds until
the platform turns it on (owner, 2026-12-25)."""
import pytest

from api.Core.Permissions import actions_for, check_permission
from api.Core.Permissions.admin_modules import ADMIN_OFF_BY_DEFAULT
from tests._app import db, db_session
from tests._modules import give_admin_boxes, turn_on_retail
from tests.conftest import login_admin, login_superadmin

AREAS = (
    "departments", "chart_of_accounts", "fuel_setup", "fuel_invoices",
    "expenses", "expense_categories", "catalog", "purchases", "custom_fields",
)
# The one box that is no Delete: a store's own Daily book fields are
# made by the platform while it sets the store up (owner, 2026-12-29).
OTHERS = {"custom_fields.update"}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _fuel_on(store_id):
    from tests._modules import set_store_modules
    turn_on_retail(store_id)
    set_store_modules(store_id, "fuel_book", "register_day_book")


def test_the_list_of_deletes_a_store_starts_without():
    assert {f"{a}.delete" for a in AREAS} | OTHERS == set(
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


@pytest.mark.parametrize("box", sorted(
    OTHERS | {f"{area}.delete" for area in AREAS}))
def test_a_box_taken_back_opens_nothing_for_who_had_it(test_store_id, box):
    """A role or a person given the box while the Admin held it: it opens
    nothing once the platform has taken it back, whatever is saved, and
    their other boxes stay."""
    from api.Core.Permissions import (
        permissions_for, reset_store_to_defaults, set_store_permissions,
        set_user_permissions,
    )
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Tenancy.Models import Store
    _fuel_on(test_store_id)
    area, action = box.split(".")
    matrix = {area: {action: True}, "transfers": {"read": True}}
    person = 987_654  # Known by the rows alone.

    def holds():
        return {
            "role": check_permission("employee", test_store_id, area, action),
            "person": check_permission(
                "employee", test_store_id, area, action, user_id=person),
            "token": box in permissions_for(
                "employee", test_store_id, user_id=person),
        }

    def admin_boxes(value):
        with db_session():
            db.session.get(Store, test_store_id).admin_boxes = value
            db.session.commit()
        forget_store_modules(test_store_id)

    try:
        set_store_permissions(test_store_id, "employee", matrix)
        set_user_permissions(test_store_id, person, matrix)
        assert set(holds().values()) == {False}
        give_admin_boxes(test_store_id, box)
        assert set(holds().values()) == {True}
        admin_boxes(None)
        assert set(holds().values()) == {False}
        assert check_permission(
            "employee", test_store_id, "transfers", "read", user_id=person)
        # On for the Admin, and its module off: closed as for the Admin.
        give_admin_boxes(test_store_id, box)
        from tests._modules import set_store_modules
        set_store_modules(
            test_store_id, "module_day_close", "module_price_book",
            "fuel_book", enabled=False)
        assert set(holds().values()) == {False}
    finally:
        reset_store_to_defaults(test_store_id, "employee")
        set_user_permissions(test_store_id, person, {})


def test_only_such_a_box_is_shut_when_the_store_cannot_be_read(
    test_store_id, monkeypatch,
):
    from api.Core.Permissions import (
        admin_modules, reset_store_to_defaults, set_store_permissions,
    )
    turn_on_retail(test_store_id)
    give_admin_boxes(test_store_id, "departments.delete")
    set_store_permissions(test_store_id, "employee", {
        "departments": {"delete": True}, "transfers": {"read": True}})
    try:
        assert check_permission("employee", test_store_id, "departments", "delete")

        def down(*_args):
            raise RuntimeError("the database is away")

        monkeypatch.setattr(admin_modules, "admin_grants", down)
        assert not check_permission("employee", test_store_id, "departments", "delete")
        assert check_permission("employee", test_store_id, "transfers", "read")
    finally:
        reset_store_to_defaults(test_store_id, "employee")


def test_a_person_without_such_a_box_costs_no_look_at_the_store(
    test_store_id, monkeypatch,
):
    """Every question of every signed-in person passes here; an MSB store
    has none of these boxes."""
    from api.Core.Permissions import admin_modules
    monkeypatch.setattr(
        admin_modules, "admin_grants",
        lambda *_a: pytest.fail("the store's switches were read"))
    assert check_permission("employee", test_store_id, "transfers", "read")


def test_the_stores_admin_cannot_give_it_to_themselves(client, test_store_id):
    _fuel_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert client.put(
        f"/api/v2/superadmin/stores/{test_store_id}/admin-role", headers=h,
        json={"grants": ["catalog.delete"]},
    ).status_code == 403


def test_old_ticks_are_taken_off_once(test_store_id):
    """The Price book and Purchases had a Delete box before: a
    grid saved then may hold a tick that did nothing since. It starts
    unticked, and a tick given later stays."""
    from api.Core.Permissions import (
        get_permission_matrix, reset_store_to_defaults, set_store_permissions,
    )
    from api.Core.Permissions.split_resources import CLEARED_ACTIONS, split_store_boxes
    from api.Modules.Superadmin.Models import PlatformSetting
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    marker = CLEARED_ACTIONS[0][0]
    # The store's Admin holds both, so a tick is worth something.
    turn_on_retail(test_store_id)
    give_admin_boxes(test_store_id, "catalog.delete", "purchases.delete")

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
            for r, a in (("catalog", "read"), ("purchases", "delete"))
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
        for area in ("catalog", "purchases"):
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
    boxes = frozenset({("purchases", "delete")})
    assert without_boxes(
        [("purchases", "delete"), ("catalog", "read")], boxes,
    ) == [("catalog", "read"), ("purchases", "__none__")]
    assert without_boxes(
        [("purchases", "delete"), ("purchases", "read")], boxes,
    ) == [("purchases", "read")]
