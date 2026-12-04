"""Drilldown migration Batch 5 — final batch.

Migrates:

  - 2 admin stragglers: employee-activity, period-pl
  - 20 superadmin BI reports (since removed, 2026-12-04: the
    superadmin's Reports keeps the audit log only).

All Jinja report templates retired. The cleanup phase removes
the generic _report_page.html chrome too.
"""
from tests._app import db, db_session


# period-pl merged into the Monthly P&L (/monthly/range, 2026-11-27).
_ADMIN_BATCH = ["employee-activity"]


def _admin_session_login(client, store_id):
    from api.Modules.Tenancy.Models import Store, User
    from tests._app import db
    with db_session():
        u = db.session.query(User).filter_by(store_id=store_id, role="admin").first()
        uid = u.id
        s = db.session.get(Store, store_id)
        s.plan = "pro"; s.billing_cycle = "monthly"
        db.session.commit()


def test_admin_stragglers_redirect_to_spa(client, test_store_id):
    _admin_session_login(client, test_store_id)
    for slug in _ADMIN_BATCH:
        resp = client.get(f"/reports/{slug}", follow_redirects=False)
        assert resp.status_code == 301, slug
        assert resp.headers["Location"] == f"/app/reports/{slug}", slug


def test_admin_stragglers_csv_on_fastapi(client, test_store_id):
    from tests.conftest import login_admin
    jwt = login_admin(client, test_store_id)
    headers = {"Authorization": f"Bearer {jwt}"}
    for slug in _ADMIN_BATCH:
        resp = client.get(
            f"/api/v2/reports/{slug}.csv?store_ids={test_store_id}",
            headers=headers,
        )
        assert resp.status_code == 200, slug
        assert resp.mimetype == "text/csv", slug
