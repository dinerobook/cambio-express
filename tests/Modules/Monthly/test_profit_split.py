"""The store's owners and their shares (Monthly INVARIANTS "Profit
split")."""
import pytest

from tests._app import db, db_session
from tests.conftest import make_employee_client
from tests.Modules.Monthly.test_closing import URL, _audited, _clock, _close, _get, _tallied  # noqa: F401
from tests.Modules.Monthly.test_transactions_ledger import _admin, _h

OWNERS = "/api/v2/monthly/owners"
TWO = [{"name": "Ana", "percent": 66.67}, {"name": "Luis", "percent": 33.33}]


def _put(c, h, owners):
    return c.put(OWNERS, json={"owners": owners}, headers=h)


def test_every_month_shows_the_owners(client, test_store_id):
    _tallied(test_store_id)
    h = _admin(client, test_store_id)
    assert _get(client, h)["owners"] == []
    r = _put(client, h, [{"name": "  Ana ", "percent": 66.67}, TWO[1]])
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["owners"] == TWO == _get(client, h)["owners"]
    assert _audited("profit_owners_update") == ["Ana 66.67%, Luis 33.33%"]
    # Saved again, the new list takes the old one's place; empty clears.
    assert _put(client, h, [{"name": "Luis", "percent": 100}]).status_code == 200
    assert _get(client, h)["owners"] == [{"name": "Luis", "percent": 100.0}]
    assert _put(client, h, []).get_json() == {"owners": []}


def test_a_closed_month_keeps_its_shares(client, test_store_id):
    _tallied(test_store_id)
    h = _admin(client, test_store_id)
    _put(client, h, TWO)
    assert _close(client, h).status_code == 200
    _put(client, h, [{"name": "Luis", "percent": 100}])
    assert _get(client, h)["owners"] == TWO
    client.post(f"{URL}/reopen", headers=h)
    assert _get(client, h)["owners"] == [{"name": "Luis", "percent": 100.0}]


@pytest.mark.parametrize("owners,says", [
    ([{"name": "Ana", "percent": 60}, {"name": "Luis", "percent": 39.99}], "add up to 100%"),
    ([{"name": " ", "percent": 100}], "a name"),
    ([{"name": "x" * 61, "percent": 100}], "too long"),
    ([{"name": "Ana", "percent": 50}, {"name": "ana", "percent": 50}], "same name"),
    ([{"name": "Ana", "percent": 100}, {"name": "Luis", "percent": 0}], "above 0%"),
    ([{"name": "Ana", "percent": 120}, {"name": "Luis", "percent": -20}], "above 0%"),
    ([{"name": "Ana", "percent": 33.333}, {"name": "Luis", "percent": 66.667}], "two decimals"),
    ([{"name": f"O{n}", "percent": 4} for n in range(25)], "too many"),
])
def test_a_wrong_list_saves_nothing(client, test_store_id, owners, says):
    from api.Modules.Monthly.Services.profit_split import owners as saved
    h = _admin(client, test_store_id)
    _put(client, h, TWO)
    r = _put(client, h, owners)
    assert r.status_code == 422 and says in r.get_json()["detail"]["message"]
    with db_session():
        assert [o.name for o in saved(db.session, test_store_id)] == ["Ana", "Luis"]
        assert saved(db.session, test_store_id + 1) == []


def test_not_a_number_is_refused(client, test_store_id):
    r = client.put(OWNERS, content='{"owners": [{"name": "Ana", "percent": NaN}]}', headers={
        **_admin(client, test_store_id), "Content-Type": "application/json"})
    assert r.status_code == 422


@pytest.mark.parametrize("read,update,sees,status", [
    (True, True, TWO, 200), (True, False, TWO, 403), (False, False, None, 403),
])
def test_who_may_see_and_change_them(client, test_store_id, read, update, sees, status):
    _tallied(test_store_id)
    _put(client, _admin(client, test_store_id), TWO)
    c, jwt = make_employee_client(test_store_id, permissions={
        "monthly": {"read": True}, "profit_split": {"read": read, "update": update}})
    assert _get(c, _h(jwt))["owners"] == sees
    assert _put(c, _h(jwt), TWO).status_code == status


def test_only_the_admin_by_default_and_never_a_stranger(client):
    from api.Core.Permissions import RBAC_DEFAULTS
    assert {"profit_split.read", "profit_split.update"} <= set(RBAC_DEFAULTS["admin"])
    assert not any(p.startswith("profit_split") for p in RBAC_DEFAULTS["employee"])
    assert _put(client, {}, TWO).status_code == 401
