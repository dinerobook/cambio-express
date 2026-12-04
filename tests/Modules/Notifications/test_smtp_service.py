"""Unit tests for Notifications.Services.smtp (PR 82)."""
from unittest.mock import MagicMock, patch

from api.Modules.Tenancy.Models import User
from tests._app import db, db_session
from api.Core.Clock import utc_now


def _add_user(db, *, email, store_id=1, bounced=False):
    u = User(
        username=email,
        password_hash="x", role="admin",
        full_name="x", email=email, store_id=store_id,
    )
    if bounced:
        u.email_bounced_at = utc_now()
    db.add(u); db.flush()
    return u


def _set_smtp_env(monkeypatch, *,
                   host="smtp.example.com",
                   user="apikey",
                   pw="abc123",
                   port="587",
                   sender=None):
    """Set the standard SMTP env vars."""
    if host:
        monkeypatch.setenv("SMTP_HOST", host)
    else:
        monkeypatch.delenv("SMTP_HOST", raising=False)
    if user:
        monkeypatch.setenv("SMTP_USER", user)
    else:
        monkeypatch.delenv("SMTP_USER", raising=False)
    if pw:
        monkeypatch.setenv("SMTP_PASS", pw)
    else:
        monkeypatch.delenv("SMTP_PASS", raising=False)
    if port:
        monkeypatch.setenv("SMTP_PORT", port)
    if sender is not None:
        monkeypatch.setenv("SMTP_FROM", sender)


def _reset_attempt():
    from api.Modules.Notifications.Services import smtp as smtp_svc
    smtp_svc.reset_last_attempt()


# ── send_email — env validation ───────────────────────────


def test_send_returns_false_when_unconfigured(monkeypatch):
    """Missing env vars → no send + status 'unconfigured'."""
    from tests._app import db
    from api.Modules.Notifications.Services import (
        send_email, smtp as smtp_svc,
    )
    _reset_attempt()
    _set_smtp_env(monkeypatch, host=None)
    with db_session():
        result = send_email(db.session, "test@example.com",
                              "Subject", "Body")
        assert result is False
        assert smtp_svc.last_attempt["status"] == "unconfigured"


def test_send_returns_false_when_only_host_set(monkeypatch):
    """Partial config (no user/pw) → unconfigured, not crash."""
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch, user=None, pw=None)
    with db_session():
        assert send_email(db.session, "x@y.com", "S", "B") is False
        assert smtp_svc.last_attempt["status"] == "unconfigured"


# ── send_email — bounce suppression ───────────────────────


def test_send_suppressed_for_bounced_user(monkeypatch):
    """User with email_bounced_at set → skip the send entirely."""
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch)
    with db_session():
        db.session.query(User).filter_by(email="bounced@example.com").delete()
        db.session.commit()
        _add_user(db.session, email="bounced@example.com",
                   bounced=True)
        db.session.flush()
        with patch("smtplib.SMTP") as smtp_mock:
            result = send_email(
                db.session, "bounced@example.com",
                "Hi", "Body",
            )
        assert result is False
        assert smtp_svc.last_attempt["status"] == "suppressed"
        # SMTP wasn't even instantiated.
        assert smtp_mock.call_count == 0


def test_send_suppression_lookup_is_case_insensitive(monkeypatch):
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch)
    with db_session():
        db.session.query(User).filter_by(
            email="Bounced.Mixed@Example.com",
        ).delete()
        db.session.commit()
        _add_user(db.session,
                   email="Bounced.Mixed@Example.com",
                   bounced=True)
        db.session.flush()
        with patch("smtplib.SMTP"):
            # Different casing in the to_addr — still matches.
            result = send_email(
                db.session, "BOUNCED.MIXED@example.com",
                "Hi", "Body",
            )
        assert result is False
        assert smtp_svc.last_attempt["status"] == "suppressed"


def test_send_attempts_when_no_user_match(monkeypatch):
    """Address with no matching User row → no suppression check
    blocks; the send proceeds (and may succeed or fail on its
    own merits)."""
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch)
    with db_session():
        db.session.query(User).filter_by(
            email="superadmin-test@example.com",
        ).delete()
        db.session.commit()
        with patch("smtplib.SMTP") as smtp_mock:
            smtp_mock.return_value.__enter__.return_value = (
                MagicMock()
            )
            result = send_email(
                db.session, "superadmin-test@example.com",
                "Test", "Hello",
            )
        assert result is True
        assert smtp_svc.last_attempt["status"] == "sent"


# ── send_email — happy path ───────────────────────────────


def test_send_calls_smtp_with_starttls_and_login(monkeypatch):
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch, host="smtp.example.com",
                   user="apikey", pw="secret", port="587")
    with db_session():
        db.session.query(User).filter_by(email="t@example.com").delete()
        db.session.commit()
        with patch("smtplib.SMTP") as smtp_mock:
            inst = MagicMock()
            smtp_mock.return_value.__enter__.return_value = inst
            assert send_email(
                db.session, "t@example.com",
                "S", "Plain", html="<b>HTML</b>",
            ) is True
            inst.starttls.assert_called_once()
            inst.login.assert_called_once_with("apikey", "secret")
            inst.send_message.assert_called_once()
        assert smtp_svc.last_attempt["status"] == "sent"


def test_send_uses_smtp_from_env_when_set(monkeypatch):
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    _reset_attempt()
    _set_smtp_env(monkeypatch, sender="alerts@dinerobook.com")
    with db_session():
        db.session.query(User).filter_by(email="t2@example.com").delete()
        db.session.commit()
        with patch("smtplib.SMTP") as smtp_mock:
            inst = MagicMock()
            smtp_mock.return_value.__enter__.return_value = inst
            send_email(
                db.session, "t2@example.com", "S", "B",
            )
            sent_msg = inst.send_message.call_args[0][0]
            assert sent_msg["From"] == "alerts@dinerobook.com"


def test_send_records_failure_status_on_smtp_error(monkeypatch):
    """SMTP exception → status 'failed' + error string captured."""
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    from api.Modules.Notifications.Services import smtp as smtp_svc
    _reset_attempt()
    _set_smtp_env(monkeypatch)
    with db_session():
        db.session.query(User).filter_by(email="t3@example.com").delete()
        db.session.commit()
        with patch("smtplib.SMTP") as smtp_mock:
            smtp_mock.side_effect = OSError("connection refused")
            result = send_email(
                db.session, "t3@example.com", "S", "B",
            )
        assert result is False
        assert smtp_svc.last_attempt["status"] == "failed"
        assert "OSError" in smtp_svc.last_attempt["error"]
        assert "connection refused" in smtp_svc.last_attempt["error"]


def test_send_html_alternative_attached_when_provided(monkeypatch):
    from tests._app import db
    from api.Modules.Notifications.Services import send_email
    _reset_attempt()
    _set_smtp_env(monkeypatch)
    with db_session():
        db.session.query(User).filter_by(email="alt@example.com").delete()
        db.session.commit()
        with patch("smtplib.SMTP") as smtp_mock:
            inst = MagicMock()
            smtp_mock.return_value.__enter__.return_value = inst
            send_email(
                db.session, "alt@example.com",
                "S", "Plain body",
                html="<p>Rich body</p>",
            )
            sent_msg = inst.send_message.call_args[0][0]
            assert sent_msg.is_multipart()
            payload = sent_msg.get_payload()
            assert any(
                "<p>Rich body</p>" in p.get_content()
                for p in payload
            )


# ── reset_last_attempt ────────────────────────────────────


def test_reset_last_attempt_clears_state():
    from api.Modules.Notifications.Services import smtp as smtp_svc
    smtp_svc.last_attempt.update({
        "status": "sent", "error": "", "when": utc_now(),
        "last_to_domain": "x.com", "last_subject": "S",
    })
    smtp_svc.reset_last_attempt()
    assert smtp_svc.last_attempt["status"] == "unknown"
    assert smtp_svc.last_attempt["error"] == ""
    assert smtp_svc.last_attempt["when"] is None
    assert smtp_svc.last_attempt["last_to_domain"] == ""


# ── legacy Flask wrappers ─────────────────────────────────


