"""Billing — Services. Stripe Checkout + billing-portal +
subscription-state business logic.
"""
from api.Modules.Billing.Services.addons_catalog import ADDONS_CATALOG
from api.Modules.Billing.Services.checkout import (
    BillingError,
    InvalidPlanError,
    StripeServiceError,
    create_checkout_session,
    resolve_price_ids,
)
from api.Modules.Billing.Services.cancellation import (
    DEFAULT_RETENTION_DAYS,
    apply_subscription_cancelled,
    clear_cancellation_state,
    find_store_by_subscription_id,
    pause_retention_clock,
    restart_retention_clock,
)
from api.Modules.Billing.Services.config import (
    stripe_is_configured,
    stripe_mode,
    stripe_publishable_key,
)
from api.Modules.Billing.Services.credits import (
    InvalidCreditAmountError,
    MAX_CREDIT_CENTS,
    MIN_CREDIT_CENTS,
    issue_store_credit,
)
from api.Modules.Billing.Services.customer import ensure_stripe_customer
from api.Modules.Billing.Services.feature_flags import (
    store_feature_enabled,
    store_has_addon,
)
from api.Modules.Billing.Services.plans import (
    PAID_PLAN_KEYS,
    PLAN_CATALOG,
    plan_key,
    plan_label,
    plan_monthly_cents,
    plan_price_cents,
    plan_price_label,
)
from api.Modules.Billing.Services.portal import (
    NoBillingCustomerError,
    create_billing_portal_session,
)
from api.Modules.Billing.Services.referrals import (
    REFERRAL_REFEREE_CENTS,
    REFERRAL_SELF_CENTS,
    apply_pending_referral_credits,
    ensure_referral_code,
    lookup_referral_code,
    new_referral_code,
)
from api.Modules.Billing.Services.retention import (
    STORE_FK_OVERRIDES,
    STORE_OWNED_MODELS,
    purge_expired_stores,
    retention_purge_dry_run,
)
from api.Modules.Billing.Services.store_state import (
    data_retention_days_left,
    store_addon_keys,
    store_gate_status,
    store_has_paid_plan,
)
from api.Modules.Billing.Services.trial import (
    EXPIRING_SOON_THRESHOLD_DAYS,
    get_trial_status,
)
from api.Modules.Billing.Services.webhook import (
    InvalidWebhookSignatureError,
    derive_plan_from_price,
    handle_stripe_event,
    verify_webhook_signature,
)

__all__ = [
    "ADDONS_CATALOG",
    "BillingError",
    "DEFAULT_RETENTION_DAYS",
    "EXPIRING_SOON_THRESHOLD_DAYS",
    "InvalidCreditAmountError",
    "InvalidPlanError",
    "InvalidWebhookSignatureError",
    "MAX_CREDIT_CENTS",
    "MIN_CREDIT_CENTS",
    "NoBillingCustomerError",
    "REFERRAL_REFEREE_CENTS",
    "REFERRAL_SELF_CENTS",
    "STORE_FK_OVERRIDES",
    "STORE_OWNED_MODELS",
    "StripeServiceError",
    "apply_pending_referral_credits",
    "apply_subscription_cancelled",
    "clear_cancellation_state",
    "create_billing_portal_session",
    "create_checkout_session",
    "data_retention_days_left",
    "store_gate_status",
    "derive_plan_from_price",
    "ensure_referral_code",
    "ensure_stripe_customer",
    "find_store_by_subscription_id",
    "get_trial_status",
    "handle_stripe_event",
    "issue_store_credit",
    "lookup_referral_code",
    "new_referral_code",
    "pause_retention_clock",
    "restart_retention_clock",
    "PAID_PLAN_KEYS",
    "PLAN_CATALOG",
    "plan_key",
    "plan_label",
    "plan_monthly_cents",
    "plan_price_cents",
    "plan_price_label",
    "purge_expired_stores",
    "resolve_price_ids",
    "retention_purge_dry_run",
    "store_addon_keys",
    "store_feature_enabled",
    "store_has_addon",
    "store_has_paid_plan",
    "stripe_is_configured",
    "stripe_mode",
    "stripe_publishable_key",
    "verify_webhook_signature",
]
