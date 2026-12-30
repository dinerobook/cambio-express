"""A new store takes its timezone from its state (owner, 2026-12-29).

Every case: ``api/Modules/PosImport/SCENARIOS.md``, "A new store's
timezone".
"""
import re
from pathlib import Path

import pytest

from api.Core.Address import US_STATES, clean_address
from api.Core.Clock import TIMEZONE_CHOICES
from tests._app import db, db_session
from tests.conftest import login_superadmin

ROOT = Path(__file__).resolve().parents[3]
TERRITORIES = {"AS", "GU", "MP", "PR", "VI"}


def _saved(slug):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return db.session.query(Store).filter_by(slug=slug).one().timezone


def test_every_state_has_its_timezone():
    from api.Core.Address import timezone_for_state
    zones = {code: timezone_for_state(code) for code in US_STATES}
    assert {c for c, z in zones.items() if not z} == TERRITORIES
    # One the store can pick again on Store settings.
    assert {z for z in zones.values() if z} <= set(TIMEZONE_CHOICES)
    assert (zones["TX"], zones["FL"], zones["TN"], zones["AZ"], zones["CA"], zones["HI"]) == (
        "America/Chicago", "America/New_York", "America/Chicago",
        "America/Phoenix", "America/Los_Angeles", "Pacific/Honolulu",
    )
    assert timezone_for_state(" tx ") == "America/Chicago"
    assert timezone_for_state("") == timezone_for_state("ZZ") == timezone_for_state(None) == ""


def test_the_page_and_the_server_say_the_same():
    """"Detect from address" on Store settings has its own copy."""
    from api.Core.Address import timezone_for_state
    source = (ROOT / "frontend/src/lib/timezoneFromAddress.ts").read_text(encoding="utf-8")
    table = source.split("STATE_TO_TZ", 1)[1].split("};", 1)[0]
    page = dict(re.findall(r'\b([A-Z]{2}): "([^"]+)"', table))
    assert len(page) > 50
    assert page == {c: timezone_for_state(c) for c in US_STATES if timezone_for_state(c)}


@pytest.mark.parametrize("business_type", ["cstore", "gas_station", "msb_hybrid"])
@pytest.mark.parametrize("state, zone", [
    ("tx", "America/Chicago"), ("NY", "America/New_York"), ("PR", ""),
])
def test_sign_up_takes_the_timezone_of_the_state(client, state, zone, business_type):
    resp = client.post("/api/v2/auth/signup", json={
        "store_name": "Corner Shop", "email": "new@example.com",
        "password": "topsecret123", "full_name": "Sam Lee", "phone": "",
        "address": "1 Main St", "city": "Dallas", "state": state,
        "zip_code": "75201", "business_type": business_type,
    })
    assert resp.status_code in (200, 201), resp.text
    assert _saved("corner-shop") == zone


def test_sign_up_without_a_state_saves_none():
    from api.Modules.Auth.Services import create_store_and_admin
    for name, addr in (("No Address", None), ("No State", clean_address(city="Dallas"))):
        with db_session():
            create_store_and_admin(
                db.session, store_name=name, addr=addr,
                email=f"{name.split()[1].lower()}@example.com", password="topsecret123",
            )
            db.session.commit()
    assert (_saved("no-address"), _saved("no-state")) == ("", "")


@pytest.mark.parametrize("slug, store_state, admin_state, zone", [
    ("tz-own", "CA", "TX", "America/Los_Angeles"),
    ("tz-admin", "", "NY", "America/New_York"),
    ("tz-none", "", "", ""),
    ("tz-territory", "PR", "TX", ""),
])
def test_the_superadmins_new_store(client, slug, store_state, admin_state, zone):
    token = login_superadmin(client)
    resp = client.post("/api/v2/superadmin/stores", headers={"Authorization": f"Bearer {token}"}, json={
        "name": "Corner", "slug": slug, "email": f"{slug}@example.com",
        "phone": "", "plan": "trial", "business_type": "cstore",
        "state": store_state, "admin_name": "Sam Lee",
        "admin_email": f"{slug}-admin@example.com",
        "admin_password": "topsecret123", "admin_state": admin_state,
    })
    assert resp.status_code in (200, 201), resp.text
    assert _saved(slug) == zone
