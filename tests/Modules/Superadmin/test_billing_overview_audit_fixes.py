"""Platform → Billing, after the Super Admin audit (2026-12-17).

Pinned here:
* B3 a lapsed trial (plan still "trial", trial and grace over) is
  listed on its own, and no deletion clock is started for it;
* B4 "Keep this store's data" keeps the cancellation date, the store
  stays in Recent cancellations, is listed under "Data kept", a
  redelivered Stripe cancellation does not restart the clock, and
  the clock can be started again (audited, its own permission);
* B7 an explicit trial end is the end of that day in the store's
  own time zone;
* B8 days left before a deletion round up;
* B9 the anomaly feed survives a store-less anomaly, links to the
  store's page, and measures each store from its own day;
* B12 a failing webhook count is logged, the page still answers;
* B1 a discount code's Stripe promotion code is switched first, and
  a Stripe refusal changes nothing.
"""
import itertools
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from tests._app import db, db_session
from tests.conftest import login_superadmin
from api.Core.Clock import utc_now


@pytest.fixture
def sa(client):
    return {"Authorization": f"Bearer {login_superadmin(client)}"}


_SEQ = itertools.count(1)


def _mk_store(**overrides):
    from api.Modules.Tenancy.Models import Store
    stamp = f"{utc_now().timestamp()}".replace(".", "") + f"-{next(_SEQ)}"
    fields = dict(
        name=f"Audit Store {stamp}", slug=f"audit-{stamp}", plan="trial",
        trial_ends_at=utc_now() + timedelta(days=10),
        grace_ends_at=utc_now() + timedelta(days=14),
    )
    fields.update(overrides)
    with db_session():
        s = Store(**fields)
        db.session.add(s)
        db.session.commit()
        return s.id


def _store(sid):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return db.session.get(Store, sid)


def _overview(client, sa):
    resp = client.get("/api/v2/superadmin/billing-overview", headers=sa)
    assert resp.status_code == 200, resp.text
    return resp.get_json()


def _ids(rows):
    return {r["store_id"] for r in rows}


# ── B3 lapsed trials ───────────────────────────────────────────


def test_a_lapsed_trial_is_listed_as_trial_ended_and_no_clock_starts(client, sa):
    sid = _mk_store(
        trial_ends_at=utc_now() - timedelta(days=20),
        grace_ends_at=utc_now() - timedelta(days=16),
    )
    body = _overview(client, sa)
    assert sid in _ids(body["trial_ended"])
    row = next(r for r in body["trial_ended"] if r["store_id"] == sid)
    assert row["trial_ends_at"] and row["grace_ends_at"]
    # Not in the deletion lists: whether a lapsed trial gets a
    # deletion clock is the owner's call, so none is started.
    assert sid not in _ids(body["retention_queue"])
    assert sid not in _ids(body["data_kept"])
    after = _store(sid)
    assert after.plan == "trial"
    assert after.data_retention_until is None


def test_a_trial_in_grace_is_not_listed_as_ended(client, sa):
    sid = _mk_store(
        trial_ends_at=utc_now() - timedelta(days=1),
        grace_ends_at=utc_now() + timedelta(days=3),
    )
    body = _overview(client, sa)
    assert sid in _ids(body["in_grace"])
    assert sid not in _ids(body["trial_ended"])


def test_add_14_days_brings_a_lapsed_trial_back(client, sa):
    sid = _mk_store(
        trial_ends_at=utc_now() - timedelta(days=20),
        grace_ends_at=utc_now() - timedelta(days=16),
    )
    resp = client.post(
        f"/api/v2/superadmin/stores/{sid}/extend-trial", headers=sa, json={"days": 14},
    )
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["trial_status"] == "active"
    assert sid not in _ids(_overview(client, sa)["trial_ended"])


# ── B4 keep / restart the deletion clock ────────────────────────


def _cancelled_store(**overrides):
    fields = dict(
        plan="inactive", trial_ends_at=None, grace_ends_at=None,
        canceled_at=utc_now() - timedelta(days=2),
        data_retention_until=utc_now() + timedelta(days=178),
    )
    fields.update(overrides)
    return _mk_store(**fields)


def test_keep_moves_the_store_to_data_kept_and_it_stays_a_cancellation(client, sa):
    sid = _cancelled_store()
    body = _overview(client, sa)
    assert sid in _ids(body["retention_queue"])
    assert sid in _ids(body["recent_cancels"])
    resp = client.post(f"/api/v2/superadmin/stores/{sid}/clear-retention", headers=sa)
    assert resp.status_code == 200, resp.text
    body = _overview(client, sa)
    assert sid not in _ids(body["retention_queue"])
    assert sid in _ids(body["data_kept"])
    cancel = next(r for r in body["recent_cancels"] if r["store_id"] == sid)
    assert cancel["canceled_at"]
    assert cancel["data_retention_until"] is None
    assert body["retention_days"] == 180


def test_a_redelivered_cancellation_does_not_restart_a_kept_store(client, sa):
    from api.Modules.Billing.Services import apply_subscription_cancelled
    from api.Modules.Tenancy.Models import Store
    sid = _cancelled_store()
    client.post(f"/api/v2/superadmin/stores/{sid}/clear-retention", headers=sa)
    before = _store(sid).canceled_at
    with db_session():
        s = db.session.get(Store, sid)
        apply_subscription_cancelled(s)
        db.session.commit()
    after = _store(sid)
    assert after.data_retention_until is None
    assert after.canceled_at == before


def test_a_fresh_cancellation_still_starts_the_clock():
    from api.Modules.Billing.Services import apply_subscription_cancelled
    from api.Modules.Tenancy.Models import Store
    s = Store(name="x", slug="x", plan="basic", stripe_subscription_id="sub_1")
    apply_subscription_cancelled(s)
    assert s.canceled_at is not None
    assert s.data_retention_until is not None


def test_restart_gives_the_store_a_deletion_date_again_and_is_audited(client, sa):
    from api.Modules.Audit.Models import SuperadminAuditLog
    sid = _cancelled_store(data_retention_until=None)
    resp = client.post(f"/api/v2/superadmin/stores/{sid}/restart-retention", headers=sa)
    assert resp.status_code == 200, resp.text
    body = resp.get_json()
    assert body["ok"] is True
    until = _store(sid).data_retention_until
    assert abs((until - (utc_now() + timedelta(days=180))).total_seconds()) < 10
    assert body["data_retention_until"].startswith(until.isoformat()[:10])
    overview = _overview(client, sa)
    assert sid in _ids(overview["retention_queue"])
    assert sid not in _ids(overview["data_kept"])
    with db_session():
        row = (
            db.session.query(SuperadminAuditLog)
              .filter_by(action="restart_retention", target_id=str(sid))
              .one()
        )
        assert "deleted on" in row.details


def test_restart_refuses_a_store_with_a_plan_or_a_date(client, sa):
    trial = _mk_store()
    running = _cancelled_store()
    for sid in (trial, running):
        resp = client.post(f"/api/v2/superadmin/stores/{sid}/restart-retention", headers=sa)
        assert resp.status_code == 409
        assert resp.get_json()["detail"] == (
            "Only a cancelled store whose data is being kept can get a deletion date."
        )
    assert _store(trial).data_retention_until is None
    assert client.post(
        "/api/v2/superadmin/stores/9999999/restart-retention", headers=sa,
    ).status_code == 404


def test_restart_needs_the_retention_permission(client, sa, test_store_id):
    from tests.Modules.Staff.test_staff import _login, _role, _staff
    sid = _cancelled_store(data_retention_until=None)
    reader = _role(client, sa, "Billing reader", ["sa_billing.read"])
    _staff(client, sa, "billreader", reader)
    h = _login(client, "billreader")
    resp = client.post(f"/api/v2/superadmin/stores/{sid}/restart-retention", headers=h)
    assert resp.status_code == 403
    assert _store(sid).data_retention_until is None
    keeper = _role(client, sa, "Retention", ["sa_store_retention.update"])
    _staff(client, sa, "keeper", keeper)
    h2 = _login(client, "keeper")
    resp = client.post(f"/api/v2/superadmin/stores/{sid}/restart-retention", headers=h2)
    assert resp.status_code == 200, resp.text
    # A store login never reaches it.
    from tests.conftest import login_admin
    store_h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    assert client.post(
        f"/api/v2/superadmin/stores/{sid}/restart-retention", headers=store_h,
    ).status_code == 403


# ── B7 the store's own end of day ───────────────────────────────


def test_an_explicit_trial_end_is_the_end_of_that_day_in_store_time(client, sa):
    sid = _mk_store(timezone="America/Chicago")
    target = date.today() + timedelta(days=40)
    resp = client.post(
        f"/api/v2/superadmin/stores/{sid}/extend-trial",
        headers=sa, json={"ends_on": target.isoformat()},
    )
    assert resp.status_code == 200, resp.text
    end = _store(sid).trial_ends_at
    # 23:59:59 in Chicago is 04:59:59 or 05:59:59 UTC the next day.
    assert end.date() == target + timedelta(days=1)
    assert end.time().hour in (4, 5) and end.minute == 59 and end.second == 59


def test_a_store_with_no_zone_keeps_the_utc_end_of_day():
    from api.Modules.Superadmin.Services.trials import _end_of_day
    assert _end_of_day(date(2027, 3, 1), None) == datetime(2027, 3, 1, 23, 59, 59)


# ── B8 days left round up ───────────────────────────────────────


def test_days_left_before_deletion_round_up(client, sa):
    from api.Modules.Billing.Services import data_retention_days_left
    from api.Modules.Tenancy.Models import Store
    s = Store(data_retention_until=utc_now() + timedelta(hours=30))
    assert data_retention_days_left(s) == 2
    s.data_retention_until = utc_now() + timedelta(hours=2)
    assert data_retention_days_left(s) == 1
    s.data_retention_until = utc_now() - timedelta(hours=2)
    assert data_retention_days_left(s) == 0
    sid = _cancelled_store(data_retention_until=utc_now() + timedelta(days=3, hours=1))
    row = next(r for r in _overview(client, sa)["retention_queue"] if r["store_id"] == sid)
    assert row["days_left"] == 4


# ── B12 webhook counts ──────────────────────────────────────────


def test_a_failing_webhook_count_is_logged_and_the_page_answers(client, sa, monkeypatch, caplog):
    from api.Modules.Webhooks import Models as webhook_models

    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("webhook table unavailable")

    monkeypatch.setattr(webhook_models, "WebhookEvent", Broken())
    with caplog.at_level("ERROR"):
        body = _overview(client, sa)
    assert body["webhook_stats"] == {}
    assert any("webhook counts failed" in r.getMessage() for r in caplog.records)


# ── B9 anomalies ────────────────────────────────────────────────


def test_anomalies_survive_a_store_less_anomaly_and_link_to_the_store_page(
    client, sa, monkeypatch, test_store_id,
):
    from api.Modules.Superadmin import Services as sa_services
    from api.Modules.Tenancy.Models import Store

    def fake(db):
        store = db.get(Store, test_store_id)
        from api.Modules.Superadmin.Services.anomalies import _store_href
        return [
            {"kind": "password_reset_spike", "severity": "medium", "store": None,
             "description": "User staff@x requested 6 password resets.", "href": _store_href(None)},
            {"kind": "quiet_store", "severity": "medium", "store": store,
             "description": "quiet", "href": _store_href(store)},
        ]

    monkeypatch.setattr(sa_services, "compute_platform_anomalies", fake)
    resp = client.get("/api/v2/superadmin/anomalies", headers=sa)
    assert resp.status_code == 200, resp.text
    rows = resp.get_json()["rows"]
    assert rows[0]["store_id"] is None and rows[0]["store_name"] == "" and rows[0]["href"] == ""
    assert rows[1]["store_id"] == test_store_id
    assert rows[1]["href"] == f"/superadmin/stores/{test_store_id}/drill"


def test_over_short_is_measured_from_the_stores_own_day(monkeypatch):
    """In Hawaii it is still May 10 when the server's UTC day is
    May 11: the store's report from 7 of ITS days ago is in the
    window (the UTC day cut it off), one from 8 days ago is not."""
    from api.Modules.DailyBook.Models import DailyReport
    from api.Modules.Superadmin.Services import anomalies

    sid = _mk_store(plan="basic", trial_ends_at=None, grace_ends_at=None,
                    timezone="Pacific/Honolulu", is_active=True)
    store_day = date(2027, 5, 10)
    monkeypatch.setattr(anomalies, "local_today", lambda tz: store_day)
    monkeypatch.setattr(
        anomalies, "utc_now", lambda: datetime(2027, 5, 11, 3, 0, 0),
    )
    with db_session():
        db.session.add_all([
            DailyReport(store_id=sid, report_date=store_day - timedelta(days=8),
                        over_short=-500.0, safe_balance=900.0),
            DailyReport(store_id=sid, report_date=store_day - timedelta(days=7),
                        over_short=-300.0, forward_balance=900.0,
                        safe_balance=900.0),
        ])
        db.session.commit()
        rows = [
            a for a in anomalies.big_over_short_anomalies(db.session)
            if a["store"].id == sid
        ]
    assert len(rows) == 1
    assert "$300.00 short" in rows[0]["description"]
    assert rows[0]["href"] == f"/superadmin/stores/{sid}/drill"


# ── B1 discount codes switch Stripe first ───────────────────────


def _code(**overrides):
    from api.Modules.Billing.Models import DiscountCode
    fields = dict(
        code=f"AUD{next(_SEQ)}", percent_off=20,
        duration="once", is_active=True, stripe_promotion_code_id="promo_123",
    )
    fields.update(overrides)
    with db_session():
        d = DiscountCode(**fields)
        db.session.add(d)
        db.session.commit()
        return d.id


def _stub_stripe(monkeypatch, *, error=None):
    import stripe
    monkeypatch.setattr(stripe, "api_key", "sk_test_dummy", raising=False)
    modify = MagicMock(side_effect=error) if error else MagicMock()
    monkeypatch.setattr(stripe.PromotionCode, "modify", modify)
    return modify


def _active(did):
    from api.Modules.Billing.Models import DiscountCode
    with db_session():
        return db.session.get(DiscountCode, did).is_active


def test_disable_turns_the_stripe_promotion_code_off_first(client, sa, monkeypatch):
    modify = _stub_stripe(monkeypatch)
    did = _code()
    resp = client.post(
        f"/api/v2/superadmin/discounts/{did}/toggle", headers=sa, json={"is_active": False},
    )
    assert resp.status_code == 200, resp.text
    modify.assert_called_once_with("promo_123", active=False)
    assert _active(did) is False
    resp = client.post(
        f"/api/v2/superadmin/discounts/{did}/toggle", headers=sa, json={"is_active": True},
    )
    assert resp.status_code == 200
    modify.assert_called_with("promo_123", active=True)
    assert _active(did) is True


def test_a_stripe_refusal_changes_nothing(client, sa, monkeypatch):
    import stripe
    from api.Modules.Audit.Models import SuperadminAuditLog
    _stub_stripe(monkeypatch, error=stripe.StripeError("No such promotion code"))
    did = _code()
    resp = client.post(
        f"/api/v2/superadmin/discounts/{did}/toggle", headers=sa, json={"is_active": False},
    )
    assert resp.status_code == 502
    assert resp.get_json()["detail"] == "Stripe refused to change this code. Nothing was changed."
    assert _active(did) is True
    with db_session():
        assert db.session.query(SuperadminAuditLog).filter_by(
            action="toggle_discount", target_id=str(did),
        ).count() == 0


def test_stripe_not_configured_is_503_and_changes_nothing(client, sa, monkeypatch):
    import stripe
    monkeypatch.setattr(stripe, "api_key", "", raising=False)
    modify = MagicMock()
    monkeypatch.setattr(stripe.PromotionCode, "modify", modify)
    did = _code()
    resp = client.post(
        f"/api/v2/superadmin/discounts/{did}/toggle", headers=sa, json={"is_active": False},
    )
    assert resp.status_code == 503
    modify.assert_not_called()
    assert _active(did) is True


def test_a_code_not_in_stripe_changes_only_here(client, sa, monkeypatch):
    modify = _stub_stripe(monkeypatch)
    did = _code(stripe_promotion_code_id="")
    resp = client.post(
        f"/api/v2/superadmin/discounts/{did}/toggle", headers=sa, json={"is_active": False},
    )
    assert resp.status_code == 200
    modify.assert_not_called()
    assert _active(did) is False
