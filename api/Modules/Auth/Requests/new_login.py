"""The five fields every new login is made with, wherever it is made
(owner, 2026-12-06): full name, email (required), phone and address
(optional), password. ``Auth/Services/new_login.py`` checks them."""
from __future__ import annotations

from pydantic import ConfigDict, Field

from api.Core.Address import UsAddressFields
from api.Modules.Auth.Services.new_login import NEW_LOGIN_MIN_PASSWORD


class NewLoginBody(UsAddressFields):
    """Full name, email, phone, address (its US parts), password: the
    same on the store's user form, the superadmin's staff form and
    sign-up."""
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(..., min_length=1, max_length=120)
    email:     str = Field(..., min_length=3, max_length=255)
    phone:     str = Field("", max_length=40)
    password:  str = Field(
        ..., min_length=NEW_LOGIN_MIN_PASSWORD, max_length=200,
    )


__all__ = ["NewLoginBody"]
