"""The dashboard's profit tile shows the store's Monthly P&L net —
the same number /monthly shows — not the legacy
``MonthlyFinancial.net_income`` property (which drops
``bank_charges_total`` and the profit distribution)."""
from tests._app import db, db_session
from tests.conftest import login_admin


def _seed_month(store_id, year, month):
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=store_id, year=year, month=month,
            taxable_sales=1000.0, bank_charges_total=100.0,
            over_short=50.0, profit_distributed=200.0,
        ))
        db.session.commit()


def test_dashboard_month_net_matches_monthly_pl(client, test_store_id):
    from api.Core.Clock import local_today
    today = local_today("")
    _seed_month(test_store_id, today.year, today.month)
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    monthly = client.get(
        f"/api/v2/monthly/{today.year}/{today.month}", headers=h,
    )
    assert monthly.status_code == 200, monthly.get_data(as_text=True)
    pl_net = monthly.get_json()["report"]["net_profit"]
    # 1000 income + 50 over − (100 bank + 200 distributed)
    assert pl_net == 950.0
    summary = client.get("/api/v2/dashboard/summary", headers=h).get_json()
    assert summary["pl_month"]["net_profit"] == pl_net


def test_dashboard_month_net_is_zero_without_a_pl_row(client, test_store_id):
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    summary = client.get("/api/v2/dashboard/summary", headers=h).get_json()
    assert summary["pl_month"]["net_profit"] == 0


def test_a_retail_only_store_never_shows_the_msb_months_net(client, test_store_id):
    """Its tile is the Retail P&L; the Monthly P&L is not its book."""
    from api.Core.Clock import local_today
    from api.Modules.Billing.Models import StoreFeatureOverride
    today = local_today("")
    _seed_month(test_store_id, today.year, today.month)
    with db_session():
        for key, on in (("module_day_close", True), ("module_money_services", False)):
            db.session.add(StoreFeatureOverride(
                store_id=test_store_id, flag_key=key, enabled=on,
            ))
        db.session.commit()
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    summary = client.get("/api/v2/dashboard/summary", headers=h).get_json()
    assert summary["pl_month"]["retail"] is True
    assert summary["pl_month"]["net_profit"] == 0
