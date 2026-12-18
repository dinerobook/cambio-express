"""Maintenance mode stops store logins from saving (owner, 2026-12-18).

While the superadmin's Maintenance switch is on, a store's writes get
a 503 with the maintenance sentence; reads, sign-in, the platform's
own pages, webhooks and the register computer still work, and so do
platform staff (also while "Signed in as" a store).
"""
from starlette.requests import Request

from api.Core.Maintenance import (
    MAINTENANCE_EXEMPT_PREFIXES, MAINTENANCE_MESSAGE, caller_is_platform_staff,
)
from api.Core.Clock import utc_now
from api.Modules.Auth.Services.jwt_issuer import JWTIssuer, issue_access_token
from api.Modules.Superadmin.Models import set_setting
from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _maintenance(on: bool) -> None:
    with db_session():
        set_setting(db.session, "maintenance_mode", "true" if on else "false")


def _write(client, token):
    """Any store write: a role is a plain POST with no money in it."""
    return client.post(
        "/api/v2/admin/roles", headers=_headers(token),
        json={"name": f"probe-{utc_now().timestamp()}", "matrix": {}},
    )


def test_a_store_cannot_save_while_maintenance_is_on(client, test_store_id):
    token = login_admin(client, test_store_id)
    _maintenance(True)
    resp = _write(client, token)
    assert resp.status_code == 503, resp.text
    assert resp.json() == {"detail": MAINTENANCE_MESSAGE, "reason": "maintenance"}
    assert resp.headers.get("retry-after") == "300"


def test_a_store_can_still_read_while_maintenance_is_on(client, test_store_id):
    token = login_admin(client, test_store_id)
    _maintenance(True)
    resp = client.get("/api/v2/admin/roles", headers=_headers(token))
    assert resp.status_code == 200, resp.text


def test_a_store_saves_again_once_maintenance_is_off(client, test_store_id):
    token = login_admin(client, test_store_id)
    _maintenance(True)
    assert _write(client, token).status_code == 503
    _maintenance(False)
    assert _write(client, token).status_code in (200, 201), _write(client, token).text


def test_signing_in_still_works_while_maintenance_is_on(client, test_store_id):
    _maintenance(True)
    # login_admin posts to /auth/login and fails loudly without a token.
    assert login_admin(client, test_store_id)


def test_the_superadmin_can_turn_it_off_again(client):
    _maintenance(True)
    token = login_superadmin(client)
    resp = client.post(
        "/api/v2/superadmin/maintenance", headers=_headers(token),
        json={"enabled": False, "message": ""},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["enabled"] is False


def test_machines_and_providers_are_never_held_back():
    """Webhooks (a Stripe payment) and the register computer's file
    uploads keep landing during maintenance."""
    for path in ("/webhooks/", "/posimport/agent/", "/auth/", "/superadmin/"):
        assert path in MAINTENANCE_EXEMPT_PREFIXES


def _request_with(token: str | None) -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request({"type": "http", "method": "POST", "path": "/x", "headers": headers})


def _token(role: str, store_id: int | None, extra: dict | None = None) -> str:
    return issue_access_token(
        JWTIssuer(sub=1, role=role, store_id=store_id, permissions=[]), extra=extra,
    )


def test_who_counts_as_platform_staff():
    assert caller_is_platform_staff(_request_with(_token("superadmin", None)))
    assert caller_is_platform_staff(_request_with(_token("staff", None)))
    # "Sign in as": a store token carrying who is behind it.
    assert caller_is_platform_staff(
        _request_with(_token("admin", 1, {"impersonated_by": 7})),
    )
    assert not caller_is_platform_staff(_request_with(_token("admin", 1)))
    assert not caller_is_platform_staff(_request_with(_token("employee", 1)))
    assert not caller_is_platform_staff(_request_with(None))
    assert not caller_is_platform_staff(_request_with("not-a-token"))
