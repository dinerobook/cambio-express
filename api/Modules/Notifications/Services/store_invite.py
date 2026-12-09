"""The store-invite email (``Auth/Services/invites.py``).

An email that already has a login gets "Sign in and accept", a link
to ``/app/invites`` (the same invite is in their bell). Any other
email gets "Create my login", a link to ``/app/join?token=…``: the
only place the raw token ever goes.

``send_store_invite_email`` is a worker entry point (invariant 16):
top level, primitive args, its own ``SessionLocal``. Best effort: a
failed send is logged with the link's path (never the token) and the
store can invite again.
"""
from __future__ import annotations

import logging

_log = logging.getLogger(__name__)

INVITES_PATH = "/app/invites"
JOIN_PATH = "/app/join"


def invite_url(base: str, *, existing: bool, raw_token: str) -> str:
    if existing:
        return f"{base}{INVITES_PATH}"
    return f"{base}{JOIN_PATH}?token={raw_token}"


def send_store_invite_email(invite_id: int, raw_token: str) -> int:
    """Send the invite. Returns emails attempted (0 or 1)."""
    from api.Core.Clock import utc_now
    from api.Core.Database import SessionLocal
    from api.Core.Urls import get_base_url
    from api.Modules.Auth.Services.invites import (
        INVITE_DAYS, live_login_for_email, status_of,
    )
    from api.Modules.Notifications.Services.email_text import (
        email_language, email_t,
    )
    from api.Modules.Notifications.Services.templates import (
        render_email_template,
    )
    from api.Modules.Tenancy.Models import Store, StoreInvite, StoreRole, User

    with SessionLocal() as db:
        invite = db.get(StoreInvite, int(invite_id))
        if invite is None or status_of(invite) != "pending":
            return 0
        store = db.get(Store, int(invite.store_id))
        inviter = (
            db.get(User, int(invite.invited_by))
            if invite.invited_by is not None else None
        )
        existing = live_login_for_email(db, str(invite.email))
        # Their own language when they have a login, else the
        # inviter's (a store's people usually share one).
        lang = email_language(existing if existing is not None else inviter)
        role_name = email_t(lang, "invite.roleAdmin")
        if invite.role != "admin" and invite.store_role_id is not None:
            saved = db.get(StoreRole, int(invite.store_role_id))
            role_name = str(saved.name) if saved is not None else ""
        store_name = str(getattr(store, "name", "") or "DineroBook")
        inviter_name = str(
            (inviter.full_name or inviter.username) if inviter is not None
            else store_name
        )
        url = invite_url(
            get_base_url(), existing=existing is not None, raw_token=raw_token,
        )
        fields = {
            "store": store_name, "inviter": inviter_name, "role": role_name,
            "days": INVITE_DAYS,
        }
        lead = email_t(
            lang,
            "invite.leadExisting" if existing is not None else "invite.leadNew",
            store=store_name,
        )
        body = email_t(lang, "invite.body", lead=lead, url=url, **fields)
        try:
            html: str | None = render_email_template(
                "emails/store_invite.html", lang=lang,
                preheader=email_t(lang, "invite.preheader", **fields),
                year=utc_now().year, base_url=get_base_url(),
                existing=existing is not None, action_url=url,
                name=(
                    str(existing.full_name or "") if existing is not None
                    else ""
                ),
                **fields,
            )
        except Exception:  # pragma: no cover — template path
            _log.exception("store-invite: template render failed")
            html = None
        try:
            from api.Modules.Notifications.Services.smtp import send_email
            send_email(
                db, str(invite.email),
                email_t(lang, "invite.subject", store=store_name), body, html,
            )
        except Exception:  # pragma: no cover — best-effort SMTP
            _log.exception(
                "store-invite: send failed for invite %s (%s)",
                invite_id, INVITES_PATH if existing is not None else JOIN_PATH,
            )
            return 0
    return 1


__all__ = ["INVITES_PATH", "JOIN_PATH", "invite_url", "send_store_invite_email"]
