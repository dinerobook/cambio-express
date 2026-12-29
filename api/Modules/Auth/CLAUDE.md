# Auth — read before editing

Loaded automatically when Claude reads a file in this module. The full
rules are in `INVARIANTS.md`, imported below. Auth changes get an
explicit review header in the PR description.

## Invariant detail (root CLAUDE.md 10, 13, 18)

**10. Password reset** — tokens are stored as `sha256(raw)` in
`PasswordResetToken.token_hash`, single-use, 1-hour expiry. The raw
token never hits the DB, and is logged only on the SMTP-fallback path
(the URL, never on success). `/forgot-password` always answers "Check
your email", whether or not the account exists. **Superadmin is
deliberately excluded** from the email flow — an attacker who owns the
superadmin mailbox would bypass 2FA. Superadmin recovery is
`python -m scripts.reset_superadmin` on the Render shell (`--reset-2fa`
also wipes TOTP when the recovery codes are lost).

**13. 2FA (TOTP) is mandatory for superadmin — unless they sign in with
a passkey (not built yet).** The sign-in routes are the only source of
truth:
- Password sign-in for a user `needs_totp(user)` is True for returns a
  **pending** token (`LoginPendingResult`, `purpose: "totp-pending"`),
  never an access token; the SPA goes on to enrol or enter a code.
- Only the 2FA finalize steps (`finalize_2fa_with_totp` /
  `finalize_2fa_with_recovery_code` /
  `finalize_2fa_with_remembered_browser` in `Services/login.py`) may
  turn a pending sign-in into full access. **No other code path may
  issue full access for a role `needs_totp` is True for.**
- **Remembered browser (owner, 2026-11-21).** Ticking "Remember this
  browser for 30 days" on the 2FA step stores a `TrustedBrowser` row
  (sha256 of a random secret) and puts the secret in the httpOnly,
  `SameSite=Strict` `db_trusted_browser` cookie (path `/api/v2/auth`).
  At the next sign-in on that browser, AFTER the password checked out,
  `finalize_2fa_with_remembered_browser` turns the pending token into
  full access without the code. Never without the password, never for
  someone who still has to enrol, only for the person it was
  remembered for, 30 days from the code (use does not extend it). The
  row's `stamp` fingerprints the password hash and 2FA secret, so a
  password change or a 2FA reset forgets every remembered browser.
  Signing out does not. `Services/remembered_browser.py`; tests:
  `tests/Modules/Auth/test_remembered_browser.py`.
- **Local computer only: `LOCAL_2FA_OFF=1` (owner, 2026-12-02).** On a
  developer's computer the superadmin signs in with the password
  alone (`local_2fa_off()` in `Services/totp.py`, checked in
  `_maybe_pending_2fa`). Any sign of a deployed server (`RENDER`, an
  `https://` `APP_BASE_URL`, `ENVIRONMENT` production / staging) makes
  it ignored and logged, so live always asks for the code. Never add
  it to `render.yaml`. Tests: `tests/Modules/Auth/test_local_2fa_off.py`.
- **Passkey carve-out (FORWARD INVARIANT — not yet implemented).**
  A login's own passkeys are gone (owner, 2026-12-09): Settings →
  Security let people register one, but no sign-in ever used it. The
  `auth_passkey` table stays (a person's own data export still lists
  what was registered before); the time clock's roster passkeys (`StoreEmployeePasskey`)
  are a different thing and stay. If a passkey login is built, it
  brings registration back with it, and when it
  lands, the passkey finish route may grant full access directly after
  verifying a WebAuthn assertion, even when `needs_totp(user)` is True:
  a passkey is phishing-resistant MFA (device-bound, user-presence-
  proven, RP-ID-bound). Full access requires a TOTP factor (typed now,
  or typed on this browser within the last 30 days and remembered) OR
  a verified passkey assertion; nothing else.
- Recovery codes: 10 per user, sha256-hashed, single-use
  (`RecoveryCode.used_at`), shown in plaintext exactly once.
- `User.totp_secret` is base32 plaintext in the DB — the DB is the trust
  boundary, same as `password_hash`.
- `Passkey` rows hold `(user_id, credential_id, public_key, sign_count,
  aaguid, name)`; `credential_id` is unique and the login lookup key;
  `sign_count` must be equal-or-greater (a reset means a cloned
  authenticator).
- To extend 2FA to other roles, change `_TOTP_REQUIRED_ROLES` behind
  the single `needs_totp()` predicate; never scatter role checks through
  the sign-in routes.

**18. The rank rule and the live principal.** Every route that changes
another person's role, password, active flag, custom access or saved
role goes through `api/Core/Permissions/ranks.py` (manage at or below
your own rank, assign roles at or below it, never grant what you don't
hold). A matrix body is validated in full before the first Casbin
write. `get_principal` checks the user row and the session's refresh
rows on every request, so revoking sessions, demoting, deactivating or
resetting a password signs the person out on their next call. Don't add
a user-editing route that skips the rank helpers, and don't make
`get_principal` DB-free. Every matrix route is typed by and runs through
`api/Core/Permissions/matrix_update.py` on the request's own session
(body shape 422, non-editable role 403, nothing written before the audit
row commits); sessions end only through `revoke_refresh_tokens`. Don't
write a fourth copy of that loop, and never touch
`RefreshToken.revoked_at` inline.

Casbin: one enforcer per web worker; permission writers go through the
one transactional writer (`_replace_subject_rows`) and never call
`save_policy()` or the enforcer's row-by-row API; readers reload every
`PERMISSIONS_RELOAD_SECONDS` (2 s); faults fail closed once a policy has
loaded. Never query the Casbin tables directly — use the
`api.Core.Permissions` API.

@INVARIANTS.md
