"""store_email_recipients — the one audience query behind the daily
summary, missed-shift digest, locked-day digest and trial reminders."""

from datetime import datetime, timezone

from api.Modules.Auth.Services.notifications import (
    DAILY_SUMMARY_ALERT_BOXES, LOCKED_DAY_ALERT_BOXES,
)
from api.Modules.Notifications.Services.recipients import store_email_recipients
from api.Modules.Tenancy.Models import Store, StoreMember, StoreOwnerLink, User
from tests._app import db, db_session


def _store(slug):
    s = Store(name=slug, slug=slug, plan="basic", email=f"{slug}@example.com")
    db.session.add(s); db.session.flush()
    return s


def _user(store_id, username, *, role="admin", email=None, **flags):
    u = User(
        username=username, password_hash="x", role=role, full_name=username,
        email=f"{username}@x.com" if email is None else email,
        store_id=store_id, **flags,
    )
    db.session.add(u); db.session.flush()
    return u


def test_each_email_switch_is_its_own():
    with db_session():
        s = _store("recip-switch")
        _user(s.id, "summary_only", notify_daily_summary=True, notify_locked_day_digest=False)
        _user(s.id, "digest_only", notify_daily_summary=False, notify_locked_day_digest=True)
        db.session.commit()
        summary = {u.username for u in store_email_recipients(db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES, email_flag="email_daily_summary")}
        digest = {u.username for u in store_email_recipients(db.session, s, "notify_locked_day_digest", LOCKED_DAY_ALERT_BOXES, email_flag="email_locked_day_digest")}
    assert summary == {"summary_only"}
    assert digest == {"digest_only"}


def test_own_and_member_holders_once_never_inactive_bounced_or_blank():
    """The store's own logins plus the people who belong here from
    another store (a member row), when they hold the alert's box: the
    Admins and the Accountant (Reports is theirs); an Employee without
    the box is not, and an owner link alone makes nobody a
    recipient."""
    with db_session():
        s = _store("recip-who")
        home = _store("recip-member-home")
        other = _store("recip-other")
        partner = _user(home.id, "partner1", notify_daily_summary=True)
        db.session.add(StoreMember(user_id=partner.id, store_id=s.id, role="admin"))
        helper = _user(home.id, "helper1", notify_daily_summary=True)
        db.session.add(StoreMember(user_id=helper.id, store_id=s.id, role="employee"))
        linked = _user(home.id, "linked1", role="employee", notify_daily_summary=True)
        db.session.add(StoreOwnerLink(owner_id=linked.id, store_id=s.id))
        db.session.add(StoreOwnerLink(owner_id=partner.id, store_id=other.id))
        _user(s.id, "admin1", notify_daily_summary=True)
        _user(s.id, "cashier", role="employee", notify_daily_summary=True)
        _user(s.id, "bookkeeper", role="accountant", notify_daily_summary=True)
        _user(s.id, "gone", notify_daily_summary=True, is_active=False)
        _user(s.id, "noemail", email="", notify_daily_summary=True)
        _user(s.id, "bounced", notify_daily_summary=True,
              email_bounced_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
        _user(other.id, "stranger", notify_daily_summary=True)
        db.session.commit()
        got = [u.username for u in store_email_recipients(db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES, email_flag="email_daily_summary")]
    assert sorted(got) == ["admin1", "bookkeeper", "partner1"]


def test_admin_and_store_people_with_the_alerts_box():
    """Owner, 2026-12-08: an alert needs its box; 2026-12-11: Admin and
    the store's people alike. An Employee given Reports gets the daily
    summary, and with their own switch off they do not; an Admin whose
    own access takes Reports away gets none; a deleted login never
    does."""
    from api.Core.Clock import utc_now
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    with db_session():
        s = _store("recip-box")
        _user(s.id, "kept_admin", notify_daily_summary=True)
        given = _user(s.id, "given_reports", role="employee", notify_daily_summary=True)
        quiet = _user(s.id, "given_but_off", role="employee", notify_daily_summary=False)
        narrowed = _user(s.id, "no_reports_admin", notify_daily_summary=True)
        gone = _user(s.id, "deleted_admin", notify_daily_summary=True)
        gone.deleted_at = utc_now()
        db.session.commit()
        sid, gid, nid, qid = s.id, given.id, narrowed.id, quiet.id
    set_user_permissions(sid, gid, {"reports": {"read": True}})
    set_user_permissions(sid, qid, {"reports": {"read": True}})
    set_user_permissions(sid, nid, {"reports": {"read": False}})
    try:
        with db_session():
            s = db.session.get(Store, sid)
            got = {u.username for u in store_email_recipients(
                db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES,
                email_flag="email_daily_summary")}
        assert got == {"kept_admin", "given_reports"}
    finally:
        clear_user_permissions(sid, gid)
        clear_user_permissions(sid, qid)
        clear_user_permissions(sid, nid)


def test_a_store_with_the_email_switched_off_gets_none():
    """Owner, 2026-12-11: each store email has its own switch on the
    superadmin store page (Modules → Emails). Off for the store, no
    Admin gets it, whatever their own switch; another email and
    another store are untouched."""
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        s = _store("recip-store-off")
        other = _store("recip-store-on")
        _user(s.id, "off_admin", notify_daily_summary=True, notify_locked_day_digest=True)
        _user(other.id, "on_admin", notify_daily_summary=True)
        db.session.add(StoreFeatureOverride(
            store_id=s.id, flag_key="email_daily_summary", enabled=False,
        ))
        db.session.commit()
        off = store_email_recipients(
            db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES,
            email_flag="email_daily_summary")
        digest = store_email_recipients(
            db.session, s, "notify_locked_day_digest", LOCKED_DAY_ALERT_BOXES,
            email_flag="email_locked_day_digest")
        on = store_email_recipients(
            db.session, other, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES,
            email_flag="email_daily_summary")
    assert off == []
    assert [u.username for u in digest] == ["off_admin"]
    assert [u.username for u in on] == ["on_admin"]


def test_every_store_email_names_its_switch():
    """Each sender passes its own switch, and every switch is in the
    flag registry, on by default (nothing changes until it is turned
    off for a store)."""
    import inspect
    from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS
    from api.Modules.Notifications.Services import (
        broadcasts, daily_summary, locked_day_digest, missed_shifts,
        ticket_updates, trial_reminders,
    )
    registry = {k: on for k, _l, _d, on in DEFAULT_FEATURE_FLAGS}
    for mod, flag in [
        (daily_summary, "email_daily_summary"),
        (locked_day_digest, "email_locked_day_digest"),
        (missed_shifts, "email_missed_shifts"),
        (trial_reminders, "email_trial_reminders"),
        (ticket_updates, "email_ticket_updates"),
        (broadcasts, "email_announcements"),
    ]:
        assert f'"{flag}"' in inspect.getsource(mod), mod.__name__
        assert registry[flag] is True
