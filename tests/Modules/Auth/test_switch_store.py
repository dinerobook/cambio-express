"""Store switching after the owner role went away (2026-12-04).

The invariants under test (see Auth INVARIANTS.md):
  * a store admin or employee lists and enters only their own store
    and the stores they are a member of (the member switch itself is
    in tests/Modules/Auth/test_store_members.py); any other store is
    the opaque 404;
  * a platform login has no stores to switch between (403);
  * there is no "add a store" route behind the switch any more (the
    owner one went with the owner role): nothing is created.
"""
from tests._app import db, db_session


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _make_store(slug, name):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        s = Store(name=name, slug=slug, email=f"{slug}@x.com",
                  plan="basic", address=f"{name} Rd, Austin, TX")
        db.session.add(s)
        db.session.commit()
        return s.id


def test_admin_switches_only_among_their_own_stores(client, test_store_id):
    """An admin lists and enters only their own store (and the stores
    they are a member of); any other store is the opaque 404."""
    from tests.conftest import login_admin
    token = login_admin(client, test_store_id)
    stores = client.get(
        "/api/v2/auth/my-stores", headers=_headers(token),
    ).json()["stores"]
    assert [s["store_id"] for s in stores] == [test_store_id]
    assert stores[0]["is_home"] is True
    other_id = _make_store("not-mine", "Not Mine")
    assert client.post(
        "/api/v2/auth/switch-store", headers=_headers(token),
        json={"store_id": other_id},
    ).status_code == 404


def test_platform_login_has_no_stores_to_switch(client, test_store_id):
    from tests.conftest import login_superadmin
    token = login_superadmin(client)
    assert client.get(
        "/api/v2/auth/my-stores", headers=_headers(token),
    ).status_code == 403
    assert client.post(
        "/api/v2/auth/switch-store", headers=_headers(token),
        json={"store_id": test_store_id},
    ).status_code == 403


def test_nobody_adds_a_store_from_the_switch(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    from tests.conftest import login_admin
    token = login_admin(client, test_store_id)
    with db_session():
        before = db.session.query(Store).count()
    assert client.post(
        "/api/v2/auth/my-stores", headers=_headers(token),
        json={"name": "Rogue Store"},
    ).status_code == 405
    with db_session():
        assert db.session.query(Store).count() == before
