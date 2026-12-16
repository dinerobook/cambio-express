"""One store-centric view of every module, add-on and flag: what the
store gets by default, whether a superadmin overrode it, and what
the store's users actually see right now.

Before this endpoint the only way to turn a module on for ONE
customer was Feature flags → pick the flag → add an override by
store, with nothing on the store's own page saying which modules
it had.
"""

import pytest

from tests._app import db, db_session
from tests.conftest import login_superadmin
from api.Core.Clock import utc_now


@pytest.fixture
def sa_token(client):
    return login_superadmin(client)


@pytest.fixture
def sa_headers(sa_token):
    return {"Authorization": f"Bearer {sa_token}"}


@pytest.fixture(autouse=True)
def _flags_seeded():
    from api.Core.Bootstrap import seed_feature_flags
    with db_session():
        seed_feature_flags(db.session)


def _mk_store(business_type="cstore"):
    from api.Modules.Tenancy.Models import Store
    stamp = utc_now().timestamp()
    with db_session():
        s = Store(name="Features Store", slug=f"feat-{stamp}",
                  plan="trial", business_type=business_type)
        db.session.add(s)
        db.session.commit()
        return s.id


def _rows(client, sa_headers, sid):
    resp = client.get(
        f"/api/v2/superadmin/stores/{sid}/features", headers=sa_headers,
    )
    assert resp.status_code == 200, resp.text
    return {r["key"]: r for r in resp.json()["rows"]}


class TestStoreFeatures:
    def test_store_emails_are_their_own_kind_on_by_default(
        self, client, sa_headers,
    ):
        """Owner, 2026-12-11: every email a store gets has a switch on
        its page (Modules → Emails), on until turned off."""
        rows = _rows(client, sa_headers, _mk_store("msb"))
        emails = {k: r for k, r in rows.items() if r["kind"] == "email"}
        assert set(emails) == {
            "email_daily_summary", "email_locked_day_digest",
            "email_missed_shifts", "email_trial_reminders",
            "email_ticket_updates", "email_announcements",
        }
        assert all(r["default"] and r["effective"] for r in emails.values())

    def test_lists_modules_with_bundle_defaults(self, client, sa_headers):
        rows = _rows(client, sa_headers, _mk_store("cstore"))
        money = rows["module_money_services"]
        assert money["kind"] == "module"
        assert money["label"]
        assert money["default"] is False      # retail bundle
        assert money["override"] is None
        assert money["effective"] is False
        lottery = rows["module_lottery"]
        assert lottery["default"] is True
        assert lottery["effective"] is True

    def test_msb_bundle(self, client, sa_headers):
        rows = _rows(client, sa_headers, _mk_store("msb_hybrid"))
        assert rows["module_money_services"]["effective"] is True
        assert rows["module_lottery"]["effective"] is False

    def test_addons_and_platform_flags_are_listed_by_kind(
        self, client, sa_headers,
    ):
        rows = _rows(client, sa_headers, _mk_store())
        assert rows["addon_tv_display"]["kind"] == "addon"
        assert rows["bank_sync"]["kind"] == "flag"
        assert rows["bank_sync"]["default"] is True

    def test_override_shows_and_changes_effective(self, client, sa_headers):
        sid = _mk_store("cstore")
        resp = client.put(
            f"/api/v2/feature-flags/module_money_services/stores/{sid}",
            headers=sa_headers, json={"enabled": True},
        )
        assert resp.status_code == 200, resp.text
        money = _rows(client, sa_headers, sid)["module_money_services"]
        assert money["override"] is True
        assert money["effective"] is True
        assert money["default"] is False
        client.delete(
            f"/api/v2/feature-flags/module_money_services/stores/{sid}",
            headers=sa_headers,
        )
        money = _rows(client, sa_headers, sid)["module_money_services"]
        assert money["override"] is None
        assert money["effective"] is False

    def test_missing_store_is_404(self, client, sa_headers):
        resp = client.get(
            "/api/v2/superadmin/stores/999999/features", headers=sa_headers,
        )
        assert resp.status_code == 404

    def test_requires_superadmin(self, client, test_store_id):
        from tests.conftest import login_admin
        token = login_admin(client, test_store_id)
        resp = client.get(
            f"/api/v2/superadmin/stores/{test_store_id}/features",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403


class TestFeatureWords:
    """A switch's label and description come from the registry
    (``DEFAULT_FEATURE_FLAGS``): the boot seed never rewrites a stored
    row, and no screen edits a flag's words since #1093, so a renamed
    switch must not keep its old words on live stores."""

    def test_registry_words_win_over_old_stored_words(self, client, sa_headers):
        from api.Modules.Billing.Models import FeatureFlag
        with db_session():
            row = db.session.query(FeatureFlag).filter_by(key="check_desk").first()
            row.label = "Check cashing (new module)"
            row.description = "old words"
            db.session.commit()
        rows = _rows(client, sa_headers, _mk_store("msb"))
        assert rows["check_desk"]["label"] == "Check cashing desk app"
        assert "top-bar switch" in rows["check_desk"]["description"]
        assert rows["module_check_cashing"]["label"] == (
            "Module: Returned checks and check fees"
        )

    def test_a_flag_only_the_database_knows_keeps_its_words(
        self, client, sa_headers,
    ):
        from api.Modules.Billing.Models import FeatureFlag
        with db_session():
            if not db.session.query(FeatureFlag).filter_by(key="zz_legacy").first():
                db.session.add(FeatureFlag(
                    key="zz_legacy", label="Legacy switch",
                    description="Kept from the database", enabled_by_default=False,
                ))
                db.session.commit()
        rows = _rows(client, sa_headers, _mk_store("msb"))
        assert rows["zz_legacy"]["label"] == "Legacy switch"
        assert rows["zz_legacy"]["description"] == "Kept from the database"

    def test_a_store_login_cannot_read_the_switches(self, client, test_store_id):
        from tests.conftest import login_admin
        sid = _mk_store("msb")
        headers = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
        resp = client.get(f"/api/v2/superadmin/stores/{sid}/features", headers=headers)
        assert resp.status_code == 403
