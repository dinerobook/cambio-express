"""Lottery: a game or a pack is deleted, never switched off (owner,
2026-12-25). The Delete box starts off for the store's Admin; the days
a pack was counted keep their figures."""
import pytest

from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Lottery.test_lottery import _headers, _mk_active_pack, _mk_game

GAMES = "/api/v2/lottery/games"
PACKS = "/api/v2/lottery/packs"
DAY = "/api/v2/lottery/day/2026-08-01"


@pytest.fixture
def h(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


@pytest.fixture
def boxed(test_store_id):
    give_admin_boxes(test_store_id, "lottery.delete")


def _count(client, h, pack_id, closing, day="2026-08-01"):
    return client.post(f"/api/v2/lottery/day/{day}/counts", headers=h, json={
        "pack_id": pack_id, "closing_ticket": closing,
    })


def _receive(client, h, game_id, number="0001"):
    return client.post(PACKS, headers=h, json={
        "game_id": game_id, "pack_number": number, "received_on": "2026-08-01",
    })


def test_delete_is_off_until_the_platform_gives_it(client, test_store_id, h):
    from api.Modules.Audit.Models import OperatorAuditLog
    game = _mk_game(client, h)
    pack = _receive(client, h, game["id"]).json()["pack"]
    urls = (f"{PACKS}/{pack['id']}", f"{GAMES}/{game['id']}")
    emp, jwt = make_employee_client(test_store_id, permissions={
        "lottery": {"read": True, "create": True, "update": True},
    })
    for url in urls:
        assert client.delete(url, headers=h).status_code == 403
        assert emp.delete(url, headers=_headers(jwt)).status_code == 403
    give_admin_boxes(test_store_id, "lottery.delete")
    for url in urls:
        assert client.delete(url, headers=h).status_code == 200
        assert client.delete(url, headers=h).status_code == 404
    with db_session():
        assert {
            a.action for a in db.session.query(OperatorAuditLog)
            if a.action.startswith("delete_")
        } == {"delete_lottery_pack", "delete_lottery_game"}


def test_a_game_with_packs_in_the_store_is_refused(client, boxed, h):
    game = _mk_game(client, h)
    one = _receive(client, h, game["id"]).json()["pack"]
    said = client.delete(f"{GAMES}/{game['id']}", headers=h)
    assert said.status_code == 409
    assert said.json()["detail"].startswith("1 pack of this game is still")
    two = _mk_active_pack(client, h, game["id"], "0002")
    said = client.delete(f"{GAMES}/{game['id']}", headers=h)
    assert said.json()["detail"].startswith("2 packs of this game are still")
    for pack in (one, two):
        client.delete(f"{PACKS}/{pack['id']}", headers=h)
    assert client.delete(f"{GAMES}/{game['id']}", headers=h).status_code == 200
    assert client.get(GAMES, headers=h).json()["games"] == []


def test_a_counted_days_figures_never_move(client, boxed, h):
    game = _mk_game(client, h)
    pack = _mk_active_pack(client, h, game["id"])
    assert _count(client, h, pack["id"], 10).status_code == 200
    before = client.get(DAY, headers=h).json()
    assert before["rows"][0]["open"] is True

    assert client.delete(f"{PACKS}/{pack['id']}", headers=h).status_code == 200
    assert client.delete(f"{GAMES}/{game['id']}", headers=h).status_code == 200
    after = client.get(DAY, headers=h).json()
    # Same day, only no new count is taken on it.
    assert after["rows"][0].pop("open") is False
    before["rows"][0].pop("open")
    assert after == before
    assert client.get(PACKS, headers=h).json()["packs"] == []
    assert client.get("/api/v2/lottery/day/2026-08-02", headers=h).json()["rows"] == []
    assert _count(client, h, pack["id"], 20, "2026-08-02").status_code == 404
    assert client.get(f"{PACKS}?status=deleted", headers=h).status_code == 422


def test_a_deleted_game_and_pack_come_back(client, boxed, h):
    game = _mk_game(client, h)
    pack = _mk_active_pack(client, h, game["id"])
    _count(client, h, pack["id"], 10)
    client.delete(f"{PACKS}/{pack['id']}", headers=h)
    client.delete(f"{GAMES}/{game['id']}", headers=h)

    # Its price made the counted days: another one is not taken.
    body = {"game_number": "2417", "name": "Again", "tickets_per_pack": 60}
    assert client.post(GAMES, headers=h, json={
        **body, "ticket_price": 9,
    }).status_code == 409
    back = client.post(GAMES, headers=h, json={**body, "ticket_price": 5})
    assert back.status_code == 201, back.text
    assert back.json()["game"]["id"] == game["id"]
    again = _receive(client, h, game["id"]).json()["pack"]
    assert (again["id"], again["status"]) == (pack["id"], "active")
    assert _count(client, h, pack["id"], 20, "2026-08-02").status_code == 200


def test_a_settled_packs_number_is_not_used_again(client, boxed, h):
    game = _mk_game(client, h)
    pack = _mk_active_pack(client, h, game["id"])
    _count(client, h, pack["id"], 10)
    assert client.post(f"{PACKS}/{pack['id']}/settle", headers=h,
                       json={"on": "2026-08-02"}).status_code == 200
    assert client.delete(f"{PACKS}/{pack['id']}", headers=h).status_code == 200
    assert _receive(client, h, game["id"]).status_code == 409


def test_another_stores_game_and_pack_are_not_found(client, boxed, h):
    from datetime import date

    from api.Modules.Lottery.Models import LotteryGame, LotteryPack
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Lot B", slug="lot-del-b", email="l@x.com", plan="basic")
        db.session.add(other)
        db.session.flush()
        game = LotteryGame(store_id=other.id, game_number="1", name="Theirs",
                           ticket_price=1, tickets_per_pack=10)
        db.session.add(game)
        db.session.flush()
        pack = LotteryPack(store_id=other.id, game_id=game.id, pack_number="1",
                           received_on=date(2026, 8, 1))
        db.session.add(pack)
        db.session.commit()
        ids = game.id, pack.id
    assert client.delete(f"{GAMES}/{ids[0]}", headers=h).status_code == 404
    assert client.delete(f"{PACKS}/{ids[1]}", headers=h).status_code == 404
    with db_session():
        assert db.session.get(LotteryGame, ids[0]).is_active
        assert db.session.get(LotteryPack, ids[1]) is not None
