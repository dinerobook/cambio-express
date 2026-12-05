"""Store-switching schemas: an accountant moves between the stores
their sign-in is linked to, a store admin or employee between their
own store and the stores they are a member of (Auth INVARIANTS).
"""
from pydantic import BaseModel, ConfigDict, Field


class SwitchableStoreRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    store_id: int
    name: str
    slug: str
    address: str
    # The store the caller's current token is scoped to (if any) —
    # the modal marks it with the active radio.
    is_current: bool
    # The person's own store (User.store_id); the others are the
    # stores they are a member of.
    is_home: bool


class MyStoresResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stores: list[SwitchableStoreRow]


class SwitchStoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    store_id: int = Field(..., ge=1)


class SwitchStoreResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    store_id: int
    store_name: str
    role: str
    expires_in: int
    # Identity-cache fields (mirrors LoginResponse) so the SPA can
    # persist the new claims without decoding the httpOnly cookie.
    user_id: int
    username: str
    full_name: str
    permissions: list[str]
    # The refresh row now behind the session (accountant switch
    # only: the session moved onto another login, so the SPA's
    # PWA fallback must follow it). None for store members, whose
    # refresh row never changes.
    refresh_jti: str | None = None
