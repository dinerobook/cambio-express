"""Pydantic schemas for the platform discount-code endpoints.

Read-only list + activation toggle. Codes are made in the Stripe
Dashboard; the toggle also switches the code's Stripe promotion code
(``Superadmin/Services/discounts.py``).
"""
from pydantic import BaseModel, ConfigDict


class DiscountCodeRow(BaseModel):
    """One DiscountCode row. `value_label` is the English text
    ("$5.00 off" / "20% off") for API callers; the SPA builds its own
    from `percent_off` / `amount_off_cents` in the reader's language.
    `is_redeemable` is True when the code is
    active AND not expired AND under any max_redemptions cap."""
    model_config = ConfigDict(extra="forbid")

    id: int
    code: str
    label: str
    percent_off: int | None
    amount_off_cents: int | None
    value_label: str
    duration: str
    duration_in_months: int | None
    max_redemptions: int | None
    redeemed_count: int
    expires_at: str
    is_active: bool
    is_redeemable: bool
    stripe_coupon_id: str
    stripe_promotion_code_id: str
    created_at: str


class DiscountCodeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[DiscountCodeRow]
    total: int


class DiscountCodeToggleRequest(BaseModel):
    """POST body for /superadmin/discounts/{id}/toggle. Explicit
    `is_active` so callers don't accidentally flip the wrong way
    when their cached row is stale."""
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class DiscountCodeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    discount: DiscountCodeRow
