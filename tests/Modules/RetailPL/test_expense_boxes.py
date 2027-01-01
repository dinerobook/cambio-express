"""Who may see and do what: the Retail P&L, the Daily book's expenses
and their names, each a box of its own (owner, 2026-12-30).

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

import pytest

from api.Core.Permissions import actions_for, check_permission
from tests._app import db, db_session
from tests._expenses import new_shop
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin, make_employee_client

AREAS = ("retail_pl", "expenses", "expense_categories")
BOXES = tuple(f"{area}.{action}" for area in AREAS for action in actions_for(area))
MONTHLY = {
    f"{area}.{action}" for area in ("monthly", "month_close", "profit_split")
    for action in actions_for(area)
}
EXPENSE = {
    "section": "expense", "day": "2026-11-10", "slug": "goods",
    "amount_cents": 100, "paid_by": "check",
}

# Every route of the module: how it is called, and the boxes that open it.
ROUTES = {
    ("GET", "/retail-pl"): (None, {"retail_pl.read"}),
    ("PUT", "/retail-pl/figures"): (
        {"month": "2026-11-01", "key": "nothing", "amount_cents": None},
        {"retail_pl.update"}),
    ("PUT", "/retail-pl/bank-lines/{slug}"): (
        {"counted": True}, {"retail_pl.update"}),
    ("GET", "/expenses"): (None, {"expenses.read"}),
    ("POST", "/expenses"): (EXPENSE, {"expenses.create"}),
    ("PUT", "/expenses/{entry_id}"): (
        {**EXPENSE, "version": "x"}, {"expenses.update"}),
    ("DELETE", "/expenses/{entry_id}"): (None, {"expenses.delete"}),
    # Whoever may do something on that page has to see it.
    ("GET", "/expenses/categories"): (
        None, {"expense_categories.update", "expense_categories.delete"}),
    ("POST", "/expenses/categories"): (
        {"name": "Water", "section": "expense"}, {"expense_categories.update"}),
    ("PUT", "/expenses/categories/{category_id}"): (
        {"name": "Water"}, {"expense_categories.update"}),
    ("DELETE", "/expenses/categories/{category_id}"): (
        None, {"expense_categories.delete"}),
    ("GET", "/expenses/starting-categories"): (
        None, {"expense_categories.update"}),
    ("POST", "/expenses/starting-categories"): (
        {"names": []}, {"expense_categories.update"}),
}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _url(path):
    out = path.replace("{slug}", "nothing")
    for name in ("entry_id", "category_id"):
        out = out.replace("{%s}" % name, "999999")
    return "/api/v2" + (out + "?month=2026-11" if out == "/expenses" else out)


def _person(store_id, *boxes, suffix="box"):
    """An employee with exactly these boxes. A Delete opens nothing while
    the store's Admin does not hold it, so the Admin gets it here too."""
    give_admin_boxes(store_id, *(b for b in boxes if b.endswith(".delete")))
    grid = {
        area: dict.fromkeys(actions_for(area), False)
        for area in (*AREAS, "monthly", "day_close", "reports")
    }
    for box in boxes:
        area, action = box.split(".")
        grid[area][action] = True
    c, token = make_employee_client(
        store_id, username_suffix=suffix, permissions=grid)
    return c, _h(token)


def _opened(client, headers):
    """The routes that did not answer "not your box"."""
    out = set()
    for (method, path), (body, _boxes) in ROUTES.items():
        kw = {} if body is None else {"json": body}
        answer = getattr(client, method.lower())(
            _url(path), headers=headers, **kw)
        assert answer.status_code < 500, (method, path, answer.text)
        if answer.status_code == 403:
            assert "Missing permission: " in answer.text, (method, path)
        else:
            out.add((method, path))
    return out


def test_every_route_of_the_module_is_in_the_list():
    from api.Modules.RetailPL.Controllers import router as pl
    from api.Modules.RetailPL.Controllers.expenses import router as expenses
    assert {
        (method, "/" + route.path.strip("/"))
        for router in (pl, expenses)
        for route in router.routes for method in route.methods
    } == set(ROUTES)


@pytest.mark.parametrize("box", BOXES)
def test_each_box_opens_its_own_routes(box):
    sid = new_shop()
    c, h = _person(sid, box)
    area = box.split(".")[0]
    # View comes with every other box of an area that has one.
    held = {box} | ({f"{area}.read"} if "read" in actions_for(area) else set())
    assert _opened(c, h) == {
        key for key, (_body, boxes) in ROUTES.items() if boxes & held
    }


def test_the_monthly_pls_box_opens_none_of_it():
    from tests._modules import turn_on_retail
    sid = new_shop("msb_hybrid")
    turn_on_retail(sid)
    c, h = _person(sid, "monthly.read", "monthly.update", "day_close.read")
    assert _opened(c, h) == set()
    assert c.get("/api/v2/monthly/months", headers=h).status_code == 200
    c, h = _person(sid, *BOXES, suffix="retail")
    assert _opened(c, h) == set(ROUTES)
    assert c.get("/api/v2/monthly/months", headers=h).status_code == 403


def test_an_admin_starts_without_delete(client):
    sid = new_shop()
    h = _h(login_admin(client, sid))
    deletes = {("DELETE", "/expenses/{entry_id}"),
               ("DELETE", "/expenses/categories/{category_id}")}
    assert _opened(client, h) == set(ROUTES) - deletes
    give_admin_boxes(sid, "expenses.delete")
    assert _opened(client, h) == set(ROUTES) - {
        ("DELETE", "/expenses/categories/{category_id}")}
    give_admin_boxes(sid, "expense_categories.delete")
    assert _opened(client, h) == set(ROUTES)


def test_a_new_employee_has_none_of_it():
    c, token = make_employee_client(new_shop())
    assert _opened(c, _h(token)) == set()


@pytest.mark.parametrize("login", ["leftover", "role"])
def test_an_accountant_reads_only(client, login):
    """The old ``accountant`` login, and the ready-made Accountant role."""
    from api.Modules.Tenancy.Models import User
    sid = new_shop()
    if login == "leftover":
        from tests.conftest import login_employee
        name = f"acct-{sid}@x.com"
        with db_session():
            user = User(store_id=sid, username=name, full_name="CPA",
                        role="accountant", is_active=True)
            user.set_password("acctpass1234")
            db.session.add(user)
            db.session.commit()
        c, h = client, _h(login_employee(client, sid, name, "acctpass1234"))
    else:
        from api.Modules.Admin.Services.starter_roles import seed_starter_roles
        with db_session():
            _employee, role = seed_starter_roles(db.session, sid)
            grid: dict[str, dict[str, bool]] = {}
            for p in role.permissions:
                grid.setdefault(p.resource, {})[p.action] = True
            db.session.commit()
        c, token = make_employee_client(sid, permissions=grid)
        h = _h(token)
    reads = {("GET", "/retail-pl"), ("GET", "/expenses")}
    for (method, path), (body, _boxes) in ROUTES.items():
        kw = {} if body is None else {"json": body}
        answer = getattr(c, method.lower())(_url(path), headers=h, **kw)
        assert (answer.status_code == 200) is ((method, path) in reads), (
            method, path, answer.status_code)


def test_the_msb_boxes_follow_money_services(client):
    """Off, the Monthly P&L's boxes are nobody's to give; on, all back."""
    sid = new_shop("msb_hybrid")
    set_store_modules(sid, "module_day_close")
    h = _h(login_admin(client, sid))

    def offered():
        grants = set(client.get(
            "/api/v2/admin/roles", headers=h).get_json()["admin_grants"])
        return {g for g in grants if g in MONTHLY | {"return_checks.read"}}, {
            g for g in grants if g.split(".")[0] in AREAS}

    msb, retail = offered()
    assert msb == MONTHLY | {"return_checks.read"}
    assert retail == set(BOXES) - {"expenses.delete", "expense_categories.delete"}
    set_store_modules(sid, "module_money_services", enabled=False)
    assert offered() == (set(), retail)
    assert not check_permission("admin", sid, "monthly", "read")
    set_store_modules(sid, "module_money_services", enabled=True)
    assert offered() == (msb, retail)
    set_store_modules(sid, "module_day_close", enabled=False)
    assert offered() == (msb, set())


def test_an_employees_msb_boxes_follow_money_services():
    """A role says what it said; at a shop its money services' boxes open
    nothing, on the server too, and the bell says nothing of them."""
    from datetime import date

    from api.Core.Permissions import resolve_user_grants
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.Notifications.Services.bell.sources import (
        batches, daily_book,
    )
    sid = new_shop("msb_hybrid", timezone="America/Chicago")
    set_store_modules(sid, "module_day_close")
    areas = ("transfers", "customers", "batches", "daily_book", "return_checks",
             "monthly", "money_services", "month_close", "profit_split")
    grid = {a: dict.fromkeys(actions_for(a), True) for a in (
        *areas, "expenses", "reports", "day_lock", "bank_sync")}
    c, token = make_employee_client(sid, permissions=grid)
    h = _h(token)
    urls = ("/monthly/2026/11",
            f"/daily/{sid}/period?from=2026-11-01&to=2026-11-02",
            f"/transfers?store_ids={sid}", "/batches", "/return-checks",
            f"/customers/search?store_id={sid}&q=maria")

    def opened():
        codes = {u: c.get(f"/api/v2{u}", headers=h).status_code for u in urls}
        # 404: a month nobody saved yet.
        assert set(codes.values()) <= {200, 403, 404}, codes
        return {u for u, code in codes.items() if code != 403}

    def held():
        return {p.split(".")[0] for p in c.get(
            "/api/v2/auth/session-status", headers=h).json()["permissions"]}

    with db_session():
        from api.Core.Clock import store_local_today
        from datetime import timedelta
        db.session.add(DailyReport(
            store_id=sid, taxable_sales=1.0,
            report_date=store_local_today(db.session, sid) - timedelta(days=1)))
        db.session.commit()

    def bell():
        items = c.get("/api/v2/notifications/bell", headers=h).json()["items"]
        return {i["kind"] for i in items}

    assert opened() == set(urls)
    assert set(areas) <= held()
    assert "daily_book.unlocked" in bell()
    set_store_modules(sid, "module_money_services", enabled=False)
    assert opened() == set()
    assert not set(areas) & held()
    assert {"expenses", "reports", "bank_sync"} <= held()
    assert "daily_book.unlocked" not in bell()
    for source in (daily_book.UNLOCKED, daily_book.DUE_BACK, batches.ACH_REVIEW):
        assert source.module == "module_money_services"
    # What was saved stays saved: on again, it all works again.
    from api.Modules.Tenancy.Models import User
    with db_session():
        uid = db.session.query(User).filter_by(store_id=sid, role="employee").one().id
    assert ("monthly", "read") in resolve_user_grants(uid, "employee", sid)
    set_store_modules(sid, "module_money_services", enabled=True)
    assert opened() == set(urls)
    assert set(areas) <= held()


def test_switches_that_cannot_be_read_close_no_money_services(monkeypatch):
    """A moment of trouble never locks a money services store out of its
    own pages."""
    from api.Core.Permissions import admin_modules
    sid = new_shop("msb_hybrid")

    def broken(store_id):
        raise RuntimeError("no database")

    assert check_permission("employee", sid, "transfers", "read")
    monkeypatch.setattr(admin_modules, "_store_entry", broken)
    assert check_permission("employee", sid, "transfers", "read")


# ── The day the boxes arrive ─────────────────────────────────

NONE = "__none__"
MARKERS = (
    "casbin_split:expenses", "casbin_actions:retail_pl",
    "casbin_cleared:retail_pl_delete", "admin_boxes_moved:expenses",
)


def _boot():
    from api.Core.Permissions.split_resources import split_store_boxes
    with db_session():
        return split_store_boxes(db.session)


def _arrive():
    """The boot of the release, on a database from before it."""
    from api.Modules.Superadmin.Models import PlatformSetting
    with db_session():
        db.session.query(PlatformSetting).filter(
            PlatformSetting.key.in_(MARKERS)).delete()
        db.session.commit()
    assert _boot() is True


def _rows(store_id, subject, rows):
    from api.Core.Permissions import _replace_subject_rows
    _replace_subject_rows(str(store_id), {subject: rows})


def _mine(sid, person=987001):
    from api.Core.Permissions import resolve_grants
    return {
        f"{r}.{a}" for r, a in resolve_grants("employee", sid, user_id=person)
        if r in AREAS
    }


READS = {"retail_pl.read", "expenses.read"}
TYPES = READS | {
    "retail_pl.update", "expenses.create", "expenses.update",
    "expense_categories.update",
}


@pytest.mark.parametrize("had, gets", [
    ([("monthly", "read"), ("monthly", "update")], TYPES),
    ([("monthly", "read")], READS),
    # Turned off: stays off, whatever the Employee row below says.
    ([("monthly", NONE)], set()),
    # A set saved while the area held only its Delete names it already.
    ([("monthly", "read"), ("monthly", "update"), ("retail_pl", NONE)], TYPES),
    ([("monthly", "read"), ("retail_pl", NONE)], READS),
    ([("monthly", "read"), ("monthly", "update"), ("retail_pl", "delete")],
     TYPES | {"expenses.delete"}),
    ([("monthly", "read"), ("retail_pl", "delete")], READS | {"expenses.delete"}),
    # Never said anything of either: the store's Employee row answers.
    ([("customers", "read")], set()),
])
def test_the_boxes_are_copied_once(had, gets):
    """Rows 78 and 80: whoever had it has it, whoever had it off has it
    off, and what is taken away later stays away."""
    from api.Modules.Tenancy.Models import StoreRole, StoreRolePermission
    sid = new_shop()
    give_admin_boxes(sid, "expenses.delete")
    _rows(sid, "user:987001", had)
    with db_session():
        role = StoreRole(store_id=sid, name="Old Role")
        db.session.add(role)
        db.session.flush()
        role_id = int(role.id)
        for area, action in had:
            if action != NONE:  # a saved role stores only what is on
                db.session.add(StoreRolePermission(
                    store_id=sid, role_id=role_id, resource=area, action=action))
        db.session.commit()
    _arrive()
    assert _mine(sid) == gets

    def saved():
        with db_session():
            rows = [
                f"{p.resource}.{p.action}"
                for p in db.session.get(StoreRole, role_id).permissions
            ]
        assert len(rows) == len(set(rows))
        return {r for r in rows if r.split(".")[0] in AREAS}

    if had != [("customers", "read")]:
        assert saved() == gets
    # Taken away, then a restart.
    _rows(sid, "user:987001", [("monthly", "read"), ("monthly", "update"),
                               ("expenses", NONE), ("retail_pl", "read")])
    _boot()
    assert _mine(sid) == {"retail_pl.read"}


@pytest.mark.parametrize("was, now", [
    ({"retail_pl.delete": True}, {"expenses.delete": True}),
    ({"retail_pl.delete": False, "reports.read": False},
     {"expenses.delete": False, "reports.read": False}),
    ({"monthly.update": False}, {
        "monthly.update": False, "retail_pl.update": False,
        "expenses.create": False, "expenses.update": False,
        "expense_categories.update": False,
    }),
    ({"catalog.delete": True}, {"catalog.delete": True}),
    (None, None),
])
def test_the_delete_box_moves(was, now):
    """What the platform had set on one store's Admin moves with it."""
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Tenancy.Models import Store
    sid = new_shop()
    with db_session():
        db.session.get(Store, sid).admin_boxes = was
        db.session.commit()
    _arrive()
    forget_store_modules(sid)
    with db_session():
        assert db.session.get(Store, sid).admin_boxes == now
    assert check_permission("admin", sid, "expenses", "delete") is bool(
        (now or {}).get("expenses.delete"))
    assert check_permission("admin", sid, "retail_pl", "read")
    assert not check_permission("admin", sid, "retail_pl", "delete")
