"""Unit tests for Auth.Services.passkey (PR 63)."""
from unittest.mock import MagicMock
from tests._app import db, db_session


# ── rp_id ──────────────────────────────────────────────────


def test_rp_id_uses_explicit_env_var(monkeypatch):
    """Prod-style: WEBAUTHN_RP_ID env var wins over the request host."""
    from api.Modules.Auth.Services.passkey import rp_id as passkey_rp_id
    monkeypatch.setenv("WEBAUTHN_RP_ID", "dinerobook.com")
    assert passkey_rp_id("staging.example.com") == "dinerobook.com"


def test_rp_id_strips_whitespace_from_env_var(monkeypatch):
    from api.Modules.Auth.Services.passkey import rp_id as passkey_rp_id
    monkeypatch.setenv("WEBAUTHN_RP_ID", "  dinerobook.com  ")
    assert passkey_rp_id("ignored") == "dinerobook.com"


def test_rp_id_falls_back_to_host_without_port(monkeypatch):
    """Dev-style: localhost:5000 → localhost."""
    from api.Modules.Auth.Services.passkey import rp_id as passkey_rp_id
    monkeypatch.delenv("WEBAUTHN_RP_ID", raising=False)
    assert passkey_rp_id("localhost:5000") == "localhost"


def test_rp_id_passthrough_when_no_port(monkeypatch):
    from api.Modules.Auth.Services.passkey import rp_id as passkey_rp_id
    monkeypatch.delenv("WEBAUTHN_RP_ID", raising=False)
    assert passkey_rp_id("dinerobook.com") == "dinerobook.com"


def test_rp_id_empty_env_var_falls_through(monkeypatch):
    """Empty string → fall back to host."""
    from api.Modules.Auth.Services.passkey import rp_id as passkey_rp_id
    monkeypatch.setenv("WEBAUTHN_RP_ID", "")
    assert passkey_rp_id("localhost:5000") == "localhost"


# ── rp_name ────────────────────────────────────────────────


def test_rp_name_is_dinerobook():
    from api.Modules.Auth.Services.passkey import RP_NAME as PASSKEY_RP_NAME, rp_name as passkey_rp_name
    assert passkey_rp_name() == "DineroBook"
    assert PASSKEY_RP_NAME == "DineroBook"


# ── origin ─────────────────────────────────────────────────


def test_origin_concatenates_scheme_and_host():
    from api.Modules.Auth.Services.passkey import origin as passkey_origin
    assert passkey_origin("https", "dinerobook.com") == \
        "https://dinerobook.com"


def test_origin_preserves_port():
    """Dev environment: localhost:5000 keeps its port."""
    from api.Modules.Auth.Services.passkey import origin as passkey_origin
    assert passkey_origin("http", "localhost:5000") == \
        "http://localhost:5000"
