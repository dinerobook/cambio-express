"""Drilldown migration Batch 1 — sales-by-{company,service-type,employee}
and cashier-productivity move to React.

GET /reports/<slug> 301 to /app/*.
CSV exports (/reports/<slug>.csv) stay on Flask as direct
downloads. The data envelope is fetched by the SPA from
/api/v2/reports/<api-slug>.
"""
from tests._app import db, db_session


_MIGRATED_BATCH = [
    ("sales-by-company",      "sales-by-company"),
    ("sales-by-service-type", "sales-by-service-type"),
    ("sales-by-employee",     "sales-by-employee"),
    ("cashier-productivity",  "cashier-productivity"),
]


def _admin_session_login(client, store_id):
    from api.Modules.Tenancy.Models import Store, User
    from tests._app import db
    with db_session():
        u = db.session.query(User).filter_by(store_id=store_id, role="admin").first()
        uid = u.id
        s = db.session.get(Store, store_id)
        s.plan = "pro"; s.billing_cycle = "monthly"
        db.session.commit()


def test_admin_drilldown_routes_redirect_to_spa(client, test_store_id):
    _admin_session_login(client, test_store_id)
    for flask_slug, _api_slug in _MIGRATED_BATCH:
        resp = client.get(
            f"/reports/{flask_slug}", follow_redirects=False,
        )
        assert resp.status_code == 301, f"slug={flask_slug}"
        assert resp.headers["Location"] == f"/app/reports/{flask_slug}", (
            f"slug={flask_slug}"
        )


def test_admin_drilldown_csv_routes_on_fastapi(client, test_store_id):
    """CSV exports are JWT-authed FastAPI endpoints. The SPA reads
    them with the bearer token + turns the response into a blob
    download client-side (lib/api.ts::downloadCsv)."""
    from tests.conftest import login_admin
    jwt = login_admin(client, test_store_id)
    headers = {"Authorization": f"Bearer {jwt}"}
    for flask_slug, _api_slug in _MIGRATED_BATCH:
        resp = client.get(
            f"/api/v2/reports/{flask_slug}.csv?store_ids={test_store_id}",
            headers=headers,
        )
        assert resp.status_code == 200, (
            f"slug={flask_slug} {resp.get_data(as_text=True)[:200]}"
        )
        assert resp.mimetype == "text/csv", f"slug={flask_slug}"


def test_drilldown_redirect_preserves_period_query_string(
    client, test_store_id,
):
    _admin_session_login(client, test_store_id)
    resp = client.get(
        "/reports/sales-by-company?from=2026-01-01&to=2026-01-31",
        follow_redirects=False,
    )
    assert resp.status_code == 301
    target = resp.headers["Location"]
    assert target.startswith("/app/reports/sales-by-company?")
    assert "from=2026-01-01" in target
    assert "to=2026-01-31" in target
