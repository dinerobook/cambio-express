"""The Feature flags page's routes are gone (owner, 2026-12-04).

There is no store-wide switching any more, a flag made from a screen
did nothing until code read it, and a deleted flag read as ON for
every store (fail-open, CLAUDE.md invariant 6). A flag and its
default live in code (``DEFAULT_FEATURE_FLAGS``, seeded at boot); one
store's override is set from the store page
(``test_override_endpoints.py``).
"""
import pytest

from tests.conftest import login_superadmin


@pytest.mark.parametrize("method, path", [
    ("get", "/api/v2/feature-flags"),
    ("post", "/api/v2/feature-flags"),
    ("post", "/api/v2/feature-flags/bank_sync/toggle"),
    ("delete", "/api/v2/feature-flags/bank_sync"),
    ("get", "/api/v2/feature-flags/bank_sync/overrides"),
])
def test_the_flag_registry_routes_are_gone(client, method, path):
    h = {"Authorization": f"Bearer {login_superadmin(client)}"}
    kwargs = {"json": {"key": "x", "enabled_by_default": True}} if method == "post" else {}
    resp = getattr(client, method)(path, headers=h, **kwargs)
    assert resp.status_code in (404, 405), (path, resp.status_code)


def test_the_boot_seed_writes_every_flag_row(client):
    """The store page's switches need a row per flag (the override
    route 404s without one): the boot seed writes them, and a second
    run adds nothing."""
    from api.Core.Bootstrap import DEFAULT_FEATURE_FLAGS, seed_feature_flags
    from api.Modules.Billing.Models import FeatureFlag
    from tests._app import db, db_session
    with db_session():
        seed_feature_flags(db.session)
        seed_feature_flags(db.session)
        keys = [f.key for f in db.session.query(FeatureFlag).all()]
    assert {k for k, *_ in DEFAULT_FEATURE_FLAGS} <= set(keys)
    assert len(keys) == len(set(keys))
