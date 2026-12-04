"""Auth module — Controllers (FastAPI router).

Mounts at `/api/v2/auth/*`. PR 20 ships the password-flow login
endpoint plus the JWT verification dependency that subsequent
modules (and PR 21+ Auth endpoints — TOTP, passkey, refresh) will
share.

  POST /auth/login → returns LoginResponse (access_token + user
                     summary + permissions claim list).
  GET  /auth/me   → returns the verified principal from the bearer
                     token (no DB roundtrip — claims-only).
"""
from fastapi import APIRouter, Body, Cookie, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

import os
import jwt

from api.Core.Permissions.accountant import (
    ACCOUNTANT_ROLE, require_accountant_route,
)
from api.Core.Database import get_db
from api.Core.RateLimit import limiter as _rate_limiter
from api.Modules.Auth.Models import User
from api.Modules.Auth.Requests.passkeys import (
    PasskeyListResponse, PasskeyRegisterBeginResponse,
    PasskeyRegisterFinishResponse,
)
from api.Modules.Auth.Requests.session import (
    MeResponse, SessionStatusResponse, StatusOkResponse,
)
from api.Modules.Auth.Requests import (
    ActiveSessionRow,
    ActiveSessionsResponse,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginCrossStoreRequest,
    LoginRequest,
    LoginResponse,
    MyActivityResponse,
    MyActivityRow,
    MyStoresResponse,
    OwnerAddStoreRequest,
    NotificationsResponse,
    NotificationsUpdateRequest,
    OwnerSignupRequest,
    OwnerSignupResponse,
    SwitchableStoreRow,
    ProfileResponse,
    ProfileUpdateRequest,
    PushStatusResponse,
    PushSubscribeRequest,
    PushUnsubscribeRequest,
    RecoveryLoginRequest,
    ReferralPreviewResponse,
    ResetPasswordRequest,
    SessionRevokeResponse,
    SignupRequest,
    SignupResponse,
    StoreLookupResponse,
    SwitchStoreRequest,
    SwitchStoreResponse,
    TotpEnrollConfirmRequest,
    RefreshRequest,
    TotpEnrollFinishRequest,
    TotpEnrollFinishResponse,
    TotpEnrollStartRequest,
    TotpEnrollStartResponse,
    TotpLoginRequest,
)
from api.Modules.Auth.Services import (
    LoginPendingResult,
    LoginResult,
    ProfileValidationError,
    authenticate_password,
    authenticate_password_cross_store,
    change_password,
    confirm_recovery_codes_saved,
    consume_password_reset_token,
    create_owner,
    create_store_and_owner,
    decode_access_token,
    finalize_2fa_with_recovery_code,
    finalize_2fa_with_remembered_browser,
    finalize_2fa_with_totp,
    finish_totp_enrollment,
    get_notifications_payload,
    get_profile_payload,
    issue_access_token,
    issue_password_reset_token,
    permissions_for,
    start_totp_enrollment,
    update_notifications,
    update_profile,
    verify_password_reset_token,
)
from api.Modules.Auth.Services.jwt_issuer import (
    DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
    JWTIssuer,
)
from api.Modules.Auth.Services.login import (
    AmbiguousLoginError,
    AuthenticationError,
    StoreDisabledError,
    TotpEnrollmentRequired,
)
from api.Modules.Auth.Services.store_access import (
    STORE_DISABLED_MESSAGE,
    claims_locked_out_by_store,
    store_is_active,
    user_locked_out_by_store,
)
from api.Modules.Auth.Services.signup import SignupConflictError
from typing import Any
from api.Core.Clock import utc_now


router = APIRouter()


_ACCESS_TOKEN_COOKIE = "db_access_token"
_REFRESH_TOKEN_COOKIE = "db_refresh_token"
# Refresh cookie is scoped to ``/api/v2/auth/`` (refresh + logout
# are the only consumers) so it doesn't ride along with every API
# call. ``Path`` here is the SPA-visible path; the dispatcher in
# ``asgi.py`` strips ``/api/v2`` before forwarding to FastAPI, but
# the browser sees the full mount.
_REFRESH_COOKIE_PATH = "/api/v2/auth"


def _is_https_prod() -> bool:
    """``True`` when the deployment is HTTPS — cookies need the
    ``Secure`` flag so iOS PWAs + modern browsers persist them
    correctly between sessions.

    Detection priority:
      1. ``APP_BASE_URL`` starts with ``https://`` — explicit prod.
      2. ``RENDER`` env var is set — Render injects this in every
         service; the platform always serves over HTTPS.
      3. ``DATABASE_URL`` starts with ``postgres`` — dev uses
         SQLite, prod uses Postgres.  Belt + suspenders.

    Without ``Secure``, iOS Safari aggressively drops cookies in
    PWA mode (the "PWA logs out on cold open" bug), and Chrome's
    "Lax+POST" + future SameSite tightening could break the
    refresh-token round-trip too.  Marking cookies Secure on every
    HTTPS deploy is safe — browsers treat ``localhost`` as
    Secure-equivalent so dev over plain HTTP still works.
    """
    if os.environ.get("APP_BASE_URL", "").startswith("https://"):
        return True
    if os.environ.get("RENDER"):
        return True
    if os.environ.get("DATABASE_URL", "").startswith("postgres"):
        return True
    return False


# Log the auth-cookie posture once at import time so the operator
# can confirm Secure cookies are actually being set in prod without
# spelunking through individual response headers.  Tagged at INFO
# so it surfaces in Render's default log filter.
import logging as _logging  # noqa: E402
_cookie_posture_log = _logging.getLogger("api.Modules.Auth.cookies")
_cookie_posture_log.info(
    "auth.cookie_posture secure=%s app_base_url=%s render=%s",
    _is_https_prod(),
    bool(os.environ.get("APP_BASE_URL")),
    bool(os.environ.get("RENDER")),
)


def _set_access_token_cookie(response: Response, token: str) -> None:
    """Set the httpOnly access-token cookie. ``SameSite=Lax`` so
    the cookie rides with top-level GETs from external sites (the
    Stripe-checkout return URL, e.g.) but isn't sent on
    cross-origin embedded requests — the XSRF protection that
    closes the Authorization-header-in-localStorage gap PR P0 #1
    wanted to fix."""
    response.set_cookie(
        key=_ACCESS_TOKEN_COOKIE,
        value=token,
        max_age=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_is_https_prod(),
        path="/",
    )


def _set_refresh_token_cookie(
    response: Response, jti: str, max_age_seconds: int,
) -> None:
    """Drop the opaque refresh secret into a scoped httpOnly cookie.
    Scoped to ``/api/v2/auth`` so it's only sent to the refresh +
    logout endpoints; reduces exposure on every other API call."""
    response.set_cookie(
        key=_REFRESH_TOKEN_COOKIE,
        value=jti,
        max_age=max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=_is_https_prod(),
        path=_REFRESH_COOKIE_PATH,
    )


def _clear_refresh_token_cookie(response: Response) -> None:
    response.delete_cookie(
        key=_REFRESH_TOKEN_COOKIE,
        path=_REFRESH_COOKIE_PATH,
        samesite="lax",
        secure=_is_https_prod(),
    )


def _clear_access_token_cookie(response: Response) -> None:
    """Drop the access-token cookie. Used by ``/auth/logout`` and
    the 401 response path."""
    response.delete_cookie(
        key=_ACCESS_TOKEN_COOKIE,
        path="/",
        samesite="lax",
        secure=_is_https_prod(),
    )


def _set_trusted_browser_cookie(response: Response, raw: str) -> None:
    """"Remember this browser" (``Services/remembered_browser.py``):
    the secret that lets this browser skip the 2FA code after the
    password. httpOnly, ``SameSite=Strict`` (only our own sign-in page
    ever sends it) and scoped to ``/api/v2/auth`` like the refresh
    cookie, so it never rides along with other API calls."""
    from api.Modules.Auth.Services.remembered_browser import (
        COOKIE_NAME, REMEMBER_DAYS,
    )
    response.set_cookie(
        key=COOKIE_NAME,
        value=raw,
        max_age=REMEMBER_DAYS * 24 * 60 * 60,
        httponly=True,
        samesite="strict",
        secure=_is_https_prod(),
        path=_REFRESH_COOKIE_PATH,
    )


def _remember_this_browser(
    db: Session, request: Request, response: Response, user_id: int,
) -> None:
    """The 2FA step's "Remember this browser for 30 days" box, after a
    code or recovery code checked out. The caller commits."""
    from api.Modules.Auth.Services.remembered_browser import remember
    user = db.get(User, user_id)
    if user is None:
        return
    raw = remember(db, user, user_agent=_client_user_agent(request))
    _set_trusted_browser_cookie(response, raw)


def _try_remembered_browser(
    db: Session,
    result: LoginResult | LoginPendingResult,
    browser_secret: str | None,
) -> LoginResult | LoginPendingResult:
    """A password sign-in that needs the 2FA code goes straight in when
    this browser was remembered on the 2FA step; otherwise the pending
    sign-in stands. Never skips enrolment."""
    if (
        not browser_secret
        or not isinstance(result, LoginPendingResult)
        or result.enroll_required
    ):
        return result
    remembered = finalize_2fa_with_remembered_browser(
        db, pending_token=result.pending_token, browser_secret=browser_secret,
    )
    return remembered if remembered is not None else result


# Public names for the two cookie writers another controller needs:
# impersonation (``Superadmin``) hands the browser a customer's
# token the same way login does, and takes it back the same way
# logout does. The SPA authenticates with this cookie alone, so a
# token that only travels in a JSON body never reaches the API.
set_access_token_cookie = _set_access_token_cookie
clear_access_token_cookie = _clear_access_token_cookie


def get_principal(
    request: Request,
    authorization: str | None = Header(default=None),
    db_access_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """FastAPI dependency: decode + verify a JWT and return the
    claims dict. Accepts the token from either the
    ``Authorization: Bearer <token>`` header (used by scripts,
    tests, and any external API caller) OR the httpOnly
    ``db_access_token`` cookie (used by the SPA after the
    cookie-JWT cutover in PR #559).

    Raises 401 on missing / malformed / expired / bad signature,
    and 401 when the token no longer describes a live principal
    (see ``_require_live_principal``), and 403 when an accountant
    calls a route outside its list (``require_accountant_route``).
    """
    token: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip() or None
    if token is None and db_access_token:
        token = db_access_token.strip() or None
    if token is None:
        raise HTTPException(
            status_code=401,
            detail="Missing or malformed Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=401, detail="Token has expired",
            headers={"WWW-Authenticate": 'Bearer error="expired"'},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=401, detail="Invalid token",
            headers={"WWW-Authenticate": 'Bearer error="invalid"'},
        )
    _require_live_principal(db, claims)
    # Second lock on the view-only accountant role: only the routes
    # on its list answer it (api/Core/Permissions/accountant.py).
    require_accountant_route(request, claims)
    return claims


def _require_live_principal(db: Session, claims: dict[str, Any]) -> None:
    """A signed token is not enough: the person it names must still
    be who it says, and the session it belongs to must not have
    been signed out.

    Before this check an access token outlived every revocation
    for its 30-minute TTL: a demoted admin kept admin access, a
    deactivated login kept working, and "revoke sessions" only
    bit at the next refresh. Three cheap checks per request, all
    on indexed columns:

    * the user row exists and is active;
    * the token's ``role`` is the row's role (an owner's
      switch-store token carries ``role=admin`` plus ``owner_id``
      and is the one sanctioned mismatch); a token for one of the
      person's further stores (``StoreMember``) must name a store
      they are still a member of, with the role they hold there;
    * the token's store has not been disabled (owner base tokens,
      the superadmin and impersonation tokens are exempt — see
      ``store_access.claims_locked_out_by_store``);
    * when the token names a session (``sid``), at least one
      refresh row of that session is still alive. A session with
      no rows at all (tokens minted outside the login flow) is
      left alone: only the signing secret can mint those.
    """
    sub = claims.get("sub")
    if sub is None:
        return
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        return
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401, detail="Account is no longer active",
            headers={"WWW-Authenticate": 'Bearer error="invalid"'},
        )
    role = str(claims.get("role") or "")
    owner_context = (
        user.role == "owner" and claims.get("owner_id") is not None
        and str(claims.get("owner_id")) == str(user_id)
    )
    token_store = claims.get("store_id")
    at_member_store = (
        not owner_context
        and token_store is not None and user.store_id is not None
        and str(token_store) != str(user.store_id)
    )
    if at_member_store:
        # A token for a further store (Store members): the person
        # must still be a member there, with the token's role.
        from api.Modules.Auth.Services.members import role_at_store
        if role_at_store(db, user, token_store) != role:
            raise HTTPException(
                status_code=401,
                detail="Your access to this store changed; sign in again",
                headers={"WWW-Authenticate": 'Bearer error="invalid"'},
            )
    elif role != (user.role or "") and not owner_context:
        raise HTTPException(
            status_code=401,
            detail="Your account type changed; sign in again",
            headers={"WWW-Authenticate": 'Bearer error="invalid"'},
        )
    if claims_locked_out_by_store(db, claims):
        # The superadmin disabled this store: its sessions end on
        # the next call (401 → the SPA's refresh is refused too →
        # sign-in page, which then says why).
        raise HTTPException(
            status_code=401, detail=STORE_DISABLED_MESSAGE,
            headers={"WWW-Authenticate": 'Bearer error="invalid"'},
        )
    sid = claims.get("sid")
    if sid:
        from api.Modules.Auth.Models import RefreshToken
        rows = (
            db.query(RefreshToken.revoked_at, RefreshToken.expires_at)
              .filter(RefreshToken.user_id == user_id,
                      RefreshToken.session_id == str(sid))
              .all()
        )
        now = utc_now()
        if rows and not any(
            revoked_at is None and expires_at > now
            for revoked_at, expires_at in rows
        ):
            raise HTTPException(
                status_code=401, detail="Session was signed out",
                headers={"WWW-Authenticate": 'Bearer error="invalid"'},
            )


def _client_user_agent(request: Request | None) -> str:
    """Pull the User-Agent header off the request, capped at 255
    chars (the refresh-token column width). Empty when no request
    is in play (e.g. tests using the Service directly)."""
    if request is None:
        return ""
    return (request.headers.get("user-agent") or "")[:255]


def _client_ip_address(request: Request | None) -> str:
    """The address shown on Account → Devices and in the new sign-in
    alert. Same rule as the rate limiter (``client_ip``): the entry
    Render's proxy appended, never one the client wrote into
    X-Forwarded-For itself. Capped at 45 chars (IPv6 + zone-id)."""
    if request is None:
        return ""
    from api.Core.RateLimit import client_ip
    return client_ip(request)[:45]


def _alert_if_new_device(user_id: int, session_id: str) -> None:
    """Queue the new sign-in alert. Never lets a failure reach the
    sign-in: the person is already authenticated by now."""
    try:
        from api.Core.Jobs import enqueue
        from api.Modules.Notifications.Services.new_sign_in import (
            send_new_sign_in_alert,
        )
        enqueue(send_new_sign_in_alert, int(user_id), str(session_id))
    except Exception:
        _logging.getLogger(__name__).exception(
            "new-sign-in alert failed for user_id=%s", user_id,
        )


def _to_login_response(
    result: LoginResult | LoginPendingResult,
    response: Response | None = None,
    db: Session | None = None,
    request: Request | None = None,
    linked_user_ids: list[int] | None = None,
) -> LoginResponse:
    """Translate a Service result (full or pending) into the
    polymorphic ``LoginResponse`` shape. Centralised so every
    login-ish route emits the exact same envelope.

    When the result is a full ``LoginResult`` and a ``Response``
    is supplied, also:

      1. Issue a refresh token (which mints the chain's
         ``session_id`` + captures the User-Agent / IP off the
         request) and set the ``db_refresh_token`` cookie.
      2. Re-mint the access token with the new ``sid`` claim and
         set the ``db_access_token`` cookie.

    ``linked_user_ids`` (an accountant's other stores that the same
    password opened, ``Services/linked_logins.py``) each get a
    refresh row in the SAME session, so the in-app store switch can
    move between them without another sign-in.

    Body still carries ``access_token`` for backward compat with
    non-SPA callers (curl, scripts, tests).
    """
    if isinstance(result, LoginPendingResult):
        return LoginResponse(
            requires_totp=True,
            pending_token=result.pending_token,
            user_id=result.user_id,
            has_recovery_codes=result.has_recovery_codes,
            enroll_required=result.enroll_required,
            expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        )

    access_token = result.access_token
    if response is not None and db is not None:
        from api.Modules.Auth.Services.refresh import (
            issue as _issue_refresh, refresh_ttl_for_role,
        )
        # Role-scoped chain lifetime: the support role gets a hard
        # 7-day login window (reuse() never extends expires_at, so
        # this TTL is the absolute expiry).
        _refresh_ttl = refresh_ttl_for_role(result.role)
        issued = _issue_refresh(
            db, user_id=result.user_id,
            ttl_seconds=_refresh_ttl,
            user_agent=_client_user_agent(request),
            ip_address=_client_ip_address(request),
        )
        if linked_user_ids:
            from api.Modules.Auth.Services.linked_logins import link_session
            link_session(
                db, session_id=issued.session_id,
                user_ids=list(linked_user_ids),
                ttl_seconds=_refresh_ttl,
                user_agent=_client_user_agent(request),
                ip_address=_client_ip_address(request),
            )
        # Re-mint the access token now that we have a session_id
        # so every authed request can identify its own session
        # cheaply (no extra DB lookup).
        from api.Modules.Auth.Services.login import permissions_for
        issuer = JWTIssuer(
            sub=result.user_id,
            role=result.role,
            store_id=result.store_id,
            permissions=list(result.permissions or permissions_for(
                result.role, db,
                store_id=result.store_id, user_id=result.user_id,
            )),
            full_name=result.full_name,
            username=result.username,
            session_id=issued.session_id,
        )
        access_token = issue_access_token(issuer)
        db.commit()
        _set_access_token_cookie(response, access_token)
        _set_refresh_token_cookie(
            response, issued.jti,
            max_age_seconds=_refresh_ttl,
        )
        _alert_if_new_device(result.user_id, issued.session_id)
    elif response is not None:
        _set_access_token_cookie(response, access_token)

    refresh_jti = issued.jti if (response is not None and db is not None) else None
    return LoginResponse(
        access_token=access_token,
        expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=result.user_id,
        username=result.username,
        full_name=result.full_name,
        role=result.role,
        store_id=result.store_id,
        permissions=result.permissions,
        refresh_jti=refresh_jti,
    )


# Cookie name + lifetime preserved from the legacy /login/<slug>
# Flask handler so behaviour stays identical: an installed-PWA
# employee who lands on `/` (or any chrome-only legacy page)
# still gets bounced to their store's sign-in URL via the
# `_active_store_from_cookie` helper. Set on every per-store
# login here too.
_LAST_STORE_SLUG_COOKIE = "ds_last_store"
_LAST_STORE_SLUG_MAX_AGE = 60 * 60 * 24 * 365  # 1 year


def _set_last_store_slug_cookie(response: Response, slug: str) -> None:
    """Set the ``ds_last_store`` cookie. Used by the per-store
    login flow so ``/app/login/{slug}`` and a bare ``/app/login``
    can pre-fill the slug field on next visit. HttpOnly + SameSite=Lax
    + Secure in prod."""
    response.set_cookie(
        key=_LAST_STORE_SLUG_COOKIE,
        value=slug,
        max_age=_LAST_STORE_SLUG_MAX_AGE,
        httponly=True,
        samesite="lax",
    )


def _record_login_event(db: Session, user_id: int, *, method: str = "") -> None:
    """Append a LoginEvent + bump User.last_login_at. Called by every
    SPA-side login path so the DAU/MAU report stays accurate. Mirrors
    `app._record_login`, but uses the FastAPI request-scoped session
    rather than Flask's. Caller is responsible for committing."""
    from api.Modules.Auth.Models import LoginEvent
    u = db.get(User, user_id)
    if u is None:
        return
    u.last_login_at = utc_now()
    db.add(LoginEvent(
        user_id=u.id, role=u.role or "",
        method=method, at=utc_now(),
    ))


def _store_disabled_http() -> HTTPException:
    """The answer to a login whose credentials checked out but whose
    store the superadmin disabled. 403, not 401: the SPA reads a 401
    as "try a silent refresh, then bounce to sign-in", and the
    person is already on the sign-in page — they need the reason."""
    return HTTPException(status_code=403, detail=STORE_DISABLED_MESSAGE)


@router.post("/login", response_model=LoginResponse)
@_rate_limiter.limit("10/minute;50/hour")
def login_route(
    request: Request,
    body: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
    db_trusted_browser: str | None = Cookie(default=None),
) -> LoginResponse:
    try:
        result = authenticate_password(
            db,
            store_id=body.store_id,
            username=body.username,
            password=body.password,
        )
        # After the password: a browser remembered on the 2FA step
        # skips the code (Services/remembered_browser.py).
        result = _try_remembered_browser(db, result, db_trusted_browser)
    except StoreDisabledError:
        raise _store_disabled_http()
    except AuthenticationError:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password",
        )
    except TotpEnrollmentRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    # Record the LoginEvent so DAU/MAU stays accurate. Legacy Flask
    # /login routes did this via app._record_login; the SPA path
    # mirrors it here so the report doesn't go dark on migrated users.
    _record_login_event(db, result.user_id, method="password")
    # An accountant signing in to one store also links every other
    # accountant login the same password opens (the store picker
    # sends them here with the store they chose), so the store
    # switch works without signing in again.
    linked: list[int] = []
    if isinstance(result, LoginResult):
        from api.Modules.Auth.Services.linked_logins import (
            linked_accountant_ids,
        )
        linked = linked_accountant_ids(
            db, user_id=result.user_id, role=result.role,
            username=body.username, password=body.password,
        )
    # If we authed against a specific store (per-store login flow),
    # remember it in the cookie so legacy /-route fallbacks redirect
    # the user to their store's URL on next visit.
    if body.store_id is not None:
        from api.Modules.Tenancy.Models import Store
        store = db.get(Store, body.store_id)
        if store is not None and store.slug:
            _set_last_store_slug_cookie(response, store.slug)
    db.commit()
    return _to_login_response(
        result, response, db, request, linked_user_ids=linked,
    )


@router.get(
    "/store-by-slug/{slug}", response_model=StoreLookupResponse,
)
@_rate_limiter.limit("60/minute")
def store_by_slug_route(
    request: Request,
    slug: str, db: Session = Depends(get_db),  # noqa: ARG001
) -> StoreLookupResponse:
    """Public store lookup for the SPA's per-store login page.
    Mirrors the legacy `/login/<slug>` route's "store must exist
    + be active" guard — inactive / unknown slugs return 404 so
    the SPA shows the same opaque-not-found shell.

    Returns just the public-safe fields (id, name, slug). No
    private detail (Stripe IDs, plan, retention dates) is exposed
    here — that lives behind the JWT-protected /admin/store-info
    endpoint."""
    from api.Modules.Tenancy.Models import Store
    s = (
        db.query(Store)
          .filter(Store.slug == (slug or "").strip().lower())
          .first()
    )
    if s is None or not s.is_active:
        raise HTTPException(status_code=404, detail="Store not found")
    return StoreLookupResponse(
        store_id=s.id, name=s.name or "", slug=s.slug or "",
    )


@router.post("/login-cross-store", response_model=LoginResponse)
@_rate_limiter.limit("10/minute;50/hour")
def login_cross_store_route(
    request: Request,
    body: LoginCrossStoreRequest,
    response: Response,
    db: Session = Depends(get_db),
    db_trusted_browser: str | None = Cookie(default=None),
) -> LoginResponse:
    """Cross-store JWT login for the SPA's sign-in page. Same
    response shape as `/auth/login`, but takes username +
    password only — the store is resolved from the credentials.

    **Every role signs in here, employees included.** The old
    employee rejection ("use your store's sign-in page") predates
    the unified sign-in page and left employee logins unusable.

    Returns 409 with `{code: "store_ambiguous", stores: [...]}`
    when the same credentials are valid at more than one store;
    the client re-submits to `/auth/login` with the chosen
    `store_id`.
    """
    try:
        result = authenticate_password_cross_store(
            db, username=body.username, password=body.password,
        )
        # After the password: a browser remembered on the 2FA step
        # skips the code (Services/remembered_browser.py).
        result = _try_remembered_browser(db, result, db_trusted_browser)
    except StoreDisabledError:
        raise _store_disabled_http()
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401, detail=str(exc) or "Invalid username or password",
        )
    except AmbiguousLoginError as exc:
        # Credentials are good; we just need to know which account
        # they meant. 3xx is semantically closer but this is a PWA
        # — service workers and proxies handle redirects in ways a
        # login flow shouldn't depend on. The `code` discriminator
        # keeps it apart from the TOTP-enrollment 409 without the
        # client string-matching a message.
        raise HTTPException(
            status_code=409,
            detail={
                "code": "store_ambiguous",
                "message": str(exc),
                "stores": exc.choices,
            },
        )
    except TotpEnrollmentRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _record_login_event(db, result.user_id, method="password")
    db.commit()
    return _to_login_response(result, response, db, request)


@router.post("/login/totp", response_model=LoginResponse)
@_rate_limiter.limit("10/minute;50/hour")
def login_totp_route(
    request: Request,
    body: TotpLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """Exchange a 2FA-pending token + 6-digit TOTP code for a real
    access token. Pending token comes from the previous
    `/auth/login` (or `/auth/login-cross-store`) response when
    `requires_totp=True`."""
    try:
        result = finalize_2fa_with_totp(
            db, pending_token=body.pending_token, code=body.code,
        )
    except StoreDisabledError:
        raise _store_disabled_http()
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401, detail=str(exc) or "Invalid verification code",
        )
    if body.remember_browser:
        _remember_this_browser(db, request, response, result.user_id)
    db.commit()
    return _to_login_response(result, response, db, request)


@router.post("/login/recovery", response_model=LoginResponse)
@_rate_limiter.limit("10/minute;50/hour")
def login_recovery_route(
    request: Request,
    body: RecoveryLoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """Exchange a 2FA-pending token + a single-use recovery code
    for a real access token. Recovery code is consumed on success."""
    try:
        result = finalize_2fa_with_recovery_code(
            db, pending_token=body.pending_token, code=body.code,
        )
    except StoreDisabledError:
        raise _store_disabled_http()
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401, detail=str(exc) or "Invalid recovery code",
        )
    if body.remember_browser:
        _remember_this_browser(db, request, response, result.user_id)
    db.commit()
    return _to_login_response(result, response, db, request)


@router.post(
    "/login/totp/enroll/start", response_model=TotpEnrollStartResponse,
)
@_rate_limiter.limit("10/minute;50/hour")
def login_totp_enroll_start_route(
    request: Request,
    body: TotpEnrollStartRequest, db: Session = Depends(get_db),
) -> TotpEnrollStartResponse:
    """Mint a TOTP secret for the still-pending user and return the
    QR SVG + secret + chunks the SPA renders. Idempotent — refreshes
    return the same secret so a half-scanned QR stays valid."""
    try:
        payload = start_totp_enrollment(db, pending_token=body.pending_token)
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc) or "Invalid pending token")
    db.commit()
    return TotpEnrollStartResponse(**payload)


@router.post(
    "/login/totp/enroll/finish", response_model=TotpEnrollFinishResponse,
)
@_rate_limiter.limit("10/minute;50/hour")
def login_totp_enroll_finish_route(
    request: Request,
    body: TotpEnrollFinishRequest, db: Session = Depends(get_db),
) -> TotpEnrollFinishResponse:
    """Verify the user's first 6-digit code, mark enrollment
    complete, and return one-shot recovery codes. The SPA holds
    these in component state and shows them once — they are not
    retrievable later."""
    try:
        codes = finish_totp_enrollment(
            db, pending_token=body.pending_token, code=body.code,
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=401, detail=str(exc) or "Invalid verification code",
        )
    db.commit()
    return TotpEnrollFinishResponse(recovery_codes=codes)


@router.post(
    "/login/totp/enroll/confirm", response_model=LoginResponse,
)
@_rate_limiter.limit("10/minute;50/hour")
def login_totp_enroll_confirm_route(
    request: Request,
    body: TotpEnrollConfirmRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> LoginResponse:
    """User has saved their recovery codes. Exchange the still-valid
    pending token for a real access token. Symmetric with
    /login/totp and /login/recovery — same envelope shape."""
    try:
        result = confirm_recovery_codes_saved(
            db, pending_token=body.pending_token,
        )
    except StoreDisabledError:
        raise _store_disabled_http()
    except AuthenticationError as exc:
        raise HTTPException(status_code=401, detail=str(exc) or "Invalid pending token")
    db.commit()
    return _to_login_response(result, response, db, request)


@router.post("/logout", status_code=204)
def logout_route(
    response: Response,
    db_refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Clear both the access-token + refresh-token cookies and
    revoke the refresh row server-side.

    The access JWT is still cryptographically valid until its
    30-minute exp, but the browser no longer ships either cookie
    and the refresh row's ``revoked_at`` is set — so even an
    attacker who captured the access cookie before logout can
    only use it for the remaining minutes of its TTL, and the
    matching refresh chain is already burned.
    """
    if db_refresh_token:
        # The whole sign-in, not just this row: a linked accountant
        # sign-in holds one row per store (``revoke_session_chain``).
        from api.Modules.Auth.Services.refresh import revoke_session_chain
        revoke_session_chain(db, jti=db_refresh_token)
        db.commit()
    _clear_access_token_cookie(response)
    _clear_refresh_token_cookie(response)
    response.status_code = 204
    return response


@router.post("/refresh", response_model=LoginResponse)
@_rate_limiter.limit("20/minute;200/hour")
def refresh_route(
    request: Request,
    response: Response,
    body: RefreshRequest | None = Body(default=None),
    db_refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> LoginResponse:
    """Validate the refresh token + mint a fresh access JWT.

    Accepts the refresh JTI from two sources (first match wins):
      1. ``db_refresh_token`` httpOnly cookie (normal browser path)
      2. ``refresh_token`` in a JSON request body (PWA fallback —
         Chrome standalone windows clear httpOnly cookies between
         sessions, so the SPA stores the JTI in localStorage as
         backup and sends it in the body)

    Failures clear both cookies and return 401.
    """
    import logging
    _refresh_log = logging.getLogger("api.Modules.Auth.refresh")
    ua = _client_user_agent(request)[:60]
    # PWA fallback: if the httpOnly cookie is gone, accept the
    # JTI from the request body. The cookie always wins.
    if not db_refresh_token and body is not None and body.refresh_token:
        db_refresh_token = body.refresh_token.strip() or None
    if not db_refresh_token:
        _refresh_log.info(
            "auth.refresh_no_cookie ua=%r ip=%s",
            ua, _client_ip_address(request),
        )
        _clear_access_token_cookie(response)
        _clear_refresh_token_cookie(response)
        raise HTTPException(
            status_code=401, detail="No refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    from api.Modules.Auth.Services.refresh import (
        DEFAULT_REFRESH_TOKEN_TTL_SECONDS,
        RefreshTokenInvalid, reuse as _reuse,
    )
    try:
        row = _reuse(
            db, jti=db_refresh_token,
            user_agent=_client_user_agent(request),
            ip_address=_client_ip_address(request),
        )
    except RefreshTokenInvalid as exc:
        _refresh_log.info(
            "auth.refresh_invalid jti=%s... reason=%s ua=%r",
            db_refresh_token[:8], type(exc).__name__, ua,
        )
        _clear_access_token_cookie(response)
        _clear_refresh_token_cookie(response)
        raise HTTPException(
            status_code=401, detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        _refresh_log.warning(
            "auth.refresh_user_unavailable user_id=%s active=%s ua=%r",
            row.user_id,
            bool(getattr(user, "is_active", False)) if user else False,
            ua,
        )
        _clear_access_token_cookie(response)
        _clear_refresh_token_cookie(response)
        raise HTTPException(status_code=401, detail="User unavailable")
    if user_locked_out_by_store(db, user):
        # Refuse without revoking the chain: re-enabling the store
        # is the only step needed to get back in.
        _refresh_log.info(
            "auth.refresh_store_disabled user_id=%s store_id=%s ua=%r",
            user.id, user.store_id, ua,
        )
        _clear_access_token_cookie(response)
        _clear_refresh_token_cookie(response)
        raise HTTPException(status_code=401, detail=STORE_DISABLED_MESSAGE)
    perms = permissions_for(
        user.role, db, store_id=user.store_id, user_id=user.id,
    )
    new_access = issue_access_token(JWTIssuer(
        sub=user.id, role=user.role or "",
        store_id=user.store_id, permissions=perms,
        full_name=user.full_name or "",
        username=user.username,
        session_id=row.session_id,
    ))
    _set_access_token_cookie(response, new_access)
    # Re-set the same refresh cookie to extend its max-age so
    # active users never see a login screen — but never past the
    # row's own expiry: ``reuse()`` doesn't extend ``expires_at``,
    # so the chain has an absolute end (7 days for the support
    # role) and the cookie shouldn't outlive it.
    _remaining = int((row.expires_at - utc_now()).total_seconds())
    _set_refresh_token_cookie(
        response, row.jti,
        max_age_seconds=max(
            60, min(DEFAULT_REFRESH_TOKEN_TTL_SECONDS, _remaining),
        ),
    )
    db.commit()
    _refresh_log.info(
        "auth.refresh_ok user_id=%s session_id=%s ua=%r",
        user.id, row.session_id, ua,
    )
    return LoginResponse(
        access_token=new_access,
        expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=user.id,
        username=user.username,
        full_name=user.full_name or "",
        role=user.role or "",
        store_id=user.store_id,
        permissions=perms,
        refresh_jti=row.jti,
    )


@router.get(
    "/me", response_model=None,
    responses={200: {"model": MeResponse}},
)
def me_route(claims: dict[str, Any] = Depends(get_principal)) -> dict[str, Any]:
    """Echo the verified JWT claims. Useful for the React app's first
    paint to confirm the token is still valid + render user chrome
    without a separate DB roundtrip."""
    return {
        "user_id": int(claims["sub"]),
        "username": claims.get("username", ""),
        "full_name": claims.get("name", ""),
        "role": claims.get("role", ""),
        "store_id": claims.get("store_id"),
        "permissions": claims.get("perms", []),
    }


@router.get(
    "/session-status", response_model=None,
    responses={200: {"model": SessionStatusResponse}},
)
def session_status_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Store-gate status for the authed user's SPA shell (PR C).

    Every authed role calls this on app load so the chrome can decide
    whether to gate the user out of the app to a "re-subscribe" /
    "suspended" screen. Read-only — no login/token logic, no writes.

    Returns ``{gated, reason, plan, store_name}``:
      * ``gated``  — True when the store is frozen or its subscription
        has fully lapsed (see ``store_gate_status``).
      * ``reason`` — "frozen" | "subscription" | "".
      * ``plan``   — the store's plan slug (for the re-subscribe copy).
      * ``store_name`` — shown on the gate screen.

    A superadmin (no ``store_id``) is never gated — they operate the
    platform, not a store.

    Also carries the store's ``business_type`` and the module flags
    currently ON (``features``) so the shell can decide which nav
    sections and routes to render — a convenience store doesn't see
    the money-transfer ledger it never uses. Store-less principals
    (superadmin, owner) get every module.

    ``features`` is further intersected with the user's per-user
    ``module_access`` grants (U-3) — an admin/employee restricted
    to specific modules sees only those. Owners (including owners
    switched into a store — sub resolves to the owner row) and
    superadmin are never restricted.

    ``timezone`` is the IANA zone every date and time in the SPA
    renders in, and the zone "today" is read in: the store's
    (Settings → General), else the person's own (store-less
    principals: superadmin, owner portfolio), else "" — the
    device's zone.

    ``permissions`` is the principal's LIVE effective list — the
    same resolution ``permissions_for`` bakes into a token at login,
    read from Casbin now. The SPA gates its nav and routes on the
    ``perms`` claim cached at login, and an access token outlives a
    permission change by up to its TTL (the overlay write revokes
    the refresh row, not the access token — ``get_principal`` is
    deliberately DB-free). The API already enforces live, so this
    is how the chrome catches up on the next shell load instead of
    showing a page the API will 403. Owner switch-store tokens keep
    their role-only resolution (see the Auth INVARIANTS)."""
    from api.Core.Permissions import permissions_for as _live_perms
    from api.Modules.Staff.Services import limit_store_permissions
    from api.Modules.Billing.Services import store_gate_status
    from api.Modules.Billing.Services.feature_flags import (
        enabled_module_flags_for_user,
    )
    from api.Core.Clock import display_timezone
    from api.Modules.Billing.Services.trial import trial_banner
    from api.Modules.Tenancy.Models import Store, User
    store_id = claims.get("store_id")
    store = db.get(Store, int(store_id)) if store_id is not None else None
    sub = claims.get("sub")
    user = db.get(User, int(sub)) if sub is not None else None
    status = store_gate_status(store)
    impersonated_by = claims.get("impersonated_by")
    return {
        "gated": bool(status["gated"]),
        "reason": str(status["reason"]),
        # Set while a superadmin is signed in AS this person (the
        # token carries ``impersonated_by``); the shell shows the
        # banner and the "exit" control from this, not from local
        # state that a reload or a silent refresh would lose.
        "impersonation": (
            {
                "by_user_id": int(impersonated_by),
                "by_name": str(claims.get("impersonator_name") or ""),
            }
            if impersonated_by is not None else None
        ),
        "plan": (store.plan or "") if store is not None else "",
        "store_name": (store.name or "") if store is not None else "",
        "timezone": display_timezone(store, user),
        "business_type": (
            (store.business_type or "msb_hybrid")
            if store is not None else ""
        ),
        "features": enabled_module_flags_for_user(db, store, user),
        "permissions": limit_store_permissions(claims, _live_perms(
            str(claims.get("role") or ""),
            store_id=int(store_id) if store_id is not None else None,
            # An owner who switched into a store carries an
            # ``owner_id`` claim and a role-only token; never apply
            # a per-user overlay to that context.
            user_id=(
                None if claims.get("owner_id") is not None
                else (int(sub) if sub is not None else None)
            ),
        )),
        # Trial countdown for the topbar (W-1). Present for the WHOLE
        # trial, not just the last few days: "5 days left" on day two
        # sets an expectation, while something that appears near the
        # end reads as an alarm. None for paid stores.
        "trial": trial_banner(store),
    }


@router.get("/profile", response_model=ProfileResponse)
def get_profile_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ProfileResponse:
    """Full Profile-page payload for the authed user. Includes
    editable fields (full_name, email, phone, timezone), read-only
    metadata (role, created_at, last_login_at), and the timezone
    dropdown options. Powers /app/account/profile."""
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return ProfileResponse(**get_profile_payload(user))


@router.put("/profile", response_model=ProfileResponse)
def update_profile_route(
    body: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ProfileResponse:
    """Update one or more profile fields. Field-level validation
    errors come back as 422 with a `field_errors` dict the SPA
    renders inline (same shape the legacy Jinja form used)."""
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        update_profile(
            db, user,
            full_name=body.full_name,
            email=body.email,
            phone=body.phone,
            timezone=body.timezone,
            theme_preference=body.theme_preference,
            language=body.language,
        )
    except ProfileValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"field_errors": exc.field_errors},
        )
    db.commit()
    return ProfileResponse(**get_profile_payload(user))


@router.get("/notifications", response_model=NotificationsResponse)
def get_notifications_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> NotificationsResponse:
    """Per-user notification preferences. Powers
    /app/account/notifications. `trial_toggle_applies` tells the
    SPA whether the Trial-ending toggle should render as
    interactive or as a greyed-out informational row."""
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return NotificationsResponse(**get_notifications_payload(db, user))


@router.put("/notifications", response_model=NotificationsResponse)
def update_notifications_route(
    body: NotificationsUpdateRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> NotificationsResponse:
    """Apply notification preference changes. Both fields
    optional — None means 'don't touch'. Returns the canonical
    state after the update."""
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    update_notifications(
        db, user,
        notify_trial_reminders=body.notify_trial_reminders,
        notify_announcement_email=body.notify_announcement_email,
        notify_locked_day_digest=body.notify_locked_day_digest,
        notify_daily_summary=body.notify_daily_summary,
        notify_trial_reminders_push=body.notify_trial_reminders_push,
        notify_announcement_push=body.notify_announcement_push,
        notify_locked_day_digest_push=body.notify_locked_day_digest_push,
        notify_daily_summary_push=body.notify_daily_summary_push,
        notify_high_variance=body.notify_high_variance,
        notify_high_variance_push=body.notify_high_variance_push,
        notify_store_offline=body.notify_store_offline,
        notify_store_offline_push=body.notify_store_offline_push,
        notify_ticket_updates=body.notify_ticket_updates,
        notify_ticket_updates_push=body.notify_ticket_updates_push,
        notify_new_sign_in=body.notify_new_sign_in,
        notify_new_sign_in_push=body.notify_new_sign_in_push,
    )
    db.commit()
    return NotificationsResponse(**get_notifications_payload(db, user))


# ── User data export (GDPR portability) ────────────────────


@router.get("/account/export", response_class=Response)
def export_my_data_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> Response:
    """Download a JSON dump of the authed user's personal data.

    Includes profile fields, notification preferences, session
    history, audit log entries the user generated, and an
    inventory of authenticators (passkey names, not secrets).
    Does NOT include other users' data or store-wide records the
    user just happened to view.
    """
    import json
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    from api.Core.Clock import iso_or_none as _iso
    from api.Modules.Notifications.Services.new_sign_in import (
        wants_new_sign_in,
    )

    profile = {
        "user_id": user.id,
        "username": user.username,
        "full_name": user.full_name or "",
        "email": getattr(user, "email", "") or "",
        "phone": getattr(user, "phone", "") or "",
        "role": user.role,
        "store_id": user.store_id,
        "timezone": getattr(user, "timezone", "") or "",
        "theme_preference": getattr(user, "theme_preference", "") or "",
        "language": getattr(user, "language", "") or "",
        "is_active": bool(user.is_active),
        "created_at": _iso(getattr(user, "created_at", None)),
        "last_login_at": _iso(getattr(user, "last_login_at", None)),
        "totp_enrolled": bool(getattr(user, "totp_secret", None)),
    }

    notifications = {
        "notify_trial_reminders": bool(getattr(user, "notify_trial_reminders", True)),
        "notify_announcement_email": bool(getattr(user, "notify_announcement_email", False)),
        "notify_locked_day_digest": bool(getattr(user, "notify_locked_day_digest", True)),
        "notify_daily_summary": bool(getattr(user, "notify_daily_summary", True)),
        "notify_high_variance": bool(getattr(user, "notify_high_variance", False)),
        "notify_store_offline": bool(getattr(user, "notify_store_offline", False)),
        "notify_new_sign_in": wants_new_sign_in(user, "email"),
    }

    sessions = []
    try:
        from api.Modules.Auth.Models import RefreshToken
        rows = (
            db.query(RefreshToken)
            .filter(RefreshToken.user_id == user.id)
            .order_by(RefreshToken.created_at.desc())
            .limit(100)
            .all()
        )
        for r in rows:
            sessions.append({
                "session_id": r.session_id,
                "user_agent": r.user_agent or "",
                "ip_address": r.ip_address or "",
                "created_at": _iso(r.created_at),
                "expires_at": _iso(r.expires_at),
                "revoked_at": _iso(r.revoked_at),
            })
    except Exception:
        pass

    passkeys = []
    try:
        from api.Modules.Auth.Models import Passkey
        rows = (
            db.query(Passkey)
            .filter(Passkey.user_id == user.id)
            .all()
        )
        for p in rows:
            passkeys.append({
                "name": p.name or "",
                "registered_at": _iso(getattr(p, "registered_at", None)),
                "last_used_at": _iso(getattr(p, "last_used_at", None)),
            })
    except Exception:
        pass

    audit_entries: list[dict[str, Any]] = []
    try:
        from api.Modules.Audit.Models import OperatorAuditLog
        rows = (
            db.query(OperatorAuditLog)
            .filter(OperatorAuditLog.user_id == user.id)
            .order_by(OperatorAuditLog.created_at.desc())
            .limit(500)
            .all()
        )
        for a in rows:
            audit_entries.append({
                "store_id": a.store_id,
                "action": a.action or "",
                "target_type": a.target_type or "",
                "target_label": a.target_label or "",
                "summary": a.summary or "",
                "created_at": _iso(a.created_at),
            })
    except Exception:
        pass

    payload = {
        "exported_at": utc_now().isoformat(),
        "export_version": 1,
        "profile": profile,
        "notification_preferences": notifications,
        "sessions": sessions,
        "passkeys": passkeys,
        "audit_log_entries": audit_entries,
    }

    filename = f"dinerobook-data-{user.username}-{utc_now().strftime('%Y%m%d')}.json"
    return Response(
        content=json.dumps(payload, indent=2, default=str),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


# ── Push subscriptions ─────────────────────────────────────


@router.get("/push/status", response_model=PushStatusResponse)
def get_push_status_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PushStatusResponse:
    """Whether the push channel is server-enabled (VAPID keys set)
    plus the current user's subscription count across devices.
    Powers the "Enable browser notifications" section on
    ``/app/account/notifications``."""
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    from api.Modules.Auth.Services import push_status_payload
    return PushStatusResponse(**push_status_payload(db, user))


@router.post(
    "/push/subscribe",
    response_model=PushStatusResponse,
    status_code=201,
)
def push_subscribe_route(
    body: PushSubscribeRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PushStatusResponse:
    """Register a Web Push subscription for the current user.
    Idempotent on ``(user_id, endpoint)`` — re-subscribing on the
    same device updates the crypto material in place.

    409 when push isn't server-enabled (VAPID keys missing) so the
    SPA can surface "ask your admin to configure push" instead of
    silently storing an unusable row.
    """
    from api.Modules.Auth.Services import (
        push_status_payload,
        upsert_push_subscription,
    )
    from api.Modules.Notifications.Services.push import is_enabled
    if not is_enabled():
        raise HTTPException(
            status_code=409,
            detail="Push notifications are not enabled on this server.",
        )
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    upsert_push_subscription(
        db, user,
        endpoint=body.endpoint,
        p256dh=body.p256dh,
        auth=body.auth,
        user_agent=body.user_agent,
    )
    db.commit()
    return PushStatusResponse(**push_status_payload(db, user))


@router.delete(
    "/push/subscribe",
    response_model=PushStatusResponse,
)
def push_unsubscribe_route(
    body: PushUnsubscribeRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> PushStatusResponse:
    """Drop the current user's subscription matching the supplied
    endpoint.  Idempotent — a second DELETE returns the same
    status payload without 4xx'ing."""
    from api.Modules.Auth.Services import (
        delete_push_subscription,
        push_status_payload,
    )
    user = db.get(User, int(claims["sub"]))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    delete_push_subscription(db, user, endpoint=body.endpoint)
    db.commit()
    return PushStatusResponse(**push_status_payload(db, user))


@router.get("/activity", response_model=MyActivityResponse)
def get_my_activity_route(
    target: str = Query("", max_length=40),
    action: str = Query("", max_length=40),
    page:   int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MyActivityResponse:
    """Cross-store activity feed for the current user. Returns
    every `OperatorAuditLog` + `TransferAudit` row authored by
    `claims["sub"]`, paginated 50/page newest-first. Available
    to every authed role (employee / admin / owner / superadmin)
    — a cashier sees their own transfers; an admin sees their
    transfers + admin actions; an owner who's worked behind the
    counter at multiple stores sees rows from every store with
    `store_name` attached for disambiguation."""
    from api.Modules.Audit.Services import list_my_activity
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=401, detail="JWT is missing the subject claim.",
        )
    payload = list_my_activity(
        db, user_id=int(sub),
        target_filter=target.strip(),
        action_filter=action.strip(),
        page=page, per_page=per_page,
    )
    return MyActivityResponse(
        rows=[MyActivityRow(**r) for r in payload["rows"]],
        total=payload["total"],
        page=payload["page"],
        per_page=payload["per_page"],
        total_pages=payload["total_pages"],
        target_filter=target.strip(),
        action_filter=action.strip(),
    )


@router.post(
    "/change-password", response_model=None,
    responses={200: {"model": StatusOkResponse}},
)
@_rate_limiter.limit("5/minute;20/hour")
def change_password_route(
    request: Request,
    body: ChangePasswordRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Self-service password change. Authed via JWT — the user
    proves identity twice (current via password, ownership via
    bearer token). Returns either `{"status": "ok"}` on success
    or 422 with a field-level error message on validation
    failure (length / mismatch / bad current).
    """
    user_id = int(claims["sub"])
    user = db.query(User).filter_by(id=user_id).first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    errors = change_password(
        db, user,
        body.current_password,
        body.new_password,
        body.confirm_password,
    )
    if errors:
        # Surface the first field error as the FastAPI detail —
        # matches how the SPA currently consumes 422 messages.
        field, msg = next(iter(errors.items()))
        raise HTTPException(
            status_code=422, detail={"field": field, "message": msg},
        )
    # A changed password ends every OTHER session (the reason people
    # change it is often a device they no longer trust); the one that
    # made the change stays signed in.
    from api.Modules.Auth.Services.principal import revoke_refresh_tokens
    sid = claims.get("sid")
    revoke_refresh_tokens(
        db, user_id=user.id,
        keep_session_id=str(sid) if sid else None,
    )
    db.commit()
    return {"status": "ok"}


@router.post("/signup", response_model=SignupResponse, status_code=201)
@_rate_limiter.limit("5/hour;20/day")
def signup_route(
    request: Request,
    body: SignupRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> SignupResponse:
    """Self-service signup. Creates a (Store, admin User) pair
    and returns a JWT scoped to the new store, so the SPA can
    drop the user straight onto the dashboard.

    Mirrors the legacy /signup Flask form's contract:
      • email + store_name normalised (stripped, email lowered)
      • email collision returns 409
      • trial defaults: 7-day trial + 4-day grace

    Referral codes are honoured the same way the legacy /signup
    handler does it: a code that doesn't resolve is silently
    dropped (it's a nice-to-have, not a hard requirement). Stripe
    / TOTP set-up flows still belong on Flask.

    Honors the SIGNUP_CLOSED env var: when "1" we 503 every
    request before touching the DB, so an attacker hitting the
    API directly can't bypass the legacy /signup HTML guard.
    """
    import os
    SIGNUP_CLOSED = os.environ.get("SIGNUP_CLOSED", "0") == "1"
    if SIGNUP_CLOSED:
        raise HTTPException(
            status_code=503,
            detail="Signups are temporarily closed. "
                   "Existing customers can still sign in.",
        )
    email = (body.email or "").strip().lower()
    store_name = (body.store_name or "").strip()
    if "@" not in email or "." not in email:
        raise HTTPException(
            status_code=422,
            detail={"field": "email", "message": "Enter a valid email."},
        )
    referred_by_code_id: int | None = None
    ref_raw = (body.ref_code or "").strip().upper()
    if ref_raw:
        from api.Modules.Billing.Services import lookup_referral_code
        ref = lookup_referral_code(db, ref_raw)
        if ref is not None:
            referred_by_code_id = ref.id
    try:
        result = create_store_and_owner(
            db,
            store_name=store_name,
            email=email,
            password=body.password,
            phone=(body.phone or "").strip(),
            referred_by_code_id=referred_by_code_id,
            business_type=body.business_type,
        )
    except SignupConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"field": "email", "message": str(exc)},
        )
    db.commit()

    # Issue a refresh token first (mints the session_id), then the
    # access JWT (which embeds the session_id). Same flow the
    # password-login path uses via ``_to_login_response``.
    perms = permissions_for(
        result.owner.role, db,
        store_id=result.store.id, user_id=result.owner.id,
    )
    from api.Modules.Auth.Services.refresh import (
        DEFAULT_REFRESH_TOKEN_TTL_SECONDS, issue as _issue_refresh,
    )
    issued_rt = _issue_refresh(
        db, user_id=result.owner.id,
        user_agent=_client_user_agent(request),
        ip_address=_client_ip_address(request),
    )
    issuer = JWTIssuer(
        sub=result.owner.id,
        role=result.owner.role,
        store_id=result.store.id,
        permissions=perms,
        full_name=result.owner.full_name or "",
        username=result.owner.username,
        session_id=issued_rt.session_id,
    )
    token = issue_access_token(issuer)
    _set_access_token_cookie(response, token)
    db.commit()
    _set_refresh_token_cookie(
        response, issued_rt.jti,
        max_age_seconds=DEFAULT_REFRESH_TOKEN_TTL_SECONDS,
    )
    return SignupResponse(
        access_token=token,
        expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=result.owner.id,
        username=result.owner.username,
        full_name=result.owner.full_name or "",
        role=result.owner.role,
        store_id=result.store.id,
        permissions=perms,
    )


@router.post(
    "/signup/owner", response_model=OwnerSignupResponse, status_code=201,
)
@_rate_limiter.limit("5/hour;20/day")
def signup_owner_route(
    request: Request,
    body: OwnerSignupRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> OwnerSignupResponse:
    """Self-service signup for a multi-store owner. Creates a User
    with `role="owner"` and `store_id=None`. Owners then connect to
    individual stores via invite codes from /owner/locations.

    Mirrors the legacy /signup/owner Flask form's contract:
      • full_name, email normalised (stripped, email lowered)
      • email collision (any null-store user OR any per-store admin)
        returns 409 with the same friendly message
      • returns a JWT scoped to the owner so the SPA drops the user
        straight onto /owner/dashboard

    Honors the SIGNUP_CLOSED env var: when "1" we 503 every
    request so an attacker hitting the API directly can't bypass
    the legacy /signup/owner HTML guard.
    """
    import os
    SIGNUP_CLOSED = os.environ.get("SIGNUP_CLOSED", "0") == "1"
    if SIGNUP_CLOSED:
        raise HTTPException(
            status_code=503,
            detail="Signups are temporarily closed. "
                   "Existing customers can still sign in.",
        )
    email = (body.email or "").strip().lower()
    full_name = (body.full_name or "").strip()
    if "@" not in email or "." not in email:
        raise HTTPException(
            status_code=422,
            detail={"field": "email", "message": "Enter a valid email."},
        )
    try:
        result = create_owner(
            db, full_name=full_name, email=email, password=body.password,
        )
    except SignupConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"field": "email", "message": str(exc)},
        )
    db.commit()

    perms = permissions_for(
        result.owner.role, db,
        store_id=result.owner.store_id, user_id=result.owner.id,
    )
    from api.Modules.Auth.Services.refresh import (
        DEFAULT_REFRESH_TOKEN_TTL_SECONDS, issue as _issue_refresh,
    )
    issued_rt = _issue_refresh(
        db, user_id=result.owner.id,
        user_agent=_client_user_agent(request),
        ip_address=_client_ip_address(request),
    )
    issuer = JWTIssuer(
        sub=result.owner.id,
        role=result.owner.role,
        store_id=None,
        permissions=perms,
        full_name=result.owner.full_name or "",
        username=result.owner.username,
        session_id=issued_rt.session_id,
    )
    token = issue_access_token(issuer)
    _set_access_token_cookie(response, token)
    db.commit()
    _set_refresh_token_cookie(
        response, issued_rt.jti,
        max_age_seconds=DEFAULT_REFRESH_TOKEN_TTL_SECONDS,
    )
    return OwnerSignupResponse(
        access_token=token,
        expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=result.owner.id,
        username=result.owner.username,
        full_name=result.owner.full_name or "",
        role=result.owner.role,
        store_id=None,
        permissions=perms,
    )


@router.get("/referral/{code}", response_model=ReferralPreviewResponse)
@_rate_limiter.limit("60/minute")
def referral_preview_route(
    request: Request,
    code: str, db: Session = Depends(get_db),
) -> ReferralPreviewResponse:
    """Resolve a referral code so the SPA's /signup page can show
    the green '$X off your first paid month' banner. Returns 404
    when the code isn't recognised — matches the legacy Jinja
    behaviour where an unknown code silently dropped without a
    banner. The actual application-of-credit happens at signup
    time inside `create_store_and_owner`."""
    from api.Modules.Billing.Services import lookup_referral_code
    ref = lookup_referral_code(db, (code or "").strip().upper())
    if ref is None:
        raise HTTPException(status_code=404, detail="Referral code not found")
    return ReferralPreviewResponse(
        code=ref.code, reward_referee_cents=ref.reward_referee_cents,
    )


@router.post(
    "/forgot-password", response_model=None,
    responses={200: {"model": StatusOkResponse}},
)
@_rate_limiter.limit("5/minute;20/hour")
def forgot_password_route(
    request: Request,
    body: ForgotPasswordRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Issue a reset token for the user identified by `email`.

    Per the CLAUDE.md security invariant the response is always
    `{"status": "ok"}` regardless of whether the address matches
    a known user — attackers must not be able to enumerate
    registered emails via this endpoint. Inactive / superadmin /
    unknown emails silently no-op.

    The raw token is logged to the operator console only when
    SMTP isn't configured. Production setups deliver via SMTP
    and never log the URL — the SMTP send happens inline below.
    """
    issued = issue_password_reset_token(db, body.email)
    db.commit()
    if issued is not None:
        # Move the SMTP send off the request path so a slow / flaky
        # mailer doesn't block ``/forgot-password`` for the caller.
        # In sync mode (the default) ``enqueue`` is a direct call
        # so behavior is unchanged for tests + the default dev
        # loop. See ``api/Core/Jobs.py``.
        from api.Core.Jobs import enqueue
        enqueue(
            send_password_reset_email,
            issued.user.id,
            issued.raw_token,
        )
    return {"status": "ok"}


def send_password_reset_email(
    user_id: int, raw_token: str,
) -> None:
    """Send the password-reset email.

    Top-level (not closure-scoped) so RQ can pickle it for the
    background worker. Args are primitives — the worker opens its
    own ``SessionLocal`` to load the user, since the request
    handler's session is closed by the time the worker runs.

    Renders via ``render_email_template`` from the Notifications
    service.
    """
    import logging
    from api.Core.Database import SessionLocal
    from api.Modules.Notifications.Services.smtp import send_email
    from api.Modules.Notifications.Services.email_text import (
        email_language, email_t,
    )
    from api.Modules.Notifications.Services.templates import (
        render_email_template,
    )

    from api.Core.Urls import get_base_url
    base_url = get_base_url()
    reset_url = f"{base_url}/app/reset-password?token={raw_token}"
    with SessionLocal() as session:
        u = session.get(User, user_id)
        if u is None:
            logging.getLogger("dinerobook").warning(
                f"[password-reset] user id={user_id} disappeared "
                f"between enqueue and worker; skipping send."
            )
            return
        # The person's own language (English unless they picked
        # Spanish). The account is already known here, so this tells
        # the /forgot-password caller nothing (invariant 10).
        lang = email_language(u)
        body = email_t(lang, "reset.body", reset_url=reset_url)
        try:
            html = render_email_template(
                "emails/password_reset.html",
                lang=lang,
                preheader=email_t(lang, "reset.preheader"),
                name=u.full_name or "",
                reset_url=reset_url,
                year=utc_now().year,
                base_url=base_url,
            )
        except Exception:
            html = None
        to_addr = (u.email or u.username).strip()
        delivered = send_email(
            session, to_addr, email_t(lang, "reset.subject"),
            body, html=html,
        )
        if not delivered:
            logging.getLogger("dinerobook").warning(
                f"[password-reset] email send skipped for {u.username}; "
                f"reset URL: {reset_url}"
            )


@router.post(
    "/reset-password", response_model=None,
    responses={200: {"model": StatusOkResponse}},
)
@_rate_limiter.limit("5/minute;20/hour")
def reset_password_route(
    request: Request,
    body: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Consume a one-time reset token and set a new password.
    Same validation rules as change_password (length ≥ 8 +
    matching confirm)."""
    if body.new_password != body.confirm_password:
        raise HTTPException(
            status_code=422,
            detail={
                "field": "confirm_password",
                "message": "Passwords do not match.",
            },
        )
    token = verify_password_reset_token(db, body.token)
    if token is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "This reset link is invalid or has expired. "
                "Request a new one from the forgot-password page."
            ),
        )
    user = consume_password_reset_token(db, token, body.new_password)
    # Whoever held the old password is signed out everywhere: the
    # live-principal check refuses their access tokens at once.
    from api.Modules.Auth.Services.principal import revoke_refresh_tokens
    revoke_refresh_tokens(db, user_id=user.id)
    db.commit()
    return {"status": "ok"}


# ── Passkey management (list + register + delete) ───────────
#
# Passkeys are a registered factor on the user account today,
# not a login factor — the SPA settings page enrolls and lists
# them, but a passkey-LOGIN flow has not been built. See
# `api/Modules/Auth/INVARIANTS.md` :: "Passkey carve-out" for
# the forward invariant if/when that flow lands.
#
# The WebAuthn challenge bridges between begin + finish via a
# short-lived signed JWT (`purpose: passkey-register`) since
# FastAPI doesn't share Flask's `session` dict (Flask removed
# in PR #550).

@router.post(
    "/passkeys/register/begin", response_model=None,
    responses={200: {"model": PasskeyRegisterBeginResponse}},
)
def passkey_register_begin_route(
    request: Request,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Mint a WebAuthn registration challenge for the authed
    user. Returns the challenge-options JSON that the SPA passes
    to `navigator.credentials.create()`, plus a `register_token`
    the SPA echoes back on `/passkeys/register/finish` so the
    server can verify the credential against the same challenge.
    """
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers import bytes_to_base64url
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )
    from api.Modules.Auth.Services import (
        is_enrolled, issue_passkey_register_token, needs_totp,
        passkey_exclude_credentials, passkey_is_eligible,
        passkey_rp_id, passkey_rp_name,
    )

    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(status_code=401, detail="JWT missing sub claim")
    user = db.get(User, int(sub))
    if user is None or not passkey_is_eligible(user):
        raise HTTPException(
            status_code=403,
            detail="Passkeys aren't enabled for this account.",
        )
    # Mirrors legacy `_passkey_eligible`: superadmin must be 2FA-
    # enrolled before adding a passkey, since a passkey skips TOTP.
    if needs_totp(user) and not is_enrolled(user):
        raise HTTPException(
            status_code=403,
            detail="Enroll TOTP before adding a passkey.",
        )

    host = request.url.netloc
    options = generate_registration_options(
        rp_id=passkey_rp_id(host),
        rp_name=passkey_rp_name(),
        user_id=str(user.id).encode("utf-8"),
        user_name=user.username,
        user_display_name=user.full_name or user.username,
        exclude_credentials=passkey_exclude_credentials(db, user),
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    challenge_b64 = bytes_to_base64url(options.challenge)
    return {
        "options_json":   options_to_json(options),
        "register_token": issue_passkey_register_token(
            user.id, challenge_b64,
        ),
    }


@router.post(
    "/passkeys/register/finish", response_model=None,
    responses={200: {"model": PasskeyRegisterFinishResponse}},
)
def passkey_register_finish_route(
    body: dict[str, Any],
    request: Request,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """Verify the credential the browser produced + the still-valid
    register_token, then persist the new Passkey row. Returns the
    new passkey's metadata (matches the GET /passkeys row shape so
    the SPA can append it client-side without a refetch)."""
    import jwt as _jwt
    from api.Modules.Auth.Models import Passkey
    from webauthn import verify_registration_response
    from webauthn.helpers import base64url_to_bytes
    from api.Modules.Auth.Services import (
        decode_passkey_register_token,
        passkey_is_eligible, passkey_origin, passkey_rp_id,
    )

    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(status_code=401, detail="JWT missing sub claim")
    user = db.get(User, int(sub))
    if user is None or not passkey_is_eligible(user):
        raise HTTPException(
            status_code=403,
            detail="Passkeys aren't enabled for this account.",
        )

    register_token = (body or {}).get("register_token") or ""
    credential = (body or {}).get("credential")
    name = ((body or {}).get("name") or "").strip()[:120] or "Passkey"
    if not register_token or credential is None:
        raise HTTPException(status_code=400, detail="Missing register_token or credential.")
    try:
        reg_claims = decode_passkey_register_token(register_token)
    except _jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc) or "register_token invalid or expired",
        )
    # Belt + suspenders: token MUST belong to the authed user.
    if int(reg_claims.get("sub") or 0) != user.id:
        raise HTTPException(status_code=400, detail="register_token does not match this user.")

    host = request.url.netloc
    try:
        verification = verify_registration_response(
            credential=credential,
            expected_challenge=base64url_to_bytes(reg_claims["challenge"]),
            expected_origin=passkey_origin(request.url.scheme, host),
            expected_rp_id=passkey_rp_id(host),
            require_user_verification=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Passkey could not be verified ({type(exc).__name__}).",
        )

    p = Passkey(
        user_id=user.id,
        credential_id=verification.credential_id,
        public_key=verification.credential_public_key,
        sign_count=verification.sign_count,
        name=name,
        aaguid=str(verification.aaguid or ""),
    )
    db.add(p); db.commit(); db.refresh(p)
    return {
        "passkey": {
            "id":            p.id,
            "name":          p.name or "",
            "created_at":    p.created_at.isoformat() if p.created_at else "",
            "last_used_at":  p.last_used_at.isoformat() if p.last_used_at else "",
        }
    }


# ── Passkey management (list + delete) ──────────────────────
#
# A passkey-LOGIN flow has not been built — passkeys are a
# registered factor only. See `api/Modules/Auth/INVARIANTS.md`
# :: "Passkey carve-out" for the forward invariant if/when
# that flow lands. The list + delete routes here power the
# SPA settings page (`/app/settings/security`).


@router.get(
    "/passkeys", response_model=None,
    responses={200: {"model": PasskeyListResponse}},
)
def list_passkeys_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> dict[str, Any]:
    """List the authenticated user's registered passkeys.
    Returns only the metadata the SPA renders — never the raw
    credential_id or public_key (those stay server-side)."""
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(status_code=401, detail="JWT missing sub claim")
    from api.Modules.Auth.Models import Passkey
    rows = (
        db.query(Passkey)
          .filter(Passkey.user_id == int(sub))
          .order_by(Passkey.created_at.desc())
          .all()
    )
    return {
        "passkeys": [
            {
                "id":            p.id,
                "name":          p.name or "",
                "aaguid":        p.aaguid or "",
                "transports":    p.transports or "",
                "created_at":    p.created_at.isoformat() if p.created_at else "",
                "last_used_at":  p.last_used_at.isoformat() if p.last_used_at else "",
            }
            for p in rows
        ],
        "total": len(rows),
    }


@router.delete("/passkeys/{passkey_id}", status_code=204)
def delete_passkey_route(
    passkey_id: int,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> None:
    """Remove one of the authenticated user's passkeys. 404 if it
    doesn't belong to them — never confirms existence of a passkey
    the caller doesn't own."""
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(status_code=401, detail="JWT missing sub claim")
    from api.Modules.Auth.Models import Passkey
    p = (
        db.query(Passkey)
          .filter(
              Passkey.id == passkey_id,
              Passkey.user_id == int(sub),
          )
          .one_or_none()
    )
    if p is None:
        raise HTTPException(status_code=404, detail="Passkey not found")
    db.delete(p)
    db.commit()
    return None


# ── Active sessions / devices ───────────────────────────────


@router.get("/sessions", response_model=ActiveSessionsResponse)
def list_sessions_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> ActiveSessionsResponse:
    """Active sessions (one per refresh-token chain) for the
    caller. The current session is flagged with ``is_current``
    via the ``sid`` JWT claim — used by the SPA to render
    "This device" + suppress the revoke button on the row that
    would log the user out of the page they're on.
    """
    from api.Modules.Auth.Services.sessions import list_active_sessions
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=401, detail="JWT is missing the subject claim.",
        )
    rows = list_active_sessions(
        db,
        user_id=int(sub),
        current_session_id=claims.get("sid"),
    )
    return ActiveSessionsResponse(
        sessions=[
            ActiveSessionRow(
                session_id=r.session_id,
                user_agent=r.user_agent,
                ip_address=r.ip_address,
                started_at=r.started_at.isoformat(),
                last_used_at=r.last_used_at.isoformat(),
                expires_at=r.expires_at.isoformat(),
                is_current=r.is_current,
            )
            for r in rows
        ],
    )


@router.delete(
    "/sessions/others",
    response_model=SessionRevokeResponse,
)
def revoke_other_sessions_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SessionRevokeResponse:
    """Revoke every active session for the caller EXCEPT the one
    that signed this request. Useful when the user spots an
    unrecognised device on the panel and wants to nuke everything
    in one click without logging themselves out.

    Returns the count of refresh rows actually revoked (sum
    across every revoked chain — a long-lived session can hold
    several rotated rows).
    """
    from api.Modules.Auth.Services.sessions import (
        LEGACY_SESSION_ID, revoke_other_sessions as _revoke_others,
    )
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=401, detail="JWT is missing the subject claim.",
        )
    keep = claims.get("sid") or LEGACY_SESSION_ID
    n = _revoke_others(db, user_id=int(sub), keep_session_id=keep)
    db.commit()
    return SessionRevokeResponse(revoked=n)


@router.delete(
    "/sessions/{session_id}",
    response_model=SessionRevokeResponse,
)
def revoke_session_route(
    session_id: str,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SessionRevokeResponse:
    """Revoke a single session by its UUID. The user_id filter is
    the security boundary — a caller can only revoke their OWN
    sessions; cross-user requests return ``{revoked: 0}``.

    The caller may revoke their own current session (the SPA hides
    the button on the current row but the API allows it — useful
    for "kill this tab from another device").
    """
    from api.Modules.Auth.Services.sessions import (
        revoke_session as _revoke_one,
    )
    sub = claims.get("sub")
    if sub is None:
        raise HTTPException(
            status_code=401, detail="JWT is missing the subject claim.",
        )
    n = _revoke_one(db, user_id=int(sub), session_id=session_id)
    db.commit()
    return SessionRevokeResponse(revoked=n)


# ── Owner store switching (U-2, single-dashboard principle) ──
#
# An owner ENTERS a store and sees exactly the same store view as
# the users they create — /auth/switch-store derives a store-scoped
# admin token for the selected store, and the Switch Store modal
# just changes which store the one dashboard shows.
#
# Security contract (see Auth INVARIANTS.md): the derived token is
# minted ONLY from an already-full access token (get_principal
# refuses pending/purpose tokens) whose subject is an active owner
# linked to the target store. The `owner_id` claim marks the token
# as owner-context so the SPA keeps offering the switcher and this
# route accepts re-switching from it.


def _resolve_switching_owner(db: Session, claims: dict[str, Any]):
    """The active owner behind this principal, or 403. Accepts a
    base owner token (role=owner) or an owner-context store token
    (role=admin + owner_id claim from a prior switch)."""
    from api.Modules.Tenancy.Models import User
    if claims.get("role") == "owner":
        owner_id = int(claims["sub"])
    elif claims.get("owner_id") is not None:
        owner_id = int(claims["owner_id"])
    else:
        raise HTTPException(
            status_code=403, detail="Only owners can switch stores.",
        )
    owner = db.get(User, owner_id)
    if owner is None or owner.role != "owner" or not owner.is_active:
        raise HTTPException(
            status_code=403, detail="Only owners can switch stores.",
        )
    return owner


# Claims an impersonation token carries that a token derived from it
# must keep: who is really behind the session. Dropping them turned
# a look at an owner's store into an unattributed admin session.
_IMPERSONATION_CLAIMS = (
    "impersonated_by", "impersonator_name", "impersonator_role",
)


def _switch_store_carryover(
    claims: dict[str, Any],
) -> tuple[dict[str, Any], int]:
    """``(extra claims, ttl seconds)`` for a switch-store token.

    An ordinary owner session gets nothing extra and the default
    TTL. An impersonated one keeps the impersonation claims and
    never outlives the impersonation token it came from."""
    import time
    extra: dict[str, Any] = {}
    ttl = DEFAULT_ACCESS_TOKEN_TTL_SECONDS
    if claims.get("impersonated_by") is None:
        return extra, ttl
    for key in _IMPERSONATION_CLAIMS:
        if claims.get(key) is not None:
            extra[key] = claims[key]
    exp = claims.get("exp")
    if exp is not None:
        remaining = int(exp) - int(time.time())
        if remaining <= 0:
            raise HTTPException(
                status_code=401, detail="Session expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        ttl = min(ttl, remaining)
    return extra, ttl


def _owner_switchable_store_ids(db: Session, owner: Any) -> set[int]:
    """Umbrella links plus the owner's own home store."""
    from api.Modules.Owners.Services import owner_store_ids
    ids = set(owner_store_ids(db, owner))
    if owner.store_id is not None:
        ids.add(int(owner.store_id))
    return ids


@router.get("/my-stores", response_model=MyStoresResponse)
def my_stores_route(
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> MyStoresResponse:
    """The stores this owner can switch into — feeds the Switch
    Store modal (name + address search happens client-side).

    An accountant gets the stores their sign-in is linked to
    (``Services/linked_logins.py``), their current one included;
    one row means there is nothing to switch to."""
    from api.Modules.Tenancy.Models import Store
    if claims.get("role") == ACCOUNTANT_ROLE:
        return _accountant_my_stores(db, claims)
    member = _switching_member(db, claims)
    if member is not None:
        return _member_my_stores(db, claims, member)
    owner = _resolve_switching_owner(db, claims)
    ids = _owner_switchable_store_ids(db, owner)
    current = claims.get("store_id")
    stores = (
        db.query(Store)
          .filter(Store.id.in_(ids), Store.is_active.isnot(False))
          .order_by(Store.name)
          .all()
    ) if ids else []
    home_id = owner.store_id
    return MyStoresResponse(stores=[
        SwitchableStoreRow(
            store_id=s.id,
            name=s.name or "",
            slug=s.slug or "",
            address=s.address or "",
            is_current=(current is not None and int(current) == s.id),
            is_home=(home_id is not None and home_id == s.id),
        )
        for s in stores
    ])


@router.post(
    "/my-stores", response_model=SwitchableStoreRow, status_code=201,
)
@_rate_limiter.limit("10/hour")
def owner_add_store_route(
    request: Request,
    body: OwnerAddStoreRequest,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SwitchableStoreRow:
    """An existing owner adds a NEW store under their umbrella
    (U-5a — the Switch Store modal's "+" button). Creates the
    Store with the standard trial window + the StoreOwnerLink
    row; no User row — the owner enters via /auth/switch-store
    and builds that store's team from inside it. Accepts base
    owner tokens AND owner-context store tokens (same rule as
    switching)."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services import create_store_for_owner
    owner = _resolve_switching_owner(db, claims)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(
            status_code=422,
            detail={"field": "name", "message": "Store name is required."},
        )
    store = create_store_for_owner(
        db, owner,
        store_name=name,
        business_type=body.business_type,
        phone=(body.phone or "").strip(),
        address=(body.address or "").strip(),
    )
    audit_operator(
        db, claims,
        store_id=store.id,
        actor=owner,
        target_type="store",
        action="owner_add_store",
        target_id=str(store.id),
        summary=f"owner created store {store.name or store.id}",
    )
    db.commit()
    return SwitchableStoreRow(
        store_id=store.id,
        name=store.name or "",
        slug=store.slug or "",
        address=store.address or "",
        is_current=False,
        is_home=False,
    )


@router.post("/switch-store", response_model=SwitchStoreResponse)
@_rate_limiter.limit("30/minute")
def switch_store_route(
    request: Request,
    body: SwitchStoreRequest,
    response: Response,
    db: Session = Depends(get_db),
    claims: dict[str, Any] = Depends(get_principal),
) -> SwitchStoreResponse:
    """Enter one of the owner's stores: issue a store-scoped admin
    token so the owner gets the exact store view their team sees.

    An accountant switches to their own login at another store
    instead (``_accountant_switch_store``)."""
    from api.Core.Audit import audit_operator
    from api.Core.Permissions import permissions_for as _perms_for
    from api.Modules.Tenancy.Models import Store
    if claims.get("role") == ACCOUNTANT_ROLE:
        return _accountant_switch_store(db, claims, body.store_id, response)
    member = _switching_member(db, claims)
    if member is not None:
        return _member_switch_store(db, claims, member, body.store_id, response)
    owner = _resolve_switching_owner(db, claims)
    if body.store_id not in _owner_switchable_store_ids(db, owner):
        raise HTTPException(status_code=404, detail="Store not found")
    store = db.get(Store, body.store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if not store_is_active(store):
        raise HTTPException(status_code=403, detail=STORE_DISABLED_MESSAGE)

    from api.Modules.Staff.Services import limit_store_permissions
    issuer = JWTIssuer(
        sub=owner.id,
        role="admin",
        store_id=store.id,
        # An owner a staff user signed in as keeps the staff limit.
        permissions=limit_store_permissions(
            claims, _perms_for("admin", store_id=store.id),
        ),
        full_name=owner.full_name or "",
        username=owner.username or "",
        session_id=claims.get("sid"),
    )
    extra, ttl = _switch_store_carryover(claims)
    extra["owner_id"] = owner.id
    token = issue_access_token(issuer, ttl_seconds=ttl, extra=extra)
    _set_access_token_cookie(response, token)
    audit_operator(
        db, claims,
        store_id=store.id,
        actor=owner,
        target_type="store",
        action="owner_enter_store",
        target_id=str(store.id),
        summary=f"owner entered store {store.name or store.id}",
    )
    db.commit()
    return SwitchStoreResponse(
        access_token=token,
        store_id=store.id,
        store_name=store.name or "",
        role="admin",
        expires_in=ttl,
        user_id=owner.id,
        username=owner.username or "",
        full_name=owner.full_name or "",
        permissions=issuer.permissions,
        owner_id=owner.id,
    )


# ── Store members: one login, more than one store ──
#
# A store admin or employee may also work at further stores, with a
# role at each (``Services/members.py``, ``StoreMember``). Switching
# mints a token for the SAME user at the chosen store, with the role
# they hold there and their own permission overlay in that store's
# domain. The live principal re-checks the member row on every call.
# A refresh re-mints the person's own store; the SPA re-enters the
# store this device remembered, the same way an owner's view does.


def _switching_member(db: Session, claims: dict[str, Any]) -> Any:
    """The active store login behind a non-owner token that may move
    between its stores, or None (owners, accountants and platform
    logins have their own paths)."""
    from api.Modules.Auth.Services.members import can_be_member
    from api.Modules.Tenancy.Models import User
    if claims.get("role") == "owner" or claims.get("owner_id") is not None:
        return None
    sub = claims.get("sub")
    if sub is None:
        return None
    user = db.get(User, int(sub))
    return user if can_be_member(user) else None


def _member_my_stores(
    db: Session, claims: dict[str, Any], user: Any,
) -> MyStoresResponse:
    """The person's own store and every further store they are a
    member of; disabled stores left out. One row = nothing to
    switch to."""
    from api.Modules.Auth.Services.members import user_store_ids
    from api.Modules.Tenancy.Models import Store
    ids = user_store_ids(db, user)
    current = claims.get("store_id")
    stores = (
        db.query(Store)
          .filter(Store.id.in_(ids), Store.is_active.isnot(False))
          .order_by(Store.name)
          .all()
    ) if ids else []
    return MyStoresResponse(stores=[
        SwitchableStoreRow(
            store_id=s.id,
            name=s.name or "",
            slug=s.slug or "",
            address=s.address or "",
            is_current=(current is not None and int(current) == s.id),
            is_home=(s.id == user.store_id),
        )
        for s in stores
    ])


def _member_switch_store(
    db: Session, claims: dict[str, Any], user: Any, store_id: int,
    response: Response,
) -> SwitchStoreResponse:
    """Move this session to ``store_id``, the person's own store or
    one they are a member of. Anywhere else is the same opaque 404,
    so nothing is told about another store."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.members import role_at_store
    from api.Modules.Staff.Services import limit_store_permissions
    from api.Modules.Tenancy.Models import Store
    role = role_at_store(db, user, store_id)
    store = db.get(Store, store_id) if role else None
    if role is None or store is None:
        raise HTTPException(status_code=404, detail="Store not found")
    if not store_is_active(store):
        raise HTTPException(status_code=403, detail=STORE_DISABLED_MESSAGE)
    perms = limit_store_permissions(
        claims,
        permissions_for(role, db, store_id=store.id, user_id=user.id),
    )
    issuer = JWTIssuer(
        sub=user.id,
        role=role,
        store_id=store.id,
        permissions=perms,
        full_name=user.full_name or "",
        username=user.username or "",
        session_id=claims.get("sid"),
    )
    extra, ttl = _switch_store_carryover(claims)
    token = issue_access_token(issuer, ttl_seconds=ttl, extra=extra)
    _set_access_token_cookie(response, token)
    from_store = claims.get("store_id")
    audit_operator(
        db, claims,
        store_id=store.id,
        actor=user,
        target_type="store",
        action="member_switch_store",
        target_id=str(store.id),
        summary=(
            f"switched in from store {from_store}"
            if from_store is not None else "switched in"
        ),
    )
    db.commit()
    return SwitchStoreResponse(
        access_token=token,
        store_id=store.id,
        store_name=store.name or "",
        role=role,
        expires_in=ttl,
        user_id=user.id,
        username=user.username or "",
        full_name=user.full_name or "",
        permissions=perms,
        owner_id=None,
    )


# ── Accountant store switching (linked logins) ──
#
# An accountant has one login per store. Signing in links every
# other accountant login the same password opens to the browser
# session (``Services/linked_logins.py``). Switching moves the
# session onto the login at the chosen store: a token for THAT
# user row (its own role, store and fixed grants), and the refresh
# cookie of that row, so a silent refresh keeps the chosen store.
# Nothing is derived or widened; the person only ever holds a
# token for a login the store gave them.


def _accountant_my_stores(
    db: Session, claims: dict[str, Any],
) -> MyStoresResponse:
    from api.Modules.Auth.Services.linked_logins import linked_logins
    current = claims.get("store_id")
    return MyStoresResponse(stores=[
        SwitchableStoreRow(
            store_id=link.store.id,
            name=link.store.name or "",
            slug=link.store.slug or "",
            address=link.store.address or "",
            is_current=(current is not None and int(current) == link.store.id),
            is_home=False,
        )
        for link in linked_logins(db, claims)
    ])


def _accountant_switch_store(
    db: Session, claims: dict[str, Any], store_id: int, response: Response,
) -> SwitchStoreResponse:
    """Move this browser session onto the accountant's own login at
    ``store_id``. 404 when the sign-in is not linked to a live
    accountant login there (never linked, signed out there, the
    login was switched off or given another role, or the store was
    disabled): the same answer for each, so nothing is told about
    another store's people."""
    from api.Core.Audit import audit_operator
    from api.Modules.Auth.Services.linked_logins import linked_logins
    from api.Modules.Auth.Services.refresh import DEFAULT_REFRESH_TOKEN_TTL_SECONDS
    link = next(
        (l for l in linked_logins(db, claims) if l.store.id == store_id),
        None,
    )
    if link is None:
        raise HTTPException(status_code=404, detail="Store not found")
    user, store, row = link.user, link.store, link.refresh
    perms = permissions_for(
        user.role, db, store_id=user.store_id, user_id=user.id,
    )
    issuer = JWTIssuer(
        sub=user.id,
        role=user.role,
        store_id=user.store_id,
        permissions=perms,
        full_name=user.full_name or "",
        username=user.username or "",
        session_id=row.session_id,
    )
    token = issue_access_token(issuer)
    _set_access_token_cookie(response, token)
    remaining = int((row.expires_at - utc_now()).total_seconds())
    _set_refresh_token_cookie(
        response, row.jti,
        max_age_seconds=max(
            60, min(DEFAULT_REFRESH_TOKEN_TTL_SECONDS, remaining),
        ),
    )
    from_store = claims.get("store_id")
    audit_operator(
        db, claims,
        store_id=store.id,
        actor=user,
        target_type="store",
        action="accountant_switch_store",
        target_id=str(store.id),
        summary=(
            f"accountant switched in from store {from_store}"
            if from_store is not None else "accountant switched in"
        ),
    )
    db.commit()
    return SwitchStoreResponse(
        access_token=token,
        store_id=store.id,
        store_name=store.name or "",
        role=user.role,
        expires_in=DEFAULT_ACCESS_TOKEN_TTL_SECONDS,
        user_id=user.id,
        username=user.username or "",
        full_name=user.full_name or "",
        permissions=perms,
        owner_id=None,
        refresh_jti=row.jti,
    )
