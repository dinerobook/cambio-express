"""One set of fields for every new login, wherever it is made.

The owner (2026-12-06): "users jo ban rae Kahi per bhi sub ki form
field same rakho AUR address ko option rakhna. email toh lazmi required
ho." A store Admin adding a user, the superadmin adding a staff login
or a new store's first Admin, and a public sign-up all ask the same
five fields and check them here:

* full name — required;
* email — required, a real address, and not used by any other login
  (it is what the person signs in with and where a password reset
  goes; one person, one login, owner 2026-12-04);
* phone — optional; when given it must look like a phone number (a
  store login can also sign in with it);
* address — optional, the US parts (line 1, line 2, city, state,
  ZIP; ``api/Core/Address.py``), each checked when given;
* password — required, at least 8 characters (the request models
  enforce the length; ``NEW_LOGIN_MIN_PASSWORD``).

A refusal names the field (``NewLoginError.field``) so the form can
show it under that box. Pinned by
``tests/Modules/Auth/test_new_login_fields.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from api.Core.Address import AddressError, UsAddress, clean_address

NEW_LOGIN_MIN_PASSWORD = 8


class NewLoginError(ValueError):
    """A new login's field was refused: ``field`` and the sentence."""

    def __init__(self, status: int, field: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.field = field
        self.message = message


@dataclass(frozen=True)
class NewLogin:
    full_name: str
    email: str
    phone: str
    addr: UsAddress = field(default_factory=UsAddress)


def email_in_use(db: Any, email: str) -> bool:
    """Is ``email`` already a login's email or sign-in name?"""
    from sqlalchemy import func, or_
    from api.Modules.Tenancy.Models import User
    clean = (email or "").strip().lower()
    if not clean:
        return False
    return db.query(User.id).filter(
        User.deleted_at.is_(None),
        or_(func.lower(User.email) == clean,
            func.lower(User.username) == clean),
    ).first() is not None


def clean_new_login(
    db: Any, *, full_name: str | None, email: str | None,
    phone: str | None = "", address: str | None = "",
    address_line2: str | None = "", city: str | None = "",
    state: str | None = "", zip_code: str | None = "",
) -> NewLogin:
    """The five fields' rules (password aside). Raises
    ``NewLoginError`` naming the first field that is wrong."""
    from api.Modules.Auth.Services.identity import (
        is_email, normalize_email, normalize_phone,
    )
    name = (full_name or "").strip()
    if not name:
        raise NewLoginError(422, "full_name", "Enter the person's full name.")
    if len(name) > 120:
        raise NewLoginError(422, "full_name", "The name is too long.")
    mail = normalize_email(email)
    if not mail:
        raise NewLoginError(
            422, "email",
            "An email address is required. It is how this person signs in.",
        )
    if not is_email(mail):
        raise NewLoginError(422, "email", "Enter a valid email address.")
    if email_in_use(db, mail):
        raise NewLoginError(
            409, "email", "Another login already uses this email.",
        )
    tel = (phone or "").strip()
    if tel and not normalize_phone(tel):
        raise NewLoginError(422, "phone", "Enter a valid phone number.")
    try:
        where = clean_address(
            address=address, address_line2=address_line2, city=city,
            state=state, zip_code=zip_code,
        )
    except AddressError as e:
        raise NewLoginError(422, e.field, e.message)
    return NewLogin(full_name=name, email=mail, phone=tel, addr=where)


def field_errors(exc: NewLoginError, prefix: str = "") -> dict[str, Any]:
    """The HTTP ``detail`` for a refusal: the form's field and the
    sentence (``{"field_errors": {...}}``, what the forms read)."""
    return {"field_errors": {f"{prefix}{exc.field}": exc.message}}


__all__ = [
    "NEW_LOGIN_MIN_PASSWORD", "NewLogin", "NewLoginError",
    "clean_new_login", "email_in_use", "field_errors",
]
