"""The dashboard's Monthly P&L tile (`pl_month`, owner 2026-11-27).

For whoever holds the Monthly P&L's box, as the page itself (owner,
2026-12-30; Admins only before): the figures leave the server for
nobody else. Not an employee without it, not an Admin whose access
takes it away, not an accountant (no Dashboard at all). The
numbers are `summarize_monthly`'s, so the tile and /monthly agree, and
`to_reconcile` is the Bank page's own To reconcile count.
"""
from datetime import datetime

from tests._app import db, db_session
from tests.conftest import login_admin, login_employee


SUMMARY = "/api/v2/dashboard/summary?one=1"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _mk_user(store_id, username, role, password="emppass1234"):
    from api.Modules.Tenancy.Models import User
    with db_session():
        u = User(store_id=store_id, username=username, role=role,
                 is_active=True, full_name=username)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        return u.id


def _seed_month(store_id, year, month):
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=store_id, year=year, month=month,
            taxable_sales=1000.0, bank_charges_total=100.0,
            over_short=50.0, profit_distributed=200.0,
        ))
        db.session.commit()


def _seed_bank_rows(store_id, *, untagged=2, tagged=1):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    with db_session():
        a = StripeBankAccount(
            store_id=store_id, stripe_account_id="fcacc_tile",
            institution_name="Bank", last4="0230", enabled=True,
        )
        db.session.add(a)
        db.session.commit()
        n = 0
        for slug in [""] * untagged + ["pl_credit_card_fees"] * tagged:
            n += 1
            db.session.add(BankTransaction(
                store_id=store_id, stripe_bank_account_id=a.id,
                stripe_transaction_id=f"txn_tile_{n}", amount_cents=-500,
                description="X", category_slug=slug,
                posted_at=datetime(2026, 11, 20, 10), status="posted",
            ))
        db.session.commit()


def _bank_sync(store_id, on):
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        db.session.add(StoreFeatureOverride(
            store_id=store_id, flag_key="bank_sync", enabled=on,
        ))
        db.session.commit()


# ── grant ────────────────────────────────────────────────────


def test_admin_gets_the_tile_with_the_monthly_pl_figures(client, test_store_id):
    from api.Core.Clock import local_today
    today = local_today("")
    _seed_month(test_store_id, today.year, today.month)
    h = _h(login_admin(client, test_store_id))
    report = client.get(
        f"/api/v2/monthly/{today.year}/{today.month}", headers=h,
    ).get_json()["report"]
    tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
    assert tile["year"] == today.year and tile["month"] == today.month
    assert tile["total_income"] == report["total_income"] == 1050.0
    assert tile["total_expenses"] == report["total_expenses"] == 100.0
    assert tile["net_profit"] == report["net_profit"] == 950.0
    assert tile["days_entered"] == report["days_entered"]


def test_admin_tile_reads_zero_before_anything_is_entered(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
    assert tile["total_income"] == 0.0
    assert tile["total_expenses"] == 0.0
    assert tile["net_profit"] == 0.0
    assert tile["days_entered"] == 0


def test_to_reconcile_is_the_bank_pages_count(client, test_store_id):
    _seed_bank_rows(test_store_id, untagged=2, tagged=1)
    h = _h(login_admin(client, test_store_id))
    tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
    assert tile["to_reconcile"] == 2
    page = client.get(
        "/api/v2/bank/transactions?tab=to_reconcile", headers=h,
    ).get_json()
    assert page["to_reconcile_count"] == 2


# ── deny ─────────────────────────────────────────────────────


def test_to_reconcile_is_null_when_the_store_has_no_bank_sync(
    client, test_store_id,
):
    _seed_bank_rows(test_store_id)
    _bank_sync(test_store_id, False)
    h = _h(login_admin(client, test_store_id))
    tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
    assert tile is not None
    assert tile["to_reconcile"] is None


def test_to_reconcile_is_null_for_an_admin_who_cannot_tag_bank_rows(
    client, test_store_id,
):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    _seed_bank_rows(test_store_id)
    uid = _mk_user(test_store_id, "tile_admin_nobank", "admin")
    set_user_permissions(test_store_id, uid, {
        "monthly": {"read": True}, "dashboard_overview": {"read": True},
    })
    try:
        h = _h(login_employee(client, test_store_id, "tile_admin_nobank",
                              password="emppass1234"))
        tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
        assert tile is not None
        assert tile["to_reconcile"] is None
    finally:
        clear_user_permissions(test_store_id, uid)


def test_admin_whose_access_removes_the_pl_gets_no_tile(client, test_store_id):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    uid = _mk_user(test_store_id, "tile_admin_nopl", "admin")
    set_user_permissions(test_store_id, uid, {
        "users": {"read": True}, "dashboard_overview": {"read": True},
    })
    try:
        h = _h(login_employee(client, test_store_id, "tile_admin_nopl",
                              password="emppass1234"))
        summary = client.get(SUMMARY, headers=h).get_json()
        assert summary["view"] == "overview"
        assert summary["pl_month"] is None
    finally:
        clear_user_permissions(test_store_id, uid)


def test_revoking_the_pl_takes_the_tile_away_live(client, test_store_id):
    """Revoke: the same signed-in Admin loses the tile on the next
    load once the P&L is taken off their access."""
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    uid = _mk_user(test_store_id, "tile_admin_revoke", "admin")
    h = _h(login_employee(client, test_store_id, "tile_admin_revoke",
                          password="emppass1234"))
    try:
        assert client.get(SUMMARY, headers=h).get_json()["pl_month"] is not None
        set_user_permissions(test_store_id, uid, {
            "users": {"read": True}, "dashboard_overview": {"read": True},
        })
        resp = client.get(SUMMARY, headers=h)
        if resp.status_code == 200:
            assert resp.get_json()["pl_month"] is None
        else:
            # A permission change may end the session; either way no
            # figure reaches the old token.
            assert resp.status_code == 401
    finally:
        clear_user_permissions(test_store_id, uid)


def test_whoever_holds_the_pl_gets_the_tile(client, test_store_id):
    """An employee without the P&L has no figure of it; given it, they
    see the tile an Admin sees, whatever the role is called."""
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    from api.Core.Clock import local_today
    today = local_today("")
    _seed_month(test_store_id, today.year, today.month)
    _mk_user(test_store_id, "tile_emp_plain", "employee")
    plain = client.get(SUMMARY, headers=_h(login_employee(
        client, test_store_id, "tile_emp_plain", password="emppass1234",
    ))).get_json()
    assert plain["pl_month"] is None
    assert "net_profit" not in str(plain)

    uid = _mk_user(test_store_id, "tile_emp_pl", "employee")
    set_user_permissions(test_store_id, uid, {
        "monthly": {"read": True}, "reports": {"read": True},
        "bank_sync": {"read": True, "update": True},
        "dashboard": {"read": True},
    })
    try:
        h = _h(login_employee(client, test_store_id, "tile_emp_pl",
                              password="emppass1234"))
        summary = client.get(SUMMARY, headers=h).get_json()
        admin = client.get(
            SUMMARY, headers=_h(login_admin(client, test_store_id)),
        ).get_json()
        assert summary["pl_month"] == admin["pl_month"]
        assert summary["pl_month"]["net_profit"] == 950.0
        assert summary["pl_month"]["to_reconcile"] == 0
        # The P&L's card, not the store's other numbers.
        assert summary["sales"] is None and summary["clocked_in"] is None
    finally:
        clear_user_permissions(test_store_id, uid)


def test_accountant_gets_no_store_dashboard(client, test_store_id):
    _mk_user(test_store_id, "tile_acct", "accountant", password="acctpass1234")
    h = _h(login_employee(client, test_store_id, "tile_acct",
                          password="acctpass1234"))
    resp = client.get(SUMMARY, headers=h)
    assert resp.status_code in (403, 404)
    assert "pl_month" not in resp.get_data(as_text=True)


def test_store_scope_the_tile_counts_only_this_stores_bank_rows(
    client, test_store_id,
):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other tile store", slug="other-tile-store", plan="trial")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    _seed_bank_rows(other_id, untagged=3, tagged=0)
    h = _h(login_admin(client, test_store_id))
    tile = client.get(SUMMARY, headers=h).get_json()["pl_month"]
    assert tile["to_reconcile"] == 0


# ── The Retail P&L's card ────────────────────────────────────


def _retail_month(store_id):
    """A day on the Retail Daily book, 600.00 of profit."""
    from api.Modules.StoreBook.Models import StoreDailyEntry
    from tests._app import store_today
    today = store_today()
    first = today.replace(day=1)
    with db_session():
        db.session.add(StoreDailyEntry(
            store_id=store_id, entry_date=first,
            taxable_sales_cents=1_000_00, paid_out_purchases_cents=400_00,
            typed_zeros="paid_out_purchases",      # as a person's typing says it
        ))
        db.session.commit()
    return first, today


def test_a_retail_store_gets_its_retail_profit(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, test_store_id).business_type = "cstore"
        db.session.commit()
    first, today = _retail_month(test_store_id)
    h = _h(login_admin(client, test_store_id))
    summary = client.get(SUMMARY, headers=h).get_json()
    tile = summary["retail_pl_month"]
    page = client.get(
        f"/api/v2/retail-pl?from={first}&to={today}", headers=h,
    ).get_json()
    assert summary["pl_month"] is None
    assert tile["total_income"] == page["gross_profit_cents"] / 100 == 600.0
    assert tile["net_profit"] == page["net_profit_cents"] / 100
    assert tile["days_entered"] == 1


def test_both_businesses_have_both_cards(client, test_store_id):
    """Row 83 of RetailPL ``SCENARIOS.md``: a card for each, by its own
    box, and neither has the other's money."""
    from tests._modules import turn_on_retail
    from tests.conftest import make_employee_client
    turn_on_retail(test_store_id)
    first, _today = _retail_month(test_store_id)
    _seed_month(test_store_id, first.year, first.month)
    _seed_bank_rows(test_store_id, untagged=2, tagged=0)
    summary = client.get(
        SUMMARY, headers=_h(login_admin(client, test_store_id))).get_json()
    assert summary["pl_month"]["net_profit"] == 950.0
    assert summary["retail_pl_month"]["net_profit"] == 600.0
    # What waits in Reconcile is said once.
    assert summary["pl_month"]["to_reconcile"] == 2
    assert summary["retail_pl_month"]["to_reconcile"] is None
    for box, card, other in (
        ("monthly", "pl_month", "retail_pl_month"),
        ("retail_pl", "retail_pl_month", "pl_month"),
    ):
        c, token = make_employee_client(test_store_id, permissions={
            "dashboard": {"read": True}, box: {"read": True},
            "bank_sync": {"read": True, "update": True},
        })
        said = c.get(SUMMARY, headers=_h(token)).get_json()
        assert said[other] is None
        assert said[card]["net_profit"] == summary[card]["net_profit"]
        assert said[card]["to_reconcile"] == 2


def test_a_store_with_money_services_alone_has_no_retail_card(
    client, test_store_id,
):
    h = _h(login_admin(client, test_store_id))
    summary = client.get(SUMMARY, headers=h).get_json()
    assert summary["pl_month"] is not None
    assert summary["retail_pl_month"] is None
