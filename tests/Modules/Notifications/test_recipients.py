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
        summary = {u.username for u in store_email_recipients(db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES)}
        digest = {u.username for u in store_email_recipients(db.session, s, "notify_locked_day_digest", LOCKED_DAY_ALERT_BOXES)}
    assert summary == {"summary_only"}
    assert digest == {"digest_only"}


def test_own_and_member_admins_once_never_employees_inactive_bounced_or_blank():
    """The store's own admins plus the people who are Admin here from
    another store (a member row); a member employee is not, and an
    owner link alone no longer makes anyone a recipient."""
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
        _user(s.id, "gone", notify_daily_summary=True, is_active=False)
        _user(s.id, "noemail", email="", notify_daily_summary=True)
        _user(s.id, "bounced", notify_daily_summary=True,
              email_bounced_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
        _user(other.id, "stranger", notify_daily_summary=True)
        db.session.commit()
        got = [u.username for u in store_email_recipients(db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES)]
    assert sorted(got) == ["admin1", "partner1"]


def test_admins_only_and_only_with_the_alerts_box():
    """Owner, 2026-12-08: an alert needs its box. For now it still
    reaches only Admins (who else gets alerts is the owner's call):
    an Employee given Reports gets no daily summary; an Admin whose
    own access takes Reports away gets none either; a deleted login
    never does."""
    from api.Core.Clock import utc_now
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    with db_session():
        s = _store("recip-box")
        _user(s.id, "kept_admin", notify_daily_summary=True)
        given = _user(s.id, "given_reports", role="employee", notify_daily_summary=True)
        narrowed = _user(s.id, "no_reports_admin", notify_daily_summary=True)
        gone = _user(s.id, "deleted_admin", notify_daily_summary=True)
        gone.deleted_at = utc_now()
        db.session.commit()
        sid, gid, nid = s.id, given.id, narrowed.id
    set_user_permissions(sid, gid, {"reports": {"read": True}})
    set_user_permissions(sid, nid, {"reports": {"read": False}})
    try:
        with db_session():
            s = db.session.get(Store, sid)
            got = {u.username for u in store_email_recipients(
                db.session, s, "notify_daily_summary", DAILY_SUMMARY_ALERT_BOXES)}
        assert got == {"kept_admin"}
    finally:
        clear_user_permissions(sid, gid)
        clear_user_permissions(sid, nid)
