"""The passkey ceremony answer the time clock's roster passkeys use
(a login's own passkeys went on 2026-12-09)."""
from pydantic import BaseModel, ConfigDict


class PasskeyRegisterBeginResponse(BaseModel):
    """Step one of a WebAuthn registration: the browser options (a
    JSON string for ``navigator.credentials.create()``) and the
    signed token the client echoes back on ``/register/finish``."""

    model_config = ConfigDict(extra="forbid")

    options_json: str
    register_token: str
