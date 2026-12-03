"""`LOCAL_2FA_OFF=1` (owner, 2026-12-02): on a developer's computer the
superadmin signs in with the password alone; on a deployed server the
switch is ignored and 2FA is always asked (invariant 13)."""

import pyotp
import pytest

from api.Core.Clock import utc_now
from api.Modules.Auth.Services.totp import local_2fa_off
from tests._app import db_session

_LIVE_SIGNS = ("RENDER", "APP_BASE_URL", "ENVIRONMENT")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for key in ("LOCAL_2FA_OFF", *_LIVE_SIGNS):
        monkeypatch.delenv(key, raising=False)


def _superadmin(slug: str) -> str:
    from api.Modules.Tenancy.Models import User
    from tests._app import db
    user = User(
        store_id=None, username=f"{slug}@superadmin", full_name="Local Super",
        role="superadmin", totp_secret=pyotp.random_base32(),
        totp_enrolled_at=utc_now(),
    )
    user.set_password("super2025!")
    db.session.add(user)
    db.session.commit()
    return user.username


def _login(client, username):
    return client.post("/api/v2/auth/login", json={
        "username": username, "password": "super2025!", "store_id": None,
    }).get_json()


def test_off_by_default():
    assert local_2fa_off() is False


@pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
def test_on_locally(monkeypatch, value):
    monkeypatch.setenv("LOCAL_2FA_OFF", value)
    assert local_2fa_off() is True


@pytest.mark.parametrize("key,value", [
    ("RENDER", "true"),
    ("APP_BASE_URL", "https://dinerobook.com"),
    ("ENVIRONMENT", "production"),
    ("ENVIRONMENT", "staging"),
])
def test_ignored_on_a_deployed_server(monkeypatch, key, value):
    monkeypatch.setenv("LOCAL_2FA_OFF", "1")
    monkeypatch.setenv(key, value)
    assert local_2fa_off() is False


def test_local_superadmin_signs_in_with_the_password(client, monkeypatch):
    monkeypatch.setenv("LOCAL_2FA_OFF", "1")
    with db_session():
        username = _superadmin("loc1")
    body = _login(client, username)
    assert body["requires_totp"] is False
    assert body["access_token"]
    assert body["role"] == "superadmin"


def test_wrong_password_still_refused(client, monkeypatch):
    monkeypatch.setenv("LOCAL_2FA_OFF", "1")
    with db_session():
        username = _superadmin("loc2")
    resp = client.post("/api/v2/auth/login", json={
        "username": username, "password": "wrong", "store_id": None,
    })
    assert resp.status_code == 401


def test_live_still_asks_for_the_code(client, monkeypatch):
    monkeypatch.setenv("LOCAL_2FA_OFF", "1")
    monkeypatch.setenv("RENDER", "true")
    with db_session():
        username = _superadmin("loc3")
    body = _login(client, username)
    assert body["requires_totp"] is True
    assert body["access_token"] == ""
    assert body["pending_token"]
