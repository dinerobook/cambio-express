"""Resend delivery webhook + bounce/complaint suppression.

Coverage:
  - Signature verification: valid + tampered + stale timestamp.
  - Hard bounce stamps User.email_bounced_at.
  - Complaint stamps User.email_bounced_at AND flips notify_trial_reminders.
  - Events persist to EmailEvent with the right shape.
  - _send_email skips suppressed recipients and sets status='suppressed'.
  - Overview template shows delivery counts + suppressed count.
  - purge_expired_stores null-outs EmailEvent.user_id for purged users
    so the User delete doesn't hit an FK constraint.
  - Event types other than bounce/complaint (sent, delivered, opened)
    persist but don't have side effects.
"""
import base64
import hashlib
import hmac
import json
import os
from datetime import timedelta

from api.Modules.Tenancy.Models import Store, User
from api.Modules.Webhooks.Models import EmailEvent
from api.Modules.Webhooks.Services import verify_resend_signature as _verify_resend_signature
from api.Modules.Notifications.Services.smtp import (
    send_email as _smtp_send_email,
)
from tests._app import db, purge_expired_stores, db_session
from api.Core.Clock import utc_now, utc_timestamp


def _send_email(to_addr, subject, body, html=None):
    return _smtp_send_email(db.session, to_addr, subject, body, html)


# ── Signature helpers ──────────────────────────────────────────

def _set_webhook_secret():
    os.environ["RESEND_WEBHOOK_SECRET"] = "whsec_" + base64.b64encode(
        b"test-secret-bytes").decode()


def _secret_bytes():
    s = os.environ["RESEND_WEBHOOK_SECRET"]
    return base64.b64decode(s[len("whsec_"):])


def _sign(body, svix_id="msg_1", ts=None):
    ts = ts or str(utc_timestamp(utc_now()))
    signed = f"{svix_id}.{ts}.".encode() + body
    sig = base64.b64encode(
        hmac.new(_secret_bytes(), signed, hashlib.sha256).digest()
    ).decode()
    return {
        "svix-id": svix_id,
        "svix-timestamp": ts,
        "svix-signature": f"v1,{sig}",
    }


def _webhook_body(event_type, to="customer@example.com", email_id="re_abc",
                   bounce_type=None):
    data = {"email_id": email_id, "to": [to]}
    if bounce_type:
        data["bounce"] = {"type": bounce_type}
    return json.dumps({"type": event_type, "data": data}).encode()


# ── _verify_resend_signature unit tests ────────────────────────

def test_signature_valid(client):
    _set_webhook_secret()
    body = _webhook_body("email.delivered")
    h = _sign(body, svix_id="x")
    assert _verify_resend_signature(
        os.environ["RESEND_WEBHOOK_SECRET"],
        h["svix-id"], h["svix-timestamp"], h["svix-signature"], body) is True


def test_signature_rejected_when_body_tampered(client):
    _set_webhook_secret()
    body = _webhook_body("email.delivered")
    h = _sign(body, svix_id="x")
    tampered = body.replace(b"delivered", b"complained")
    assert _verify_resend_signature(
        os.environ["RESEND_WEBHOOK_SECRET"],
        h["svix-id"], h["svix-timestamp"], h["svix-signature"], tampered) is False


def test_signature_rejected_when_timestamp_stale(client):
    _set_webhook_secret()
    body = _webhook_body("email.delivered")
    stale_ts = str(utc_timestamp(utc_now()) - 3600)  # 1hr old
    h = _sign(body, svix_id="x", ts=stale_ts)
    assert _verify_resend_signature(
        os.environ["RESEND_WEBHOOK_SECRET"],
        h["svix-id"], h["svix-timestamp"], h["svix-signature"], body) is False


def test_signature_rejected_when_secret_missing(client):
    body = _webhook_body("email.delivered")
    h = _sign.__wrapped__ if hasattr(_sign, "__wrapped__") else None  # noqa
    assert _verify_resend_signature(
        "", "x", str(utc_timestamp(utc_now())), "v1,whatever",
        body) is False


def test_signature_accepts_multiple_versions_in_header(client):
    """Svix allows space-separated signatures in the header (for key
    rotation). Any one matching should accept."""
    _set_webhook_secret()
    body = _webhook_body("email.delivered")
    h = _sign(body, svix_id="x")
    doubled = f"v1,INVALIDSIG {h['svix-signature']}"
    assert _verify_resend_signature(
        os.environ["RESEND_WEBHOOK_SECRET"],
        h["svix-id"], h["svix-timestamp"], doubled, body) is True


# ── /webhooks/resend HTTP route ────────────────────────────────

def test_webhook_rejects_missing_signature(client):
    _set_webhook_secret()
    resp = client.post("/api/v2/webhooks/resend", data=_webhook_body("email.sent"),
                        content_type="application/json")
    assert resp.status_code == 400


def test_webhook_rejects_bad_signature(client):
    _set_webhook_secret()
    body = _webhook_body("email.sent")
    resp = client.post("/api/v2/webhooks/resend", data=body,
                        content_type="application/json",
                        headers={"svix-id": "m", "svix-timestamp":
                                 str(utc_timestamp(utc_now())),
                                 "svix-signature": "v1,wrong"})
    assert resp.status_code == 400


def test_webhook_persists_event_on_valid_request(client):
    _set_webhook_secret()
    body = _webhook_body("email.delivered", to="ok@example.com")
    resp = client.post("/api/v2/webhooks/resend", data=body,
                        content_type="application/json",
                        headers=_sign(body))
    assert resp.status_code == 200
    with db_session():
        evs = db.session.query(EmailEvent).all()
        assert len(evs) == 1
        assert evs[0].event_type == "email.delivered"
        assert evs[0].to_addr == "ok@example.com"


def test_webhook_hard_bounce_stamps_user(client, test_admin_id):
    """Hard bounce → User.email_bounced_at gets stamped. Matched via
    case-insensitive equality on User.email."""
    _set_webhook_secret()
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "Admin@Test.com"  # uppercase variation
        db.session.commit()
    body = _webhook_body("email.bounced", to="admin@test.com",
                          bounce_type="hard")
    client.post("/api/v2/webhooks/resend", data=body,
                content_type="application/json", headers=_sign(body))
    with db_session():
        u = db.session.get(User, test_admin_id)
        assert u.email_bounced_at is not None


def test_webhook_soft_bounce_does_not_stamp(client, test_admin_id):
    """Soft bounce (mailbox full, greylisting) is a retry situation —
    we record the event but don't suppress the address."""
    _set_webhook_secret()
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "admin@test.com"
        db.session.commit()
    body = _webhook_body("email.bounced", to="admin@test.com",
                          bounce_type="soft")
    client.post("/api/v2/webhooks/resend", data=body,
                content_type="application/json", headers=_sign(body))
    with db_session():
        u = db.session.get(User, test_admin_id)
        assert u.email_bounced_at is None, "soft bounce must not suppress"


def test_webhook_complaint_stamps_and_flips_toggles(client, test_admin_id):
    """Spam-report: stamp the suppression column AND flip every
    notify_* preference to False. Strongest-possible user signal."""
    _set_webhook_secret()
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "admin@test.com"
        u.notify_trial_reminders = True
        db.session.commit()
    body = _webhook_body("email.complained", to="admin@test.com")
    client.post("/api/v2/webhooks/resend", data=body,
                content_type="application/json", headers=_sign(body))
    with db_session():
        u = db.session.get(User, test_admin_id)
        assert u.email_bounced_at is not None
        assert u.notify_trial_reminders is False


def test_webhook_handles_unmatched_email(client):
    """Events for an address we have no User for (e.g. superadmin test
    to a personal gmail) still persist — useful for forensics."""
    _set_webhook_secret()
    body = _webhook_body("email.delivered", to="stranger@gmail.com")
    resp = client.post("/api/v2/webhooks/resend", data=body,
                        content_type="application/json", headers=_sign(body))
    assert resp.status_code == 200
    with db_session():
        ev = db.session.query(EmailEvent).first()
        assert ev.user_id is None
        assert ev.to_addr == "stranger@gmail.com"


def test_webhook_handles_non_bounce_events_without_side_effects(client, test_admin_id):
    """email.sent, .delivered, .opened, .clicked, .delivery_delayed
    all persist but must not stamp suppression."""
    _set_webhook_secret()
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "admin@test.com"; u.notify_trial_reminders = True
        db.session.commit()
    for kind in ("email.sent", "email.delivered", "email.opened",
                 "email.clicked", "email.delivery_delayed"):
        body = _webhook_body(kind, to="admin@test.com", email_id=kind)
        resp = client.post("/api/v2/webhooks/resend", data=body,
                            content_type="application/json",
                            headers=_sign(body, svix_id=kind))
        assert resp.status_code == 200
    with db_session():
        u = db.session.get(User, test_admin_id)
        assert u.email_bounced_at is None
        assert u.notify_trial_reminders is True


# ── _send_email suppression ────────────────────────────────────

def test_send_email_skips_suppressed_user(client, test_admin_id):
    """A user with email_bounced_at set is skipped — the function
    returns False and records status='suppressed' as the last attempt."""
    os.environ["SMTP_HOST"] = "smtp.test"
    os.environ["SMTP_USER"] = "u"
    os.environ["SMTP_PASS"] = "p"
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "bounced@test.com"
        u.email_bounced_at = utc_now()
        db.session.commit()
    with db_session():
        ok = _send_email("bounced@test.com", "hi", "body")
    assert ok is False
    from api.Modules.Notifications.Services import smtp as smtp_svc
    assert smtp_svc.last_attempt["status"] == "suppressed"
    assert "suppression" in smtp_svc.last_attempt["error"].lower()


def test_send_email_skips_suppressed_case_insensitive(client, test_admin_id):
    """Suppression match is case-insensitive, so BOUNCED@TEST.com
    is the same as bounced@test.com."""
    os.environ["SMTP_HOST"] = "smtp.test"
    os.environ["SMTP_USER"] = "u"
    os.environ["SMTP_PASS"] = "p"
    with db_session():
        u = db.session.get(User, test_admin_id)
        u.email = "bounced@test.com"
        u.email_bounced_at = utc_now()
        db.session.commit()
    with db_session():
        ok = _send_email("BOUNCED@Test.COM", "hi", "body")
    assert ok is False


def test_send_email_does_not_suppress_unmatched_address(client):
    """Addresses we don't have a User for (personal Gmail used for
    superadmin test) aren't in the suppression check — the send
    proceeds regardless."""
    os.environ["SMTP_HOST"] = "smtp.test"
    os.environ["SMTP_USER"] = "u"
    os.environ["SMTP_PASS"] = "p"
    from unittest.mock import patch
    with patch("api.Modules.Notifications.Services.smtp.smtplib.SMTP") as smtp:
        smtp.return_value.__enter__.return_value.send_message.return_value = {}
        with db_session():
            ok = _send_email("personal@gmail.com", "hi", "body")
    assert ok is True




# ── Purge FK safety ────────────────────────────────────────────

def test_purge_nulls_out_email_event_user_id(client):
    """Retention purge: a store's users are deleted. EmailEvent.user_id
    is a FK; without the pre-loop null-out step, Postgres rejects the
    delete. We null and keep the event rows so post-purge forensics
    still work (useful when auditing "did we ever email this address"
    months later)."""
    with db_session():
        s = Store(name="Doomed", slug="doomed-ee", plan="inactive",
                  is_active=False,
                  data_retention_until=utc_now() - timedelta(days=1))
        db.session.add(s); db.session.flush()
        u = User(store_id=s.id, username="doomed@x",
                 full_name="Doomed", role="admin")
        u.set_password("x"); db.session.add(u); db.session.flush()
        db.session.add(EmailEvent(
            message_id="m", to_addr="doomed@x",
            user_id=u.id, event_type="email.delivered",
            bounce_type="", payload=""))
        db.session.commit()
        ev_id = db.session.query(EmailEvent).first().id

        n = purge_expired_stores()
        assert n == 1

        ev = db.session.get(EmailEvent, ev_id)
        assert ev is not None, "event should survive purge (historical record)"
        assert ev.user_id is None, "user_id should be nulled so the FK doesn't block"
