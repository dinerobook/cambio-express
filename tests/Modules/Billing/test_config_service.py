"""Unit tests for Billing.Services.config (PR 54)."""


# ── stripe_is_configured ───────────────────────────────────


def test_is_configured_true_when_secret_set(monkeypatch):
    from api.Modules.Billing.Services import stripe_is_configured
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_x")
    assert stripe_is_configured() is True


def test_is_configured_false_when_secret_missing(monkeypatch):
    from api.Modules.Billing.Services import stripe_is_configured
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    assert stripe_is_configured() is False


def test_is_configured_false_when_secret_empty(monkeypatch):
    """Empty string is treated as 'not configured' — same as
    unset."""
    from api.Modules.Billing.Services import stripe_is_configured
    monkeypatch.setenv("STRIPE_SECRET_KEY", "")
    assert stripe_is_configured() is False


# ── stripe_publishable_key ─────────────────────────────────


def test_publishable_key_returns_env_value(monkeypatch):
    from api.Modules.Billing.Services import stripe_publishable_key
    monkeypatch.setenv("STRIPE_PUBLISHABLE_KEY", "pk_test_x")
    assert stripe_publishable_key() == "pk_test_x"


def test_publishable_key_returns_empty_when_unset(monkeypatch):
    """Unset → empty string (not None). Templates concat this into
    Stripe.js init attribute, so empty is a safe sentinel."""
    from api.Modules.Billing.Services import stripe_publishable_key
    monkeypatch.delenv("STRIPE_PUBLISHABLE_KEY", raising=False)
    assert stripe_publishable_key() == ""


# ── legacy Flask wrappers ──────────────────────────────────


