"""Turning a saved discount code on or off.

Checkout runs with ``allow_promotion_codes=True`` (root invariant 8),
so Stripe — not this database — decides whether a code typed at
checkout works. Disabling a code only in our table left it working
at checkout. The Stripe promotion code is switched FIRST; a refusal
leaves the row exactly as it was (the comp pattern,
``Services/comp.py``). A row with no Stripe promotion code has
nothing in Stripe to switch.
"""
from __future__ import annotations

import logging
from typing import Any

import stripe

from api.Modules.Billing.Services.checkout import StripeServiceError
from api.Modules.Billing.Services.config import require_stripe_configured

logger = logging.getLogger(__name__)


def set_discount_active(discount: Any, active: bool) -> bool:
    """Set ``discount.is_active`` and, when the code lives in Stripe,
    the promotion code's ``active`` flag before it. Returns whether
    Stripe was called. Raises ``StripeNotConfiguredError`` (code in
    Stripe, no key on this server) or ``StripeServiceError`` (Stripe
    refused); the row is untouched then. Caller commits."""
    promo_id = (discount.stripe_promotion_code_id or "").strip()
    called = False
    if promo_id:
        require_stripe_configured()
        try:
            stripe.PromotionCode.modify(promo_id, active=bool(active))
        except Exception as exc:  # stripe.StripeError and friends
            logger.error(
                "discount %s: Stripe promotion code %s active=%s failed: %s",
                discount.id, promo_id, active, exc,
            )
            raise StripeServiceError(f"Stripe refused the change: {exc}") from exc
        called = True
    discount.is_active = bool(active)
    return called


__all__ = ["set_discount_active"]
