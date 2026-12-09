"""The invited person's side of a store invite
(``Auth/Controllers/invites.py``)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MyInviteRow(_Strict):
    id: int
    store_name: str
    # The saved role's name, or "" for Admin (the SPA says "Admin").
    role: str
    role_name: str
    invited_by_name: str
    expires_at: str


class MyInvitesResponse(_Strict):
    rows: list[MyInviteRow]


class InviteAcceptResponse(_Strict):
    store_id: int
    store_name: str


class InviteTokenRequest(_Strict):
    token: str = Field(..., min_length=1, max_length=200)


class InviteLookupResponse(_Strict):
    """What the sign-up link shows before the person types anything.
    ``has_login``: the email already signs someone in, so they sign in
    and accept instead of making a login."""

    status: Literal["pending", "expired", "accepted", "declined", "cancelled"]
    store_name: str
    role: str
    role_name: str
    email: str
    has_login: bool
    # The sign-up form starts from the employee record the store made
    # for this person (empty when the invite names none). Shown only
    # to whoever holds the link, i.e. the person themself.
    full_name: str
    phone: str
    address_line1: str
    address_line2: str
    city: str
    state: str
    zip_code: str


class InviteJoinRequest(_Strict):
    """The sign-up link's form: the invite's email is fixed, the rest
    are the five fields every new login has (``new_login``)."""

    token: str = Field(..., min_length=1, max_length=200)
    full_name: str = Field(..., max_length=120)
    phone: str = Field("", max_length=40)
    password: str = Field(..., min_length=8, max_length=200)
    confirm_password: str = Field(..., max_length=200)
    address: str = Field("", max_length=200)
    address_line2: str = Field("", max_length=200)
    city: str = Field("", max_length=100)
    state: str = Field("", max_length=40)
    zip_code: str = Field("", max_length=20)
