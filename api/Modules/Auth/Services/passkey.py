"""WebAuthn / passkey configuration helpers.

Per CLAUDE.md invariant #13, passkeys are phishing-resistant MFA
that satisfies the same security goal as TOTP. Three small helpers
own the configuration the time clock's passkeys use (a login's own
passkeys went on 2026-12-09: no sign-in ever used them):

  - rp_id(host)              — Relying Party ID, what the
                                 authenticator binds the credential
                                 to. **Changing this invalidates
                                 every existing passkey.**
  - rp_name()                — Display name shown by the OS picker.
  - origin(scheme, host)     — Expected `Origin` header for
                                 verification.

The HTTP-facing wrappers in app.py (which build `host` /
`scheme` from `flask.request`) keep their existing names with
leading underscores so call sites in the passkey routes don't
move during the migration window.
"""
import os
from typing import Any



# Brand label shown to the user during the OS-level passkey
# picker. Centralized here so we don't drift between
# registration + authentication response shapes.
RP_NAME = "DineroBook"


def rp_id(host: str) -> str:
    """Resolve the effective Relying Party ID.

    Prefer an explicit `WEBAUTHN_RP_ID` env var (prod sets this
    to `dinerobook.com`); otherwise strip the port off `host`
    so `localhost:5000` → `localhost`.

    **Critical:** every existing passkey is bound to whatever
    rpId was active at registration time. Changing this string
    invalidates every credential — we'd be issuing fresh
    enrollment prompts to all users.
    """
    explicit = os.environ.get("WEBAUTHN_RP_ID", "").strip()
    if explicit:
        return explicit
    return host.split(":", 1)[0]


def rp_name() -> str:
    """Display name shown by the OS picker. Stable across env."""
    return RP_NAME


def origin(scheme: str, host: str) -> str:
    """Build the expected `Origin` header for WebAuthn verification.

    The browser signs this alongside the challenge; a mismatch
    means the request came from a different tab/frame and the
    assertion is rejected.
    """
    return f"{scheme}://{host}"
