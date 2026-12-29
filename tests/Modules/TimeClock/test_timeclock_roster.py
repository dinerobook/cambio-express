"""The time clock's own roster (2026-12-09).

The time clock and the shift schedule used to read the store's people
from ``/transfers/employees``, which asks the Money services box. Since
the Admin holds only the boxes of the modules switched on, a store with
Money services off (a convenience store) had no time clock: "Couldn't
load the store roster." ``/timeclock/roster`` answers to the time clock
(View) or the schedule (Payroll Edit) instead.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, login_employee


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _money_services_off(store_id):
    from api.Core.Permissions.admin_modules import forget_store_modules
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        db.session.add(StoreFeatureOverride(
            store_id=store_id, flag_key="module_money_services", enabled=False,
        ))
        db.session.commit()
    forget_store_modules(store_id)


def _person(store_id, name, *, active=True):
    from api.Modules.Tenancy.Models import StoreEmployee
    with db_session():
        e = StoreEmployee(store_id=store_id, name=name, is_active=active)
        db.session.add(e)
        db.session.commit()
        return e.id


def test_the_admin_of_a_store_without_money_services_gets_the_roster(
    client, test_store_id,
):
    ana = _person(test_store_id, "Ana")
    _person(test_store_id, "Gone", active=False)
    _money_services_off(test_store_id)
    tok = login_admin(client, test_store_id)
    # The transfer form's list is closed to this store now...
    assert client.get("/api/v2/transfers/employees", headers=_h(tok)).status_code == 403
    # ...the time clock's is not, and holds only the active people.
    r = client.get("/api/v2/timeclock/roster", headers=_h(tok))
    assert r.status_code == 200, r.text
    assert r.get_json()["employees"] == [
        {"id": ana, "name": "Ana", "payroll_enabled": True},
    ]


def test_the_roster_needs_the_time_clock_or_the_schedule(client, test_store_id):
    from api.Core.Permissions import set_user_permissions
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=test_store_id, username="nobox@x.com", role="employee",
                 is_active=True)
        u.set_password("pw12345678")
        db.session.add(u)
        db.session.commit()
        uid = u.id
    _person(test_store_id, "Ana")
    set_user_permissions(test_store_id, uid, {"reports": {"read": True}})
    tok = login_employee(client, test_store_id, "nobox@x.com", "pw12345678")
    assert client.get("/api/v2/timeclock/roster", headers=_h(tok)).status_code == 403
    set_user_permissions(test_store_id, uid, {"time_clock": {"read": True}})
    tok = login_employee(client, test_store_id, "nobox@x.com", "pw12345678")
    r = client.get("/api/v2/timeclock/roster", headers=_h(tok))
    assert r.status_code == 200
    # The Time clock offers only people on payroll, so it is told who is.
    assert [e["payroll_enabled"] for e in r.get_json()["employees"]] == [True]
    set_user_permissions(test_store_id, uid, {"payroll": {"update": True}})
    tok = login_employee(client, test_store_id, "nobox@x.com", "pw12345678")
    r = client.get("/api/v2/timeclock/roster", headers=_h(tok))
    assert [e["payroll_enabled"] for e in r.get_json()["employees"]] == [True]
