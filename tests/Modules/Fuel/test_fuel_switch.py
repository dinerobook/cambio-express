"""Who has the Fuel page (owner, 2026-12-28): on by itself in every
Retail store, with its switch kept for a store that has no pumps.

Each test is a row of ``api/Modules/Fuel/SCENARIOS.md``."""
import random
from dataclasses import asdict
from datetime import date, timedelta

import pytest

from api.Modules.Billing.Services.feature_flags import (
    enabled_module_flags, opt_in_flag_enabled, store_feature_enabled,
    stores_feature_enabled,
)
from api.Modules.Fuel.Services import FUEL_FLAG, fuel_enabled
from tests._app import db, db_session
from tests._modules import clear_store_modules, set_store_modules
from tests._unique import unique
from tests.conftest import login_admin, login_superadmin, make_employee_client
from tests.Modules.Fuel.test_fuel_book import _fgm
from tests.Modules.RetailPL.test_retail_pl import (
    _bank, _change, _day, _fuel_category, _pl, _typed,
)

RETAIL_TYPES = ("cstore", "gas_station", "grocery")
DAY_CLOSE = "module_day_close"
DAY = date(2026, 11, 10)


def _new_store(business="cstore"):
    """A store as sign-up leaves it: no switch touched."""
    from api.Modules.Tenancy.Models import Store, User
    slug = f"fuel-switch-{unique()}"
    with db_session():
        store = Store(name=slug, slug=slug, email=f"{slug}@x.com",
                      plan="basic", business_type=business)
        db.session.add(store)
        db.session.flush()
        admin = User(store_id=store.id, username=f"{slug}@x.com",
                     full_name="Admin", role="admin")
        admin.set_password("testpass123!")
        db.session.add(admin)
        db.session.commit()
        return store.id


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _on(store_id):
    """What every reader of the switch answers, which must agree."""
    from api.Core.Permissions.admin_modules import (
        forget_store_modules, store_open_modules,
    )
    from api.Modules.Tenancy.Models import Store
    forget_store_modules(store_id)
    with db_session():
        store = db.session.get(Store, store_id)
        answers = {
            fuel_enabled(db.session, store_id),
            opt_in_flag_enabled(db.session, store_id, FUEL_FLAG),
            store_feature_enabled(db.session, store, FUEL_FLAG),
            stores_feature_enabled(db.session, [store], FUEL_FLAG)[store_id],
            FUEL_FLAG in enabled_module_flags(db.session, store),
            FUEL_FLAG in store_open_modules(store_id),
        }
    assert len(answers) == 1, answers
    return answers.pop()


def _seed_registry():
    from api.Core.Bootstrap import seed_feature_flags
    with db_session():
        seed_feature_flags(db.session)


def _stored_default(value):
    """The switch's row as a database holds it: False on live, where it
    was seeded while the page was being built; None = no row."""
    from api.Modules.Billing.Models import FeatureFlag
    _seed_registry()
    with db_session():
        row = db.session.query(FeatureFlag).filter_by(key=FUEL_FLAG).one()
        if value is None:
            db.session.delete(row)
        else:
            row.enabled_by_default = value
        db.session.commit()


def _admin_view(client, store_id):
    """(in the sidebar, the page's answer, the Admin holds its box)."""
    from api.Core.Permissions.admin_modules import admin_grants
    h = _h(login_admin(client, store_id))
    features = client.get("/api/v2/auth/session-status", headers=h)
    day = client.get(f"/api/v2/fuel/day/{DAY.isoformat()}", headers=h)
    return (
        FUEL_FLAG in features.get_json()["features"], day.status_code,
        ("fuel_setup", "update") in admin_grants(store_id, ["fuel_setup"]),
    )


@pytest.mark.parametrize("business", RETAIL_TYPES)
def test_on_by_itself_in_every_retail_store(client, business):
    sid = _new_store(business)
    assert _on(sid) is True
    assert _admin_view(client, sid) == (True, 200, True)


def test_a_money_services_store_has_no_fuel(client):
    sid = _new_store("msb_hybrid")
    assert _on(sid) is False
    assert _admin_view(client, sid) == (False, 404, False)


def test_fuel_comes_and_goes_with_day_close(client):
    sid = _new_store("msb_hybrid")
    set_store_modules(sid, DAY_CLOSE)
    assert _on(sid) is True
    assert _admin_view(client, sid) == (True, 200, True)
    set_store_modules(sid, DAY_CLOSE, enabled=False)
    assert _on(sid) is False
    assert _admin_view(client, sid) == (False, 404, False)
    # A Retail store whose Day close is taken away loses it as well.
    shop = _new_store("cstore")
    set_store_modules(shop, DAY_CLOSE, enabled=False)
    assert _on(shop) is False


def test_a_store_without_pumps_switches_it_off(client):
    _seed_registry()
    shop, neighbour = _new_store("grocery"), _new_store("gas_station")
    sa = _h(login_superadmin(client))
    url = f"/api/v2/feature-flags/{FUEL_FLAG}/stores/{shop}"
    assert client.put(url, headers=sa, json={"enabled": False}).status_code == 200
    assert _on(shop) is False
    assert _admin_view(client, shop) == (False, 404, False)
    assert _on(neighbour) is True


def test_off_and_on_again_keeps_what_was_typed(client):
    sid = _new_store("gas_station")
    h = _h(login_admin(client, sid))
    made = client.post("/api/v2/fuel/grades", headers=h,
                       json={"code": "001", "name": "Regular"})
    assert made.status_code == 201, made.text
    set_store_modules(sid, FUEL_FLAG, enabled=False)
    assert client.get("/api/v2/fuel/grades", headers=h).status_code == 404
    set_store_modules(sid, FUEL_FLAG)
    grades = client.get("/api/v2/fuel/grades", headers=h).get_json()["grades"]
    assert [g["name"] for g in grades] == ["Regular"]


def test_the_switch_wins_over_the_module(client):
    msb, shop = _new_store("msb_hybrid"), _new_store("cstore")
    set_store_modules(msb, FUEL_FLAG)
    set_store_modules(shop, FUEL_FLAG, enabled=False)
    assert _on(msb) is True
    assert _on(shop) is False
    # On, yet its Admin has no Daily book: the page waits for it.
    assert _admin_view(client, msb) == (True, 403, True)
    set_store_modules(msb, DAY_CLOSE)
    assert _admin_view(client, msb) == (True, 200, True)


def test_back_to_the_default_follows_day_close(client):
    _seed_registry()
    sa = _h(login_superadmin(client))
    for business, by_itself in (("cstore", True), ("msb_hybrid", False)):
        sid = _new_store(business)
        set_store_modules(sid, FUEL_FLAG, enabled=not by_itself)
        assert _on(sid) is not by_itself
        assert client.delete(
            f"/api/v2/feature-flags/{FUEL_FLAG}/stores/{sid}", headers=sa,
        ).status_code == 204
        assert _on(sid) is by_itself


@pytest.mark.parametrize("stored", [False, True, None])
def test_the_old_stored_default_is_not_read(stored):
    _stored_default(stored)
    assert _on(_new_store("cstore")) is True
    assert _on(_new_store("msb_hybrid")) is False


@pytest.mark.parametrize("stored", [False, True])
def test_the_superadmin_page_says_what_the_store_has(client, stored):
    _stored_default(stored)
    sa = _h(login_superadmin(client))

    def row(sid):
        rows = client.get(
            f"/api/v2/superadmin/stores/{sid}/features", headers=sa,
        ).get_json()["rows"]
        r = next(r for r in rows if r["key"] == FUEL_FLAG)
        return r["default"], r["override"], r["effective"]

    shop, msb = _new_store("cstore"), _new_store("msb_hybrid")
    assert row(shop) == (True, None, True)
    assert row(msb) == (False, None, False)
    set_store_modules(msb, DAY_CLOSE)
    assert row(msb) == (True, None, True)
    set_store_modules(shop, FUEL_FLAG, enabled=False)
    assert row(shop) == (True, False, False)
    clear_store_modules(shop, FUEL_FLAG)
    assert row(shop) == (True, None, True)


def test_one_store_and_many_get_the_same_answer():
    from api.Modules.Tenancy.Models import Store
    sids = []
    for business in (*RETAIL_TYPES, "msb_hybrid"):
        for day_close in (None, True, False):
            for switch in (None, True, False):
                sid = _new_store(business)
                if day_close is not None:
                    set_store_modules(sid, DAY_CLOSE, enabled=day_close)
                if switch is not None:
                    set_store_modules(sid, FUEL_FLAG, enabled=switch)
                retail = (
                    day_close if day_close is not None
                    else business in RETAIL_TYPES
                )
                sids.append((sid, retail if switch is None else switch))
    with db_session():
        stores = [db.session.get(Store, sid) for sid, _ in sids]
        assert stores_feature_enabled(db.session, stores, FUEL_FLAG) == dict(sids)
        for store, (sid, want) in zip(stores, sids):
            assert store_feature_enabled(db.session, store, FUEL_FLAG) is want
            assert fuel_enabled(db.session, sid) is want


# ── The P&L of a store that never opens the page ───────────────


def _same_on_and_off(sid):
    """The whole statement, every line, note and total, compared."""
    set_store_modules(sid, FUEL_FLAG, enabled=False)
    with db_session():
        off = _pl(sid)
    clear_store_modules(sid, FUEL_FLAG)
    with db_session():
        assert fuel_enabled(db.session, sid)
        on = _pl(sid)
    assert asdict(on) == asdict(off)
    assert on.net_profit_cents == off.net_profit_cents
    return on


def test_no_pumps_changes_nothing_on_the_pl():
    sid = _new_store("cstore")
    with db_session():
        _day(sid, DAY, taxable=250_000, sales_tax=20_000)
        _typed(sid, "goods", 90_000)
    assert _same_on_and_off(sid).fuel is None


def test_fuel_with_no_grade_set_up_keeps_the_pl():
    sid = _new_store("gas_station")
    with db_session():
        # One day on the Daily book, one only the register knows.
        for day in (DAY, DAY + timedelta(days=1)):
            _fgm(sid, day, {"001": [(100, 35_000)], "003": [(20, 9_000)]})
        _day(sid, DAY, fuel_amount=44_000)
    pl = _same_on_and_off(sid)
    assert pl.fuel.no_cost_sales_cents == 44_000
    assert pl.checks.fuel_days_differ == []


@pytest.mark.parametrize("seed", range(20))
def test_typed_fuel_bills_keep_the_pl(seed):
    """Random stores that type or feed their fuel bills and never open
    the Fuel page: with it on, not one figure or note moves."""
    rng = random.Random(seed)
    sid = _new_store(rng.choice(RETAIL_TYPES))
    with db_session():
        bank_fuel = _fuel_category(sid)
        for n in range(rng.randint(1, 12)):
            day = date(2026, 11, 1) + timedelta(days=2 * n)
            fuel = rng.choice([0, rng.randint(1, 900_000)])
            sent = fuel + rng.choice([0, 0, rng.randint(-500, 500)])
            if rng.random() < 0.8:
                _day(sid, day, taxable=rng.randint(0, 500_000), fuel_amount=fuel)
            if rng.random() < 0.7:
                _fgm(sid, day, {
                    "001": [(rng.uniform(1, 2_000), max(sent, 0))],
                })
        for _ in range(rng.randint(0, 3)):
            day = date(2026, rng.choice([9, 10, 11]), rng.randint(1, 28))
            if rng.random() < 0.5:
                _typed(sid, "fuel", rng.randint(1, 2_000_000), day)
            else:
                _bank(sid, bank_fuel, -rng.randint(1, 2_000_000), day)
        if rng.random() < 0.3 and _pl(sid).fuel is not None:
            _change(sid, "fuel_cost", rng.randint(1, 500_000))
    _same_on_and_off(sid)


# ── Who sees it, and which store ───────────────────────────────


def test_the_daily_books_box_still_decides():
    sid = _new_store("gas_station")
    url = f"/api/v2/fuel/day/{DAY.isoformat()}"
    c, token = make_employee_client(
        sid, permissions={"day_close": {"read": False}},
    )
    assert c.get(url, headers=_h(token)).status_code == 403
    c, token = make_employee_client(
        sid, username_suffix="sees", permissions={"day_close": {"read": True}},
    )
    assert c.get(url, headers=_h(token)).status_code == 200


def test_an_employee_sees_it_with_the_daily_book():
    sid = _new_store("gas_station")
    c, token = make_employee_client(sid)
    h = _h(token)
    for path in (f"day/{DAY.isoformat()}", "invoices", "payments", "payments/open"):
        assert c.get(f"/api/v2/fuel/{path}", headers=h).status_code == 200, path
    assert c.post("/api/v2/fuel/grades", headers=h,
                  json={"code": "001", "name": "Regular"}).status_code == 403


def _business(store_id, business):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).business_type = business
        db.session.commit()


def test_a_changed_business_type_changes_it():
    sid = _new_store("msb_hybrid")
    _business(sid, "grocery")
    assert _on(sid) is True
    _business(sid, "msb_hybrid")
    assert _on(sid) is False


@pytest.mark.parametrize("business", ["", "liquor"])
def test_an_unknown_business_type_goes_with_day_close(business):
    from api.Modules.Tenancy.Models import Store
    sid = _new_store(business)
    with db_session():
        day_close = store_feature_enabled(
            db.session, db.session.get(Store, sid), DAY_CLOSE,
        )
    assert _on(sid) is day_close
