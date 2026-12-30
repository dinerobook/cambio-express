"""Who sees and does what in Fuel: the boxes on the person's role
(owner, 2026-12-28: "employee ko permission hongi toh dikhega nahi
hongi toh nahi dikhega ... uske role per jo jo permission hongi woo sub
dikhega").

Each test is a row of ``api/Modules/Fuel/SCENARIOS.md``."""
import pytest

from api.Core.Permissions import (
    RBAC_DEFAULTS, actions_for, check_permission,
)
from tests._app import db, db_session
from tests._fuel_grades import no_grades
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, login_employee, make_employee_client
from tests.Modules.Fuel.test_fuel_switch import DAY, _h, _new_store

FUEL_AREAS = ("fuel", "fuel_invoices", "fuel_setup")
BOXES = tuple(
    f"{area}.{action}"
    for area in FUEL_AREAS for action in actions_for(area)
)
DAY_PATH = f"/day/{DAY.isoformat()}"
GRADE = {"code": "001", "name": "Regular"}
INVOICE = {"invoice_date": DAY.isoformat(),
           "lines": [{"grade_id": 1, "net_gallons": 10}]}
PAYMENT = {"pay_date": DAY.isoformat(), "invoice_ids": [1]}

# Every Fuel route: how it is called, and the boxes that open it.
ROUTES = {
    ("GET", "/grades"): (None, {
        "fuel.read", "fuel_invoices.read", "fuel_setup.update",
        "fuel_setup.delete",
    }),
    ("POST", "/grades"): (GRADE, {"fuel_setup.update"}),
    ("PATCH", "/grades/{grade_id}"): (GRADE, {"fuel_setup.update"}),
    ("DELETE", "/grades/{grade_id}"): (None, {"fuel_setup.delete"}),
    ("GET", "/day/{day}"): (None, {"fuel.read"}),
    ("PATCH", "/day/{day}"): ({"notes": "x"}, {"fuel.update"}),
    ("GET", "/invoices"): (None, {"fuel_invoices.read"}),
    ("POST", "/invoices"): (INVOICE, {"fuel_invoices.create"}),
    ("PUT", "/invoices/{invoice_id}"): (INVOICE, {"fuel_invoices.update"}),
    ("DELETE", "/invoices/{invoice_id}"): (None, {"fuel_invoices.delete"}),
    ("GET", "/payments/open"): (None, {"fuel_invoices.read"}),
    ("PUT", "/payments/card-fee"): (
        {"day": DAY.isoformat(), "code": "3", "fee_cents": 1},
        {"fuel_invoices.update"},
    ),
    ("POST", "/payments/fees"): (
        {"day": DAY.isoformat(), "fee_cents": 1}, {"fuel_invoices.create"},
    ),
    ("DELETE", "/payments/fees/{fee_id}"): (None, {"fuel_invoices.delete"}),
    ("GET", "/payments"): (None, {"fuel_invoices.read"}),
    ("POST", "/payments"): (PAYMENT, {"fuel_invoices.create"}),
    ("DELETE", "/payments/{payment_id}"): (None, {"fuel_invoices.update"}),
}


def _url(path):
    out = path.replace("{day}", DAY.isoformat())
    for name in ("grade_id", "invoice_id", "fee_id", "payment_id"):
        out = out.replace("{%s}" % name, "999999")
    return f"/api/v2/fuel{out}"


def _person(store_id, *boxes, suffix="box"):
    """An employee with exactly these of the Retail boxes. A Delete
    opens nothing while the store's Admin does not hold it, so the
    Admin gets it here too."""
    give_admin_boxes(store_id, *(b for b in boxes if b.endswith(".delete")))
    areas = ("day_close", *FUEL_AREAS)
    grid = {
        area: {action: False for action in actions_for(area)}
        for area in areas
    }
    for box in boxes:
        area, action = box.split(".")
        grid[area][action] = True
    c, token = make_employee_client(
        store_id, username_suffix=suffix, permissions=grid,
    )
    return c, _h(token)


def _opened(client, headers):
    """The routes that did not answer "not your box"."""
    out = set()
    for (method, path), (body, _boxes) in ROUTES.items():
        kw = {} if body is None else {"json": body}
        answer = getattr(client, method.lower())(
            _url(path), headers=headers, **kw,
        )
        assert answer.status_code < 500, (method, path, answer.text)
        if answer.status_code == 403:
            assert "Missing permission: fuel" in answer.text, (method, path)
        else:
            out.add((method, path))
    return out


def test_every_fuel_route_is_in_the_list():
    from api.Modules.Fuel.Controllers import router
    assert {
        (method, route.path.removeprefix("/fuel"))
        for route in router.routes for method in route.methods
    } == set(ROUTES)


@pytest.mark.parametrize("box", BOXES)
def test_each_box_opens_its_own_buttons_and_no_other(box):
    sid = _new_store("gas_station")
    c, h = _person(sid, box)
    area = box.split(".")[0]
    # View comes with every other box of an area that has one.
    held = {box} | (
        {f"{area}.read"} if "read" in actions_for(area) else set()
    )
    assert _opened(c, h) == {
        key for key, (_body, boxes) in ROUTES.items() if boxes & held
    }


def test_the_daily_books_boxes_open_no_fuel():
    sid = _new_store("gas_station")
    c, h = _person(sid, "day_close.read", "day_close.update")
    assert _opened(c, h) == set()
    assert c.get(f"/api/v2/storebook/{DAY.isoformat()}", headers=h).status_code == 200


def test_fuel_alone_opens_no_daily_book():
    sid = _new_store("gas_station")
    c, h = _person(sid, *BOXES)
    assert _opened(c, h) == set(ROUTES)
    assert c.get(f"/api/v2/storebook/{DAY.isoformat()}", headers=h).status_code == 403


def test_no_box_helps_while_the_switch_is_off():
    sid = _new_store("gas_station")
    c, h = _person(sid, *BOXES)
    set_store_modules(sid, "fuel_book", enabled=False)
    for (method, path), (body, _boxes) in ROUTES.items():
        kw = {} if body is None else {"json": body}
        answer = getattr(c, method.lower())(_url(path), headers=h, **kw)
        assert answer.status_code == 404, (method, path)
        assert "not switched on" in answer.text, (method, path)


def test_a_new_employee_sees_the_gallons_and_no_cost():
    assert {g for g in RBAC_DEFAULTS["employee"] if g.startswith("fuel")} == {
        "fuel.read",
    }
    sid = _new_store("gas_station")
    c, token = make_employee_client(sid)
    assert _opened(c, _h(token)) == {("GET", "/grades"), ("GET", "/day/{day}")}


def test_the_admin_holds_them_all_but_the_deletes(client):
    sid = _new_store("gas_station")
    h = _h(login_admin(client, sid))
    deletes = {key for key, (_b, boxes) in ROUTES.items()
               if boxes in ({"fuel_setup.delete"}, {"fuel_invoices.delete"})}
    assert len(deletes) == 3
    assert _opened(client, h) == set(ROUTES) - deletes
    give_admin_boxes(sid, "fuel_setup.delete", "fuel_invoices.delete")
    assert _opened(client, h) == set(ROUTES)


def test_the_cost_per_gallon_needs_the_invoices_box(client):
    sid = _new_store("gas_station")
    with db_session():
        no_grades(sid)
    h = _h(login_admin(client, sid))
    grades = client.post("/api/v2/fuel/grades", headers=h, json=GRADE).get_json()
    gid = grades["grades"][0]["id"]
    assert client.post("/api/v2/fuel/invoices", headers=h, json={
        "invoice_date": DAY.isoformat(), "payee": "Jobber",
        "lines": [{"grade_id": gid, "net_gallons": 100, "amount_cents": 28500}],
    }).status_code == 201

    def line(c, headers, save=False):
        url = f"/api/v2/fuel{DAY_PATH}"
        answer = (
            c.patch(url, headers=headers, json={"notes": "n"}) if save
            else c.get(url, headers=headers)
        )
        assert answer.status_code == 200, answer.text
        return answer.get_json()["lines"][0]

    c, gallons_only = _person(sid, "fuel.update", suffix="gallons")
    for save in (False, True):
        got = line(c, gallons_only, save)
        assert got["invoice_gallons"] == 100
        assert got["delivered_gallons"] is None
        assert got["invoice_cost_per_gallon_cents"] is None
    c, both = _person(sid, "fuel.update", "fuel_invoices.read", suffix="both")
    for save in (False, True):
        assert line(c, both, save)["invoice_cost_per_gallon_cents"] == 285


def test_a_role_with_only_fuel_shows_only_fuel(client):
    """As a store does it: a role on the Roles page, a person on it."""
    from api.Core.Permissions import permissions_for
    from api.Modules.Tenancy.Models import User
    sid = _new_store("gas_station")
    h = _h(login_admin(client, sid))
    role = client.post("/api/v2/admin/roles", headers=h, json={
        "name": "Fuel person", "matrix": {
            "fuel": {"read": True, "update": True},
            "fuel_invoices": {"read": True},
        },
    })
    assert role.status_code == 201, role.text
    name = f"fuel-person-{sid}@x.com"
    with db_session():
        user = User(store_id=sid, username=name, full_name="Fuel",
                    role="employee", is_active=True)
        user.set_password("emppass1234")
        db.session.add(user)
        db.session.commit()
        uid = int(user.id)
    given = client.put(f"/api/v2/admin/users/{uid}/role", headers=h,
                       json={"role_id": role.get_json()["id"]})
    assert given.status_code == 200, given.text
    held = set(permissions_for("employee", sid, user_id=uid))
    assert {"fuel.read", "fuel.update", "fuel_invoices.read"} <= held
    assert not {"day_close.read", "fuel_invoices.create", "catalog.read"} & held
    token = _h(login_employee(client, sid, name, "emppass1234"))
    assert client.get(f"/api/v2/fuel{DAY_PATH}", headers=token).status_code == 200
    assert client.get("/api/v2/fuel/invoices", headers=token).status_code == 200
    assert client.post("/api/v2/fuel/invoices", headers=token,
                       json=INVOICE).status_code == 403
    assert client.get(f"/api/v2/storebook/{DAY.isoformat()}",
                      headers=token).status_code == 403


def test_the_roles_page_offers_the_boxes_with_the_switch(client):
    sid = _new_store("gas_station")
    h = _h(login_admin(client, sid))

    def offered():
        grants = client.get(
            "/api/v2/admin/roles", headers=h).get_json()["admin_grants"]
        return {g for g in grants if g.split(".")[0] in FUEL_AREAS}

    assert offered() == {
        "fuel.read", "fuel.update", "fuel_setup.update",
        "fuel_invoices.create", "fuel_invoices.read", "fuel_invoices.update",
    }
    set_store_modules(sid, "fuel_book", enabled=False)
    assert offered() == set()


# ── The day the boxes arrive ───────────────────────────────────

NONE = "__none__"


def _arrive():
    """The boot of the release, on a database from before it."""
    from api.Core.Permissions.split_resources import split_store_boxes
    from api.Modules.Superadmin.Models import PlatformSetting
    with db_session():
        db.session.query(PlatformSetting).filter(PlatformSetting.key.in_(
            ("casbin_split:fuel", "casbin_actions:fuel_invoices"),
        )).delete()
        db.session.commit()
        return split_store_boxes(db.session)


def _rows(store_id, subject, rows):
    from api.Core.Permissions import _replace_subject_rows
    _replace_subject_rows(str(store_id), {subject: rows})


TYPED = {"fuel.read", "fuel.update", "fuel_invoices.read",
         "fuel_invoices.create", "fuel_invoices.update"}


@pytest.mark.parametrize("had, gets", [
    # Typed on the Daily book, so in Fuel and its invoices too.
    ([("day_close", "read"), ("day_close", "update")], TYPED),
    # Only looked: the gallons stay, what they cost does not.
    ([("day_close", "read")], {"fuel.read"}),
    # Turned off: stays off, whatever the Employee row below says.
    ([("day_close", NONE)], set()),
    # A set saved since 2026-12-25 names the area already.
    ([("day_close", "read"), ("day_close", "update"),
      ("fuel_invoices", "delete")], TYPED | {"fuel_invoices.delete"}),
    ([("day_close", "read"), ("day_close", "update"),
      ("fuel_invoices", NONE)], TYPED),
    ([("day_close", "read"), ("fuel_invoices", NONE)], {"fuel.read"}),
    # Could delete an invoice, so may still see it.
    ([("day_close", "read"), ("fuel_invoices", "delete")],
     {"fuel.read", "fuel_invoices.read", "fuel_invoices.delete"}),
    # View comes with every other box: a Delete somebody ticked shows
    # the invoices it deletes, with the Daily book off too.
    ([("day_close", NONE), ("fuel_invoices", "delete")],
     {"fuel_invoices.read", "fuel_invoices.delete"}),
    # Never said anything of either: the store's Employee row answers.
    ([("customers", "read")], {"fuel.read"}),
])
def test_nobody_loses_or_gains_the_day_the_boxes_arrive(had, gets):
    from api.Core.Permissions import resolve_grants
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    sid = _new_store("gas_station")
    # A Delete opens nothing while the store's Admin does not hold it.
    give_admin_boxes(sid, "fuel_invoices.delete")
    _rows(sid, "user:987001", had)
    with db_session():
        role = StoreRole(store_id=sid, name="Old role")
        db.session.add(role)
        db.session.flush()
        role_id = int(role.id)
        for area, action in had:
            if action != NONE:  # a saved role stores only what is on
                db.session.add(StoreRolePermission(
                    store_id=sid, role_id=role_id, resource=area, action=action))
        db.session.commit()
    assert _arrive() is True

    mine = {f"{r}.{a}" for r, a in resolve_grants("employee", sid, user_id=987001)}
    assert {g for g in mine if g.split(".")[0] in ("fuel", "fuel_invoices")} == gets
    if had == [("customers", "read")]:
        return  # a saved role is never read through to a row below
    with db_session():
        rows = [
            f"{p.resource}.{p.action}"
            for p in db.session.get(StoreRole, role_id).permissions
        ]
    assert len(rows) == len(set(rows))
    assert {g for g in rows if g.split(".")[0] in ("fuel", "fuel_invoices")} == gets


def test_the_boxes_are_copied_once():
    from api.Core.Permissions import set_user_permissions
    from api.Core.Permissions.split_resources import split_store_boxes
    sid = _new_store("gas_station")
    _rows(sid, "user:987002", [("day_close", "read"), ("day_close", "update")])
    assert _arrive() is True
    # The store then takes Fuel away; the next boot leaves that alone.
    set_user_permissions(sid, 987002, {
        "day_close": {"read": True, "update": True},
        "fuel": {"read": False, "update": False},
        "fuel_invoices": {a: False for a in ("create", "read", "update", "delete")},
    })
    with db_session():
        assert split_store_boxes(db.session) is False
    for area in ("fuel", "fuel_invoices"):
        assert not check_permission("employee", sid, area, "read", user_id=987002)


@pytest.mark.parametrize("closed, lost", [
    (None, set()),
    ({"catalog.read": False}, set()),
    ({"day_close.update": False},
     {"fuel.update", "fuel_invoices.create", "fuel_invoices.update"}),
    ({"day_close.read": False, "day_close.update": False}, TYPED),
])
def test_an_admin_the_platform_closed_it_to_stays_closed(closed, lost):
    from api.Core.Permissions.admin_modules import (
        admin_grants, forget_store_modules,
    )
    from api.Modules.Tenancy.Models import Store
    sid = _new_store("gas_station")
    with db_session():
        db.session.get(Store, sid).admin_boxes = closed
        db.session.commit()
    _arrive()
    forget_store_modules(sid)
    held = {f"{r}.{a}" for r, a in admin_grants(sid, ["fuel", "fuel_invoices"])}
    assert held == TYPED - lost
    with db_session():
        saved = db.session.get(Store, sid).admin_boxes
    assert (saved or {}).items() >= (closed or {}).items()
