"""The platform's "Email admin" message to one store's Admins.

The route (``POST /superadmin/stores/{id}/email``) hands this to
``api.Core.Jobs.enqueue`` with primitives only (invariant 16): one
SMTP round trip per Admin must never hold the request open. The
worker opens its own session, the way every queued email does.
"""
from __future__ import annotations


def send_store_admin_email(
    addresses: list[str], subject: str, message: str,
) -> list[str]:
    """Send ``subject`` / ``message`` to each address; returns the
    addresses the mail server took (in sync mode the route reports
    them; queued, the worker log does)."""
    from api.Core.Database import SessionLocal
    from api.Modules.Notifications.Services.smtp import send_email

    sent: list[str] = []
    with SessionLocal() as db:
        for addr in addresses:
            if send_email(db, addr, subject, message):
                sent.append(addr)
    return sent


__all__ = ["send_store_admin_email"]
