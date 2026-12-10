"""Auth — Services. Composes Repository SQL with the JWT issuer +
password-flow business logic. The Controller layer (PR 20+) wires
these to HTTP routes.
"""
from api.Modules.Auth.Services.jwt_issuer import (
    DEFAULT_PASSKEY_REGISTER_TTL_SECONDS,
    DEFAULT_PENDING_2FA_TTL_SECONDS,
    JWTIssuer,
    decode_access_token,
    decode_pending_2fa_token,
    issue_access_token,
    issue_pending_2fa_token,
)
from api.Modules.Auth.Services.login import (
    LoginPendingResult,
    LoginResult,
    TotpEnrollmentRequired,
    authenticate_password,
    authenticate_password_cross_store,
    confirm_recovery_codes_saved,
    finalize_2fa_with_recovery_code,
    finalize_2fa_with_remembered_browser,
    finalize_2fa_with_totp,
    finish_totp_enrollment,
    permissions_for,
    start_totp_enrollment,
    verify_password_cross_store,
)
from api.Modules.Auth.Services.password_change import (
    MIN_PASSWORD_LENGTH,
    admin_set_password,
    change_password,
)
from api.Modules.Auth.Services.notifications import (
    get_notifications_payload,
    trial_toggle_applies,
    update_notifications,
)
from api.Modules.Auth.Services.password_reset import (
    IssuedToken,
    consume_password_reset_token,
    hash_token,
    issue_password_reset_token,
    verify_password_reset_token,
)
from api.Modules.Auth.Services.principal import (
    has_permission,
    require_permission,
    resolve_store_scope,
    resolve_superadmin_user,
)
from api.Modules.Auth.Services.profile import (
    ProfileValidationError,
    get_profile_payload,
    update_profile,
)
from api.Modules.Auth.Services.push_subscriptions import (
    delete_push_subscription,
    push_status_payload,
    upsert_push_subscription,
)
from api.Modules.Auth.Services.signup import (
    DEFAULT_GRACE_DAYS,
    DEFAULT_TRIAL_DAYS,
    SignupConflictError,
    SignupResult,
    create_store_and_admin,
)
from api.Modules.Auth.Services.totp import (
    RECOVERY_CODES_PER_USER,
    TOTP_VALID_WINDOW,
    consume_recovery_code,
    format_recovery_code,
    generate_recovery_codes,
    hash_recovery_code,
    is_enrolled,
    needs_totp,
    verify_totp_token,
)

__all__ = [
    "DEFAULT_GRACE_DAYS",
    "DEFAULT_PASSKEY_REGISTER_TTL_SECONDS",
    "DEFAULT_TRIAL_DAYS",
    "IssuedToken",
    "DEFAULT_PENDING_2FA_TTL_SECONDS",
    "JWTIssuer",
    "LoginPendingResult",
    "LoginResult",
    "MIN_PASSWORD_LENGTH",
    "ProfileValidationError",
    "RECOVERY_CODES_PER_USER",
    "SignupConflictError",
    "SignupResult",
    "TOTP_VALID_WINDOW",
    "TotpEnrollmentRequired",
    "admin_set_password",
    "authenticate_password",
    "authenticate_password_cross_store",
    "change_password",
    "confirm_recovery_codes_saved",
    "consume_password_reset_token",
    "consume_recovery_code",
    "create_store_and_admin",
    "decode_access_token",
    "decode_pending_2fa_token",
    "delete_push_subscription",
    "finalize_2fa_with_recovery_code",
    "finalize_2fa_with_remembered_browser",
    "finalize_2fa_with_totp",
    "finish_totp_enrollment",
    "format_recovery_code",
    "generate_recovery_codes",
    "get_notifications_payload",
    "get_profile_payload",
    "push_status_payload",
    "upsert_push_subscription",
    "hash_recovery_code",
    "hash_token",
    "is_enrolled",
    "issue_access_token",
    "issue_password_reset_token",
    "issue_pending_2fa_token",
    "needs_totp",
    "start_totp_enrollment",
    "has_permission",
    "permissions_for",
    "require_permission",
    "resolve_store_scope",
    "resolve_superadmin_user",
    "trial_toggle_applies",
    "update_notifications",
    "update_profile",
    "verify_password_cross_store",
    "verify_password_reset_token",
    "verify_totp_token",
]
