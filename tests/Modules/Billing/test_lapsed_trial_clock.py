"""A lapsed trial gets the data-deletion clock (owner, 2026-12-18).

A store whose trial and grace both ran out without subscribing is
treated like a cancellation by the daily clean-up: plan "inactive",
``canceled_at`` set, data deleted 180 days from that day. A trial
that is still running, a store whose data the superadmin keeps and a
comped store are left alone.
"""
from datetime import timedelta

from api.Core.Clock import utc_now
from api.Modules.Billing.Services.cancellation import DEFAULT_RETENTION_DAYS
from api.Modules.Billing.Services.retention import (
    purge_expired_stores, start_lapsed_trial_clocks,
)
from api.Modules.Tenancy.Models import Store
from tests._app import db, db_session


def _store(slug, *, plan="trial", grace_days_ago=None, **extra):
    now = utc_now()
    s = Store(name=slug.title(), slug=slug, plan=plan, **extra)
    if grace_days_ago is not None:
        s.grace_ends_at = now - timedelta(days=grace_days_ago)
        s.trial_ends_at = s.grace_ends_at - timedelta(days=4)
    db.session.add(s)
    db.session.commit()
    return s.id


def test_a_lapsed_trial_gets_a_full_clock_from_today():
    with db_session():
        # Lapsed a year ago: still gets the whole 180 days, from today.
        sid = _store("lapsed", grace_days_ago=365)
        assert start_lapsed_trial_clocks(db.session) == 1
        s = db.session.get(Store, sid)
        assert s.plan == "inactive"
        assert s.canceled_at is not None
        left = s.data_retention_until - utc_now()
        assert timedelta(days=DEFAULT_RETENTION_DAYS - 1) < left <= timedelta(days=DEFAULT_RETENTION_DAYS)


def test_the_same_run_never_deletes_the_store_it_just_stamped():
    with db_session():
        sid = _store("fresh-lapse", grace_days_ago=500)
        assert purge_expired_stores(db.session) == 0
        assert db.session.get(Store, sid).plan == "inactive"


def test_a_running_trial_or_grace_is_left_alone():
    with db_session():
        running = _store("running", grace_days_ago=-10)
        no_dates = _store("no-dates")
        assert start_lapsed_trial_clocks(db.session) == 0
        for sid in (running, no_dates):
            s = db.session.get(Store, sid)
            assert (s.plan, s.data_retention_until, s.canceled_at) == ("trial", None, None)


def test_kept_and_comped_stores_are_not_restarted():
    """Same guard as a cancellation: a set ``canceled_at`` (data kept
    by the superadmin) or a comp means the clock is not started."""
    with db_session():
        kept = _store("kept", grace_days_ago=30, canceled_at=utc_now() - timedelta(days=20))
        comped = _store("comped", grace_days_ago=30, comped_at=utc_now())
        assert start_lapsed_trial_clocks(db.session) == 0
        assert db.session.get(Store, kept).data_retention_until is None
        assert db.session.get(Store, comped).plan == "trial"


def test_paid_and_cancelled_stores_are_not_touched():
    with db_session():
        paid = _store("paid", plan="pro", grace_days_ago=30)
        until = utc_now() + timedelta(days=40)
        gone = _store("gone", plan="inactive", grace_days_ago=30,
                      canceled_at=utc_now(), data_retention_until=until)
        assert start_lapsed_trial_clocks(db.session) == 0
        assert db.session.get(Store, paid).plan == "pro"
        assert db.session.get(Store, gone).data_retention_until == until
