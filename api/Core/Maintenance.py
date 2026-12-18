"""Maintenance mode stops people from saving (owner, 2026-12-18).

The superadmin's Maintenance switch used to show a banner and nothing
else. The owner decided it should also stop work: while it is on,
every write (POST / PUT / PATCH / DELETE) from a store login is
refused with a 503 and the maintenance message; reads keep working,
so everyone can still look at and export their books.

Still allowed while it is on:

* sign-in, sign-out and password reset (``/auth/``) — nobody gets
  locked out of their account;
* the platform's own pages (``/superadmin/``), so the switch can be
  turned off again;
* provider callbacks (``/webhooks/``): a Stripe payment that lands
  during maintenance must not be lost;
* the store computer that sends the register's files
  (``/posimport/agent/``): a machine, not a person at work, and a
  refused file would only pile up on that computer;
* platform staff (superadmin, staff), also while "Signed in as" a
  store — they are the ones doing the maintenance.

The switch is read from the database on every write, so turning it
on or off takes effect at once on every server. It fails OPEN: if
the setting cannot be read, the write goes through, the same way the
subscription gate treats what it cannot resolve.
"""
from __future__ import annotations

from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from api.Core.Subscription import SAFE_METHODS

# Matched against the FastAPI-relative path (asgi.py strips /api/v2).
MAINTENANCE_EXEMPT_PREFIXES: tuple[str, ...] = (
    "/auth/",
    "/superadmin/",
    "/webhooks/",
    "/posimport/agent/",
)

PLATFORM_ROLES = frozenset({"superadmin", "staff"})

# One line: the SPA translates it by its exact words
# (frontend/src/i18n/serverMessages.ts), and a test looks for them here.
MAINTENANCE_MESSAGE = "DineroBook is being updated. Saving is paused for a few minutes — your data is safe. Please try again shortly."  # noqa: E501


def maintenance_on() -> bool:
    """True while the superadmin's Maintenance switch is on. False
    when the setting cannot be read (fail open)."""
    try:
        from api.Core.Database import SessionLocal
        from api.Modules.Superadmin.Models import get_setting
    except Exception:
        return False
    session = SessionLocal()
    try:
        return get_setting(session, "maintenance_mode", "false") == "true"
    except Exception:
        return False
    finally:
        session.close()


def caller_is_platform_staff(request: Request) -> bool:
    """True for a superadmin or staff token, and for a store token a
    superadmin or staff member got through "Sign in as"."""
    try:
        from api.Modules.Auth.Services.jwt_issuer import decode_access_token
    except Exception:
        return False
    token = None
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip() or None
    if token is None:
        token = request.cookies.get("db_access_token") or None
    if token is None:
        return False
    try:
        claims: dict[str, Any] = decode_access_token(token)
    except Exception:
        return False
    if str(claims.get("role") or "") in PLATFORM_ROLES:
        return True
    return claims.get("impersonated_by") is not None


class MaintenanceWriteGate(BaseHTTPMiddleware):
    """Refuse writes while maintenance mode is on (see the module
    docstring for what stays allowed)."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        if request.method in SAFE_METHODS:
            return await call_next(request)
        path = request.url.path
        if any(path.startswith(p) for p in MAINTENANCE_EXEMPT_PREFIXES):
            return await call_next(request)
        if not maintenance_on() or caller_is_platform_staff(request):
            return await call_next(request)
        # 503 Service Unavailable: the server is fine, it is just not
        # taking changes right now. The SPA shows ``detail`` as is.
        return JSONResponse(
            status_code=503,
            content={"detail": MAINTENANCE_MESSAGE, "reason": "maintenance"},
            headers={"Retry-After": "300"},
        )


__all__ = [
    "MAINTENANCE_EXEMPT_PREFIXES", "MAINTENANCE_MESSAGE",
    "MaintenanceWriteGate", "caller_is_platform_staff", "maintenance_on",
]
