"""Password-change Service: a person changes their own password and
must prove the current one. An admin's reset of somebody's password is
part of the login's edit (`Admin/Services/users.py`).
"""
from sqlalchemy.orm import Session

from api.Modules.Auth.Models import User


MIN_PASSWORD_LENGTH = 8


def _validate_new_password(
    new_pw: str, confirm_pw: str,
) -> dict[str, str]:
    """The new password and its confirmation. Returns an
    `{field: message}` dict (empty on success) so callers can
    surface inline form errors without translating exceptions."""
    if len(new_pw or "") < MIN_PASSWORD_LENGTH:
        return {
            "new_password": f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
        }
    if new_pw != confirm_pw:
        return {"confirm_password": "Passwords do not match."}
    return {}


def change_password(
    db: Session, user: User,
    current_pw: str, new_pw: str, confirm_pw: str,
) -> dict[str, str]:
    """Self-service password change. Validates the current password,
    then applies the new one. Returns `{}` on success or
    `{field: message}` on failure.

    Caller commits — we just mutate the User row.
    """
    if not user.check_password(current_pw or ""):
        return {"current_password": "Current password is incorrect."}
    errors = _validate_new_password(new_pw, confirm_pw)
    if errors:
        return errors
    user.set_password(new_pw)
    db.flush()
    return {}
