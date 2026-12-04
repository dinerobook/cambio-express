"""Transactional email send.

  - `send_email(db, to_addr, subject, body, html=None)` —
    transactional send via stdlib `smtplib`. Multipart/alternative
    when `html` is provided so plaintext clients still get a
    readable fallback. Returns True on success, False on failure
    or when SMTP isn't configured.

    Bounce suppression: if a `User` row with this email got
    stamped by a hard-bounce webhook, the send is skipped — keeps
    us from hammering the provider with guaranteed-failing
    addresses (Resend penalises that as a sender-reputation hit).

The module-level `last_attempt` dict records the last send's outcome
(sent / failed / unconfigured / suppressed) — the one piece of
mutable global state. The superadmin System health card that showed
it was removed (2026-12-04); tests read it to see what a send did,
and reset it via the `reset_last_attempt()` helper.
"""
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session
from api.Core.Clock import utc_now


logger = logging.getLogger(__name__)


# Mutable module-level state: the last send's outcome. Reset
# between test runs via `reset_last_attempt()`.
last_attempt: dict[str, Any] = {
    "status": "unknown", "error": "", "when": None,
    "last_to_domain": "", "last_subject": "",
}


def reset_last_attempt() -> None:
    """Reset the module-level `last_attempt` to its initial
    'unknown' state. Used in test setup so prior test sends
    don't leak."""
    last_attempt.clear()
    last_attempt.update({
        "status": "unknown", "error": "", "when": None,
        "last_to_domain": "", "last_subject": "",
    })


def send_email(
    db: Session,
    to_addr: str,
    subject: str,
    body: str,
    html: str | None = None,
) -> bool:
    """Send a transactional email. Returns True on success, False
    on failure or when SMTP isn't configured. Every attempt
    updates `last_attempt` with its outcome.

    Multipart/alternative when `html` is given — keeps the
    plaintext fallback for accessibility + spam-filter signal.

    Env vars required: `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`.
    Optional: `SMTP_PORT` (default 587), `SMTP_FROM`
    (default `SMTP_USER`). When SMTP isn't configured the caller
    is expected to log enough context that a superadmin can
    retrieve the link manually.
    """
    from api.Modules.Tenancy.Models import User

    host = os.environ.get("SMTP_HOST")
    user = os.environ.get("SMTP_USER")
    pw = os.environ.get("SMTP_PASS")
    now = utc_now()
    to_norm = (to_addr or "").strip().lower()
    to_domain = to_norm.split("@", 1)[1] if "@" in to_norm else ""

    # Bounce suppression: if a User row with this email got stamped
    # by a hard-bounce webhook, skip the send.
    suppressed = (
        db.query(User.id)
          .filter(
              func.lower(User.email) == to_norm,
              User.email_bounced_at.isnot(None),
          )
          .first()
    )
    if suppressed:
        last_attempt.update({
            "status": "suppressed",
            "error": f"{to_norm} is on the bounce suppression list",
            "when": now,
            "last_to_domain": to_domain,
            "last_subject": subject,
        })
        logger.warning(
            "SMTP send suppressed (prior hard bounce) to *@%s",
            to_domain,
        )
        return False

    if not (host and user and pw):
        last_attempt.update({
            "status": "unconfigured",
            "error": "SMTP env vars not set",
            "when": now,
            "last_to_domain": to_domain,
            "last_subject": subject,
        })
        return False

    port = int(os.environ.get("SMTP_PORT", "587"))
    sender = os.environ.get("SMTP_FROM", user)
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP(host, port, timeout=15) as s:
            s.starttls()
            s.login(user, pw)
            s.send_message(msg)
        last_attempt.update({
            "status": "sent",
            "error": "",
            "when": now,
            "last_to_domain": to_domain,
            "last_subject": subject,
        })
        return True
    except Exception as e:
        # Cheap type + message — enough for the superadmin to see
        # whether the auth creds are wrong, the host is unreachable,
        # etc. — without dumping a traceback into the HTML.
        err = f"{type(e).__name__}: {e}"
        logger.warning(
            "SMTP send failed to %s: %s",
            to_domain or "(no-to)", err,
        )
        last_attempt.update({
            "status": "failed",
            "error": err,
            "when": now,
            "last_to_domain": to_domain,
            "last_subject": subject,
        })
        return False
