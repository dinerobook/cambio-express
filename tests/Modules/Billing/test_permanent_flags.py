"""Upgrades made permanent (owner, 2026-12-16: "make them permanent
features without switches for all"; api/CLAUDE.md invariant 6).

Bank matching, the bell, the P&L Transactions tab, ACH auto-reconcile,
the transfer receipt and returned checks are on for every store:

  * every resolver answers on, whatever override or registry row is
    stored (the rows are left as they are);
  * they are off the superadmin store page and out of the registry;
  * a superadmin cannot switch one (409 flag_permanent), audited
    nothing, stored nothing; a store admin is still refused (403);
  * the switches that stay still switch.
"""
import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin

PERMANENT = (
    "bank_matching", "notification_bell", "pl_transactions",
    "ach_auto_reconcile", "transfer_receipt", "module_check_cashing",
)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


def _store_off(store_id, keys):
    """A store whose stored overrides AND registry rows say off."""
    from api.Modules.Billing.Models import FeatureFlag, StoreFeatureOverride
    with db_session():
        for key in keys:
            if db.session.query(FeatureFlag).filter_by(key=key).first() is None:
                db.session.add(FeatureFlag(key=key, label=key, description="",
                                           enabled_by_default=False))
            db.session.add(StoreFeatureOverride(store_id=store_id, flag_key=key, enabled=False))
        db.session.commit()


def test_the_set_is_what_the_owner_picked():
    from api.Modules.Billing.Services.feature_flags import PERMANENT_FLAG_KEYS
    assert PERMANENT_FLAG_KEYS == frozenset(PERMANENT)


@pytest.mark.parametrize("key", PERMANENT)
def test_every_resolver_answers_on_whatever_is_stored(test_store_id, key):
    from api.Modules.Billing.Services.feature_flags import (
        opt_in_flag_enabled, store_feature_enabled, stores_feature_enabled,
    )
    from api.Modules.Tenancy.Models import Store
    _store_off(test_store_id, [key])
    with db_session():
        store = db.session.get(Store, test_store_id)
        assert opt_in_flag_enabled(db.session, test_store_id, key) is True
        assert store_feature_enabled(db.session, store, key) is True
        assert stores_feature_enabled(db.session, [store], key) == {test_store_id: True}


def test_not_in_the_registry():
    from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
    assert not {k for k, *_ in DEFAULT_FEATURE_FLAGS} & set(PERMANENT)


def test_the_switches_that_stay_still_switch(test_store_id):
    from api.Modules.Billing.Services.feature_flags import opt_in_flag_enabled
    from api.Modules.Billing.Models import StoreFeatureOverride
    for key in ("reconcile_one_place", "check_desk", "fuel_book", "register_day_book"):
        with db_session():
            assert opt_in_flag_enabled(db.session, test_store_id, key) is False
            db.session.add(StoreFeatureOverride(store_id=test_store_id, flag_key=key, enabled=True))
            db.session.commit()
            assert opt_in_flag_enabled(db.session, test_store_id, key) is True


def test_off_the_superadmin_store_page_even_with_stored_rows(client, sa, test_store_id):
    _store_off(test_store_id, PERMANENT)
    resp = client.get(f"/api/v2/superadmin/stores/{test_store_id}/features", headers=sa)
    assert resp.status_code == 200, resp.text
    keys = {r["key"] for r in resp.json()["rows"]}
    assert not keys & set(PERMANENT)
    assert "reconcile_one_place" in keys and "check_desk" in keys


@pytest.mark.parametrize("key", PERMANENT)
def test_a_superadmin_cannot_switch_one(client, sa, test_store_id, key):
    from api.Modules.Audit.Models import SuperadminAuditLog
    from api.Modules.Billing.Models import FeatureFlag, StoreFeatureOverride
    with db_session():
        if db.session.query(FeatureFlag).filter_by(key=key).first() is None:
            db.session.add(FeatureFlag(key=key, label=key, description="",
                                       enabled_by_default=True))
            db.session.commit()
        audits = db.session.query(SuperadminAuditLog).count()
    resp = client.put(f"/api/v2/feature-flags/{key}/stores/{test_store_id}",
                      json={"enabled": False}, headers=sa)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "flag_permanent"
    with db_session():
        assert db.session.query(StoreFeatureOverride).filter_by(
            store_id=test_store_id, flag_key=key).count() == 0
        assert db.session.query(SuperadminAuditLog).count() == audits


def test_a_store_admin_still_cannot_reach_the_switch(client, test_store_id):
    admin = _h(login_admin(client, test_store_id))
    resp = client.put(f"/api/v2/feature-flags/bank_matching/stores/{test_store_id}",
                      json={"enabled": False}, headers=admin)
    assert resp.status_code == 403


def test_the_session_lists_receipt_and_returned_checks(client, test_store_id):
    _store_off(test_store_id, ["transfer_receipt", "module_check_cashing"])
    admin = _h(login_admin(client, test_store_id))
    features = client.get("/api/v2/auth/session-status", headers=admin).json()["features"]
    assert "transfer_receipt" in features and "module_check_cashing" in features
