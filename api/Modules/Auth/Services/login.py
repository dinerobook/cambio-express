"""Password-flow login Service.

Authenticates `(store_id, username, password)` against the DB and
returns either a `LoginResult` carrying a full JWT (no 2FA needed)
or a `LoginPendingResult` carrying a short-lived "pending" token
(2FA must be cleared via `/auth/login/totp` or
`/auth/login/recovery` before the caller gets a real access token).

Per the ADR JWT-claims model, the full permission set is embedded
as a claim at issue time so subsequent requests don't have to
re-fetch on every hit.

What this Service deliberately does NOT do (yet):
- Passkey verification (separate PR — needs WebAuthn challenge plumbing).
- Refresh tokens / rotation (follow-up PR after the Controller lands).
- Audit logging — the legacy login route handles that today; we'll
  port it once the Controller wraps the Service.
"""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from api.Modules.Auth.Models import User
from api.Modules.Auth.Repositories import (
    find_user_by_username,
    find_user_by_username_in_store,
)
from api.Modules.Auth.Services.jwt_issuer import (
    JWTIssuer,
    issue_access_token,
    issue_pending_2fa_token,
)
from api.Modules.Auth.Services.totp import (
    is_enrolled,
    local_2fa_off,
    needs_totp,
)
from typing import Any
from api.Core.Clock import utc_now
from api.Modules.Auth.Services.desk_login import (
    DeskApp,
    desk_logins,
    desk_store,
)


def permissions_for(
    role: str, db: "Session | None" = None,
    store_id: "int | None" = None,
    user_id: "int | None" = None,
) -> list[str]:
    """Permission claim list for a principal. Delegates to Casbin.
    ``user_id`` applies the per-user overlay (R-1) so restricted
    users' tokens carry only their effective perms. The ``db``
    param is accepted for backward compat but unused."""
    from api.Core.Permissions import permissions_for as _casbin_perms
    return _casbin_perms(role, store_id=store_id, user_id=user_id)


@dataclass
class LoginResult:
    """Successful-login payload. The `access_token` is the JWT the
    Controller hands back to the client; everything else is summary
    info the React frontend uses to render the user chrome without
    a separate /me roundtrip on first paint."""
    access_token: str
    user_id: int
    role: str
    store_id: int | None
    username: str
    full_name: str
    permissions: list[str]


@dataclass
class LoginPendingResult:
    """Returned in place of a `LoginResult` when password auth
    succeeds but the user must clear a second factor before getting
    a real access token. Carries a short-lived JWT (5min, purpose=
    "totp-pending") that the SPA exchanges via `/auth/login/totp`,
    `/auth/login/recovery`, or — when `enroll_required=True` — the
    `/auth/login/totp/enroll/*` set."""
    pending_token: str
    user_id: int
    has_recovery_codes: bool
    enroll_required: bool = False


class AuthenticationError(Exception):
    """Raised when credentials are invalid OR the user is disabled.
    Same exception type for both cases so the Controller can return
    the same opaque "Invalid username or password" 401 — never leak
    "user exists but is disabled" via the response shape."""


class StoreDisabledError(AuthenticationError):
    """Raised AFTER the password (or second factor) checked out, when
    the person's store has been disabled by the superadmin. Unlike
    the opaque failure above it carries a clear message — the caller
    already proved they hold the credentials, so there is nothing to
    enumerate. Controllers answer it with 403 (not 401, which the
    SPA treats as "try a silent refresh")."""

    def __init__(self) -> None:
        from api.Modules.Auth.Services.store_access import (
            STORE_DISABLED_MESSAGE,
        )
        super().__init__(STORE_DISABLED_MESSAGE)


def _require_store_open(db: Session, user: User) -> None:
    """Refuse a store-scoped login whose store is disabled. The
    superadmin passes (see ``store_access``)."""
    from api.Modules.Auth.Services.store_access import (
        user_locked_out_by_store,
    )
    if user_locked_out_by_store(db, user):
        raise StoreDisabledError()


class TotpEnrollmentRequired(Exception):
    """Raised when password auth succeeds but the user must enroll
    a TOTP factor before logging in (e.g. fresh superadmin). The
    SPA can't drive the QR-code enrollment flow yet; we tell the
    user to complete enrollment via the legacy site."""


class AmbiguousLoginError(Exception):
    """Raised when one username + password authenticates at more
    than one store, so the sign-in page can't tell which account
    the person meant.

    Usernames are unique per store, not globally, so this is a
    legitimate (if uncommon) state: the same person set up with
    the same credentials at two locations. The caller re-submits
    to `/auth/login` with an explicit `store_id`.

    Carries only the stores whose password check PASSED, so the
    response can't be used to probe which stores a username exists
    at — you have to already hold working credentials to see the
    list.
    """

    def __init__(self, choices: list[dict[str, Any]]) -> None:
        super().__init__("Choose which store to sign in to")
        self.choices = choices


def _issue_full_login(
    user: User, db: Session, app: DeskApp | None = None,
) -> LoginResult:
    _require_store_open(db, user)
    # The own store, or an open store the person is a member of when
    # their own store is disabled (``members.sign_in_store``). On
    # Check Desk, a store with check cashing (``desk_login``).
    from api.Modules.Auth.Services.members import sign_in_store
    store_id, role = (
        sign_in_store(db, user) if app is None else desk_store(db, user)
    )
    perms = permissions_for(
        role, db, store_id=store_id, user_id=user.id,
    )
    issuer = JWTIssuer(
        sub=user.id,
        role=role,
        store_id=store_id,
        permissions=perms,
        full_name=user.full_name or "",
        username=user.username,
    )
    token = issue_access_token(issuer)
    return LoginResult(
        access_token=token,
        user_id=user.id,
        role=role,
        store_id=store_id,
        username=user.username,
        full_name=user.full_name or "",
        permissions=perms,
    )


def _maybe_pending_2fa(db: Session, user: User) -> LoginPendingResult | None:
    """If `user` is in a TOTP-required role, gate the login behind
    the 2FA hop. Returns a pending result, or None if no 2FA hop is
    needed (caller mints a full access token): the role needs no 2FA,
    or `local_2fa_off()` (a developer's computer, never live).

    Two pending shapes:
    - `enroll_required=False` (already enrolled) — SPA goes to
      /app/login/2fa to enter a code or recovery code.
    - `enroll_required=True` (role requires TOTP, no secret yet) —
      SPA goes to /app/login/2fa/enroll to mint a secret + scan QR.
    """
    if not needs_totp(user):
        return None
    if local_2fa_off():
        # Local computer only (`LOCAL_2FA_OFF=1`, never on a deployed
        # server): the password alone signs the superadmin in.
        return None
    _require_store_open(db, user)
    from api.Modules.Auth.Models import RecoveryCode
    if not is_enrolled(user):
        return LoginPendingResult(
            pending_token=issue_pending_2fa_token(user.id, enroll=True),
            user_id=user.id,
            has_recovery_codes=False,
            enroll_required=True,
        )
    has_recovery = (
        db.query(RecoveryCode)
          .filter_by(user_id=user.id, used_at=None)
          .first()
        is not None
    )
    return LoginPendingResult(
        pending_token=issue_pending_2fa_token(user.id),
        user_id=user.id,
        has_recovery_codes=has_recovery,
    )


def authenticate_password(
    db: Session, *, store_id: int | None, username: str, password: str,
    app: DeskApp | None = None,
) -> LoginResult | LoginPendingResult:
    """Verify `(store_id, username, password)`. Returns either:
      - `LoginResult` carrying a full access token (no 2FA needed), OR
      - `LoginPendingResult` carrying a 2FA-pending token (the caller
        must clear the second factor via `/auth/login/totp` or
        `/auth/login/recovery` to upgrade).

    Raises `AuthenticationError` on bad credentials / disabled user,
    or `TotpEnrollmentRequired` if the role requires TOTP but the
    user hasn't enrolled yet.

    `store_id=None` is the superadmin scope (`User.store_id IS NULL`).

    `app="check_desk"` is the Check Desk Windows app: only someone
    with check cashing gets in (`CheckDeskRefused`, `desk_login`).
    """
    user = find_user_by_username_in_store(db, store_id, username)
    if user is None and store_id is not None:
        # The store picker sends on what the person typed, which may be
        # the email or phone beside an old username. Two people who share
        # it, password and all, are not guessed between.
        found = _authenticating_users(db, username, password, store_id)
        user = found[0] if len(found) == 1 else None
    if user is None or not user.check_password(password):
        raise AuthenticationError("Invalid username or password")
    if not user.is_active:
        raise AuthenticationError("Invalid username or password")
    if app is not None:
        _require_store_open(db, user)
        desk_logins(db, [user])

    pending = _maybe_pending_2fa(db, user)
    if pending is not None:
        return pending
    return _issue_full_login(user, db, app)


def _store_name(db: Session, store_id: int | None) -> str:
    """Display name for a store-picker choice. Empty for the
    superadmin (who has no store)."""
    if store_id is None:
        return ""
    from api.Modules.Tenancy.Models import Store
    store = db.get(Store, store_id)
    return (store.name or "") if store is not None else ""


def _authenticating_users(
    db: Session, username: str, password: str, store_id: int | None = None,
) -> list[User]:
    """Every active user whose `username` + `password` both check
    out, across all stores (or at `store_id` alone).

    Usually 0 (bad credentials) or 1. More than one means the same
    person is set up identically at several stores — the caller
    disambiguates rather than guessing.

    Every candidate is verified, with no early exit, so the work
    done doesn't depend on which row happens to match first.
    """
    from api.Modules.Auth.Repositories import find_active_users_by_identifier
    if not username or not password:
        return []
    return [
        u for u in find_active_users_by_identifier(
            db, username, store_id=store_id,
        )
        if u.check_password(password)
    ]


def authenticate_password_cross_store(
    db: Session, *, username: str, password: str,
    app: DeskApp | None = None,
) -> LoginResult | LoginPendingResult:
    """Cross-store JWT login for the SPA. Same shape as
    `authenticate_password` but does NOT require `store_id` — the
    user's home store is looked up by username across all stores
    (first match wins, like the legacy `/login` POST).

    Returns either a full `LoginResult` or a `LoginPendingResult`
    (when the user's role requires 2FA — see `authenticate_password`).

    Raises `AuthenticationError` on bad credentials / disabled
    user, `TotpEnrollmentRequired` if 2FA is required but
    enrollment is incomplete, or `AmbiguousLoginError` when the
    credentials are valid at more than one store. With
    `app="check_desk"` only the logins with check cashing count;
    `CheckDeskRefused` when there is none (`desk_login`).

    **Every role signs in here, employees included.** This used to
    reject `role == "employee"` with "Please use your store's
    sign-in page", carried over from the Flask era when cashiers
    had their own slug-scoped login. Since the SPA unified on one
    sign-in page that rejection had no page to send them to, so a
    newly created employee login simply could not be used.

    The rejection was also papering over a real defect. Usernames
    are unique per store, not globally, and the old lookup took
    the FIRST row matching the username — so once two stores each
    had an "amber", the second one could never sign in: the lookup
    found the other store's row and her password failed against
    it, forever, with an opaque "invalid username or password".
    Admins mostly escaped it by using email addresses; employees,
    who get short names, would have hit it constantly. So we check
    the password against every candidate and let it pick the row.
    """
    from api.Modules.Auth.Services.store_access import (
        user_locked_out_by_store,
    )
    authenticated = _authenticating_users(db, username, password)
    if not authenticated:
        raise AuthenticationError("Invalid username or password")
    # A disabled store's account drops out of the choice; only when
    # every matching account is locked out does the person hear why.
    candidates = [
        u for u in authenticated if not user_locked_out_by_store(db, u)
    ]
    if not candidates:
        raise StoreDisabledError()
    if app is not None:
        candidates = desk_logins(db, candidates)
    if len(candidates) > 1:
        raise AmbiguousLoginError([
            {
                "store_id": u.store_id,
                "store_name": _store_name(
                    db, u.store_id if app is None else desk_store(db, u)[0],
                ),
                "role": u.role or "",
            }
            for u in candidates
        ])
    user = candidates[0]

    pending = _maybe_pending_2fa(db, user)
    if pending is not None:
        return pending
    return _issue_full_login(user, db, app)


def finalize_2fa_with_totp(
    db: Session, *, pending_token: str, code: str,
) -> LoginResult:
    """Exchange a 2FA-pending token + TOTP code for a full access
    token. Raises `AuthenticationError` on a bad / expired pending
    token, a missing user, or an invalid code.

    Caller is responsible for committing — TOTP verify is a pure
    read so we don't strictly need a commit, but the symmetric
    `finalize_2fa_with_recovery_code` (below) needs one to mark
    the recovery code consumed, and exposing both helpers with
    the same call shape keeps the Controller path simple.
    """
    from api.Modules.Auth.Services.totp import verify_totp_token

    user = _user_for_pending(db, pending_token)
    if not verify_totp_token(user, code):
        raise AuthenticationError("Invalid verification code")
    return _issue_full_login(user, db)


def finalize_2fa_with_remembered_browser(
    db: Session, *, pending_token: str, browser_secret: str | None,
) -> LoginResult | None:
    """Exchange a 2FA-pending token for full access when THIS browser
    was remembered on the 2FA step (``Services/remembered_browser.py``,
    owner 2026-11-21). The pending token proves the password; the
    browser's secret stands in for the code. ``None`` when the browser
    is not (or no longer) remembered: the caller answers with the
    pending sign-in as usual.

    Only for an ENROLLED person: a pending token minted for enrolment
    (``enroll`` claim) never skips the code."""
    import jwt as _jwt
    from api.Modules.Auth.Services.jwt_issuer import decode_pending_2fa_token
    from api.Modules.Auth.Services.remembered_browser import recognised

    if not browser_secret:
        return None
    try:
        claims = decode_pending_2fa_token(pending_token)
    except _jwt.InvalidTokenError:
        return None
    if claims.get("enroll") is True:
        return None
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active or not is_enrolled(user):
        return None
    if not recognised(db, user, browser_secret):
        return None
    return _issue_full_login(user, db)


def _user_for_pending(db: Session, pending_token: str) -> User:
    """Resolve a pending-2FA token to its User. Raises
    `AuthenticationError` on bad/expired tokens or missing/disabled
    users. Used by both the verify path (TOTP / recovery) and the
    enrollment path so token semantics stay consistent."""
    import jwt as _jwt
    from api.Modules.Auth.Services.jwt_issuer import decode_pending_2fa_token

    try:
        claims = decode_pending_2fa_token(pending_token)
    except _jwt.InvalidTokenError as exc:
        raise AuthenticationError(str(exc) or "Invalid pending token")
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError("Invalid or expired pending session")
    return user


def _user_for_enrollment(db: Session, pending_token: str) -> User:
    """Resolve a pending token that may drive TOTP ENROLLMENT.

    The token must have been minted for a user who was NOT enrolled
    at password time (``enroll`` claim), so a pending token from the
    normal 2FA hop of an enrolled superadmin can never read the
    existing secret, mint fresh recovery codes, or swap itself for
    an access token through ``/enroll/confirm`` without a code.
    Every refusal carries the same opaque message."""
    import jwt as _jwt
    from api.Modules.Auth.Services.jwt_issuer import decode_pending_2fa_token

    try:
        claims = decode_pending_2fa_token(pending_token)
    except _jwt.InvalidTokenError:
        raise AuthenticationError(_PENDING_SESSION_ERROR)
    if claims.get("enroll") is not True:
        raise AuthenticationError(_PENDING_SESSION_ERROR)
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise AuthenticationError(_PENDING_SESSION_ERROR)
    return user


_PENDING_SESSION_ERROR = "Invalid or expired pending session"


def start_totp_enrollment(
    db: Session, *, pending_token: str,
) -> dict[str, Any]:
    """Mint a TOTP secret for `user` (if none pending) and return the
    payload the SPA renders on its enrollment page: QR SVG, raw
    secret, secret split into 4-char chunks, username, issuer.

    Refreshes reuse the pending secret so a user who already scanned
    the QR doesn't have to start over. Concurrent first calls (a
    double click, React StrictMode running the effect twice) all get
    the same secret: the mint only writes while the column is still
    NULL, and the payload is built from what is stored. Caller
    commits.
    """
    import io
    import pyotp
    import qrcode
    import qrcode.image.svg
    from sqlalchemy import update
    from api.Modules.Auth.Services.totp import is_enrolled, needs_totp

    user = _user_for_enrollment(db, pending_token)
    if not needs_totp(user):
        raise AuthenticationError("This account doesn't use 2FA")
    if is_enrolled(user):
        # Never hand out a live secret: that IS the second factor.
        raise AuthenticationError(_PENDING_SESSION_ERROR)
    if not user.totp_secret:
        # First writer wins. A plain ORM assignment would overwrite a
        # secret another request stored after we read NULL, so the QR
        # that request showed would stop matching the stored secret.
        db.execute(
            update(User)
            .where(User.id == user.id, User.totp_secret.is_(None))
            .values(totp_secret=pyotp.random_base32())
            .execution_options(synchronize_session=False),
        )
        db.refresh(user, ["totp_secret", "totp_enrolled_at"])
        if is_enrolled(user):
            # The other request finished enrolling meanwhile.
            raise AuthenticationError(_PENDING_SESSION_ERROR)
    issuer = "DineroBook"
    uri = pyotp.totp.TOTP(user.totp_secret).provisioning_uri(
        name=user.username, issuer_name=issuer,
    )
    img = qrcode.make(
        uri, image_factory=qrcode.image.svg.SvgPathImage,
        box_size=8, border=2,
    )
    buf = io.BytesIO()
    img.save(buf)
    qr_svg = buf.getvalue().decode("utf-8")
    chunks = " ".join(
        user.totp_secret[i:i + 4]
        for i in range(0, len(user.totp_secret), 4)
    )
    return {
        "qr_svg": qr_svg, "secret": user.totp_secret,
        "secret_chunks": chunks, "username": user.username,
        "issuer": issuer,
    }


def finish_totp_enrollment(
    db: Session, *, pending_token: str, code: str,
) -> list[str]:
    """Verify the user's first 6-digit code, mark enrollment
    complete (`totp_enrolled_at`), generate one-shot recovery codes
    and return them in plaintext. The caller MUST hold the codes
    in component state — they are not retrievable later. Raises
    `AuthenticationError` on bad/expired tokens or invalid codes.
    Caller commits.
    """
    from api.Modules.Auth.Services.totp import (
        generate_recovery_codes, is_enrolled, verify_totp_token,
    )

    user = _user_for_enrollment(db, pending_token)
    if is_enrolled(user):
        # Re-enrolling would wipe the printed recovery codes.
        raise AuthenticationError(_PENDING_SESSION_ERROR)
    if not user.totp_secret:
        raise AuthenticationError(
            "Enrollment hasn't started — call /enroll/start first.",
        )
    if not verify_totp_token(user, code):
        raise AuthenticationError("Invalid verification code")
    user.totp_enrolled_at = utc_now()
    return generate_recovery_codes(db, user)


def confirm_recovery_codes_saved(
    db: Session, *, pending_token: str,
) -> LoginResult:
    """Finalise the post-enrollment login. The user has confirmed
    they saved their recovery codes; we exchange the still-valid
    pending token for a real access token. Raises
    `AuthenticationError` on a bad/expired pending token, or when
    the user hasn't actually completed enrollment yet.

    Only a token minted for this enrollment (``enroll`` claim — the
    user was unenrolled at password time) is accepted, so the
    pending token of an already-enrolled user cannot skip the code.
    """
    from api.Modules.Auth.Services.totp import is_enrolled

    user = _user_for_enrollment(db, pending_token)
    if not is_enrolled(user):
        raise AuthenticationError(
            "Enrollment is not complete — verify a code first.",
        )
    return _issue_full_login(user, db)


def finalize_2fa_with_recovery_code(
    db: Session, *, pending_token: str, code: str,
) -> LoginResult:
    """Exchange a 2FA-pending token + single-use recovery code for
    a full access token. Marks the recovery code consumed.
    Raises `AuthenticationError` on a bad / expired pending token,
    a missing user, or an unrecognized recovery code.

    Caller commits — the recovery code's `used_at` flush isn't
    durable until the session commits.
    """
    from api.Modules.Auth.Services.totp import consume_recovery_code

    user = _user_for_pending(db, pending_token)
    if not consume_recovery_code(db, user, code):
        raise AuthenticationError("Invalid recovery code")
    return _issue_full_login(user, db)


def verify_password_cross_store(
    db: Session, username: str, password: str,
) -> User | None:
    """Cross-store credential check used by the bare ``/login``
    page (which doesn't know which store the user belongs to — it
    picks the first matching username). Returns the User row when
    creds + is_active pass; ``None`` otherwise.

    Distinct from `authenticate_password`:
    - takes only username + password (no store_id)
    - returns the SQLAlchemy User row (Flask needs it for the TOTP
      routing logic + session establishment), not a JWT-bearing
      LoginResult
    - returns None on failure instead of raising — Flask renders an
      inline error string, doesn't translate to HTTP

    This is a transitional helper. Once the Auth Flask flip
    completes (Flask login HTML → React login form → /api/v2/auth/login),
    this can be deleted; the React app will use the JWT-emitting
    `authenticate_password` directly.
    """
    if not username or not password:
        return None
    user = find_user_by_username(db, username)
    if user is None or not user.is_active:
        return None
    if not user.check_password(password):
        return None
    return user
