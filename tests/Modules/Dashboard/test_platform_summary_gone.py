"""``/api/v2/dashboard/summary`` is a store's landing data only.

It used to answer a superadmin (and platform staff) with the ten
platform figures of the old Platform → Controls page: store counts,
MRR, ARR, new stores, cancellations and the retention queue. Nothing
showed them (the SPA sends a platform login to /superadmin/dashboard),
and revenue, signups and churn left the platform dashboard (owner,
2026-12-04). A platform login has no store here now, so it gets the
same 400 an owner gets, and no figure leaves.
"""
from tests._app import db, db_session


_PLATFORM_KEYS = {
    "total_stores", "active_stores", "trial_stores", "paid_stores",
    "inactive_stores", "mrr_total", "arr_total", "new_stores_30d",
    "cancellations_30d", "retention_queue",
}


def _get(client, token):
    return client.get(
        "/api/v2/dashboard/summary",
        headers={"Authorization": f"Bearer {token}"},
    )


def test_summary_requires_jwt(client):
    assert client.get("/api/v2/dashboard/summary").status_code == 401


def test_superadmin_gets_no_platform_figures(client):
    from tests.conftest import login_superadmin
    resp = _get(client, login_superadmin(client))
    assert resp.status_code == 400
    assert not any(k in resp.text for k in _PLATFORM_KEYS)


def test_admin_gets_the_store_dashboard(client, test_store_id):
    from tests.conftest import login_admin
    resp = _get(client, login_admin(client, test_store_id))
    assert resp.status_code == 200, resp.text
    body = resp.get_json()
    assert body["role"] == "admin"
    assert not _PLATFORM_KEYS & set(body)


def test_employee_gets_the_store_dashboard(test_store_id):
    from tests.conftest import make_employee_client
    c, jwt = make_employee_client(test_store_id)
    resp = _get(c, jwt)
    assert resp.status_code == 200, resp.text
    body = resp.get_json()
    assert body["role"] == "employee"
    assert not _PLATFORM_KEYS & set(body)


def test_owner_is_refused_the_summary(client):
    from api.Modules.Tenancy.Models import User
    from tests.conftest import login_owner
    with db_session():
        u = User(username="slim-owner", full_name="Owner",
                 role="owner", store_id=None)
        u.set_password("ownerpass123")
        db.session.add(u)
        db.session.commit()
    resp = _get(client, login_owner(client, "slim-owner"))
    assert resp.status_code == 400
    assert "total_stores" not in resp.text
