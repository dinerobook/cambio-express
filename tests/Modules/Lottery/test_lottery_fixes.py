"""Lottery fixes (2026-12-17 audit).

  * Settling a pack on a day it has no count books that day's count as
    every ticket sold, so the day's sales keep the pack's last tickets.
    A count already typed for the day is kept; a settle date before
    activation or before a later count is refused.
  * A game's price and pack size can be corrected until one of its
    packs is counted, then the server refuses (past days would change).
  * A pack's opening ticket and bin can be fixed while it has no count.
  * Receive can put the pack on sale in the same save.
  * The packs list takes a comma list of statuses.
"""
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client


def _h(client, store_id):
    return {"Authorization": f"Bearer {login_admin(client, store_id)}"}


def _game(client, h, number="2417", price=5.0, per_pack=60):
    resp = client.post("/api/v2/lottery/games", headers=h, json={
        "game_number": number, "name": f"Game {number}",
        "ticket_price": price, "tickets_per_pack": per_pack,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["game"]


def _active_pack(client, h, game_id, number="0001", opening=0, day="2026-08-01"):
    resp = client.post("/api/v2/lottery/packs", headers=h, json={
        "game_id": game_id, "pack_number": number, "received_on": day,
        "activate": {"activated_on": day, "opening_ticket": opening,
                     "bin_number": "3"},
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["pack"]


def _count(client, h, pack_id, day, n):
    return client.post(
        f"/api/v2/lottery/day/{day}/counts", headers=h,
        json={"pack_id": pack_id, "closing_ticket": n},
    )


def _audit_actions(store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [r.action for r in db.session.query(OperatorAuditLog)
                .filter_by(store_id=store_id).order_by(OperatorAuditLog.id)]


# ── 1. settling before the last count ───────────────────────


def test_settling_on_an_uncounted_day_books_the_last_tickets(client, test_store_id):
    """Opening 0, counted 40 on 08-02; sold out and settled on 08-03
    before anyone counted: 08-03 sells the last 20 tickets ($100)."""
    h = _h(client, test_store_id)
    game = _game(client, h, price=5.0, per_pack=60)
    pack = _active_pack(client, h, game["id"])
    assert _count(client, h, pack["id"], "2026-08-02", 40).status_code == 200

    resp = client.post(f"/api/v2/lottery/packs/{pack['id']}/settle",
                       headers=h, json={"on": "2026-08-03"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["pack"]["counted"] is True

    day = client.get("/api/v2/lottery/day/2026-08-03", headers=h).json()
    assert day["total_sold"] == 20
    assert day["total_value"] == 100.0
    assert day["uncounted_active_packs"] == 0
    [row] = day["rows"]
    assert (row["closing_ticket"], row["previous_reference"], row["counted"]) == (60, 40, True)
    # The next day the settled pack is gone from the sheet.
    assert client.get("/api/v2/lottery/day/2026-08-04",
                      headers=h).json()["rows"] == []


def test_settling_keeps_a_count_already_typed_for_the_day(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h, per_pack=60)
    pack = _active_pack(client, h, game["id"])
    assert _count(client, h, pack["id"], "2026-08-02", 45).status_code == 200
    assert client.post(f"/api/v2/lottery/packs/{pack['id']}/settle",
                       headers=h, json={"on": "2026-08-02"}).status_code == 200
    row = client.get("/api/v2/lottery/day/2026-08-02",
                     headers=h).json()["rows"][0]
    assert row["closing_ticket"] == 45


def test_settle_date_before_sale_or_before_a_later_count_is_refused(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h)
    pack = _active_pack(client, h, game["id"], day="2026-08-05")
    resp = client.post(f"/api/v2/lottery/packs/{pack['id']}/settle",
                       headers=h, json={"on": "2026-08-04"})
    assert resp.status_code == 409
    assert "2026-08-05" in resp.json()["detail"]

    assert _count(client, h, pack["id"], "2026-08-07", 30).status_code == 200
    resp = client.post(f"/api/v2/lottery/packs/{pack['id']}/settle",
                       headers=h, json={"on": "2026-08-06"})
    assert resp.status_code == 409
    assert "2026-08-07" in resp.json()["detail"]
    # Refused settles leave the pack on sale and write no audit row.
    assert _audit_actions(test_store_id).count("settle_lottery_pack") == 0


# ── 4. correcting a game or a pack ──────────────────────────


def test_game_price_and_size_fixable_until_counted(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h, price=5.0, per_pack=60)
    assert game["has_counts"] is False
    resp = client.put(f"/api/v2/lottery/games/{game['id']}", headers=h,
                      json={"ticket_price": 10.0, "tickets_per_pack": 30})
    assert resp.status_code == 200, resp.text
    assert resp.json()["game"]["ticket_price"] == 10.0

    pack = _active_pack(client, h, game["id"])
    assert _count(client, h, pack["id"], "2026-08-02", 10).status_code == 200
    listed = client.get("/api/v2/lottery/games", headers=h).json()["games"]
    assert listed[0]["has_counts"] is True

    resp = client.put(f"/api/v2/lottery/games/{game['id']}", headers=h,
                      json={"ticket_price": 20.0})
    assert resp.status_code == 409
    assert "can't change" in resp.json()["detail"]
    resp = client.put(f"/api/v2/lottery/games/{game['id']}", headers=h,
                      json={"tickets_per_pack": 50})
    assert resp.status_code == 409
    # Sending the same values (the edit popup's whole form) is fine, and
    # the name may still change.
    resp = client.put(f"/api/v2/lottery/games/{game['id']}", headers=h,
                      json={"name": "Renamed", "ticket_price": 10.0,
                            "tickets_per_pack": 30})
    assert resp.status_code == 200, resp.text
    # The counted day keeps its value.
    day = client.get("/api/v2/lottery/day/2026-08-02", headers=h).json()
    assert day["total_value"] == 100.0


def test_pack_size_cannot_drop_below_a_packs_opening_ticket(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h, per_pack=60)
    _active_pack(client, h, game["id"], opening=40)
    resp = client.put(f"/api/v2/lottery/games/{game['id']}", headers=h,
                      json={"tickets_per_pack": 30})
    assert resp.status_code == 409


def test_pack_opening_and_bin_fixable_until_counted(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h, per_pack=60)
    pack = _active_pack(client, h, game["id"])
    resp = client.put(f"/api/v2/lottery/packs/{pack['id']}", headers=h,
                      json={"opening_ticket": 12, "bin_number": " 7 "})
    assert resp.status_code == 200, resp.text
    fixed = resp.json()["pack"]
    assert (fixed["opening_ticket"], fixed["bin_number"], fixed["counted"]) == (12, "7", False)
    # Past the end of the pack → 409.
    assert client.put(f"/api/v2/lottery/packs/{pack['id']}", headers=h,
                      json={"opening_ticket": 60}).status_code == 409

    assert _count(client, h, pack["id"], "2026-08-02", 20).status_code == 200
    resp = client.put(f"/api/v2/lottery/packs/{pack['id']}", headers=h,
                      json={"opening_ticket": 0})
    assert resp.status_code == 409
    assert "count" in resp.json()["detail"]
    assert client.put(f"/api/v2/lottery/packs/{pack['id']}", headers=h,
                      json={"bin_number": "9"}).status_code == 409
    assert "update_lottery_pack" in _audit_actions(test_store_id)


def test_pack_update_needs_lottery_update(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h)
    pack = _active_pack(client, h, game["id"])
    emp, jwt = make_employee_client(test_store_id)
    resp = emp.put(f"/api/v2/lottery/packs/{pack['id']}",
                   headers={"Authorization": f"Bearer {jwt}"},
                   json={"bin_number": "4"})
    assert resp.status_code == 403


def test_another_stores_pack_update_is_404(client, test_store_id):
    from api.Modules.Tenancy.Models import Store, User
    h = _h(client, test_store_id)
    game = _game(client, h)
    pack = _active_pack(client, h, game["id"])
    with db_session():
        s = Store(name="Lottery C", slug="lottery-c", email="c@x.com",
                  plan="basic", business_type="cstore")
        db.session.add(s)
        db.session.flush()
        u = User(store_id=s.id, username="admin-c@x.com",
                 full_name="Admin C", role="admin")
        u.set_password("testpass123!")
        db.session.add(u)
        db.session.commit()
        other = s.id
    resp = client.put(f"/api/v2/lottery/packs/{pack['id']}",
                      headers=_h(client, other), json={"bin_number": "4"})
    assert resp.status_code == 404


# ── 6. receive and put on sale in one save ──────────────────


def test_receive_and_put_on_sale_in_one_save(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h)
    pack = _active_pack(client, h, game["id"], opening=5)
    assert (pack["status"], pack["opening_ticket"], pack["bin_number"]) == ("active", 5, "3")
    assert _audit_actions(test_store_id)[-2:] == [
        "receive_lottery_pack", "activate_lottery_pack",
    ]


def test_a_refused_activation_keeps_nothing(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h, per_pack=60)
    before = len(_audit_actions(test_store_id))
    resp = client.post("/api/v2/lottery/packs", headers=h, json={
        "game_id": game["id"], "pack_number": "0009", "received_on": "2026-08-01",
        "activate": {"activated_on": "2026-08-01", "opening_ticket": 60},
    })
    assert resp.status_code == 409
    resp = client.post("/api/v2/lottery/packs", headers=h, json={
        "game_id": game["id"], "pack_number": "0009", "received_on": "2026-08-03",
        "activate": {"activated_on": "2026-08-01"},
    })
    assert resp.status_code == 409
    assert client.get("/api/v2/lottery/packs", headers=h).json()["packs"] == []
    assert len(_audit_actions(test_store_id)) == before


# ── 9. status filter ────────────────────────────────────────


def test_packs_filter_by_several_statuses(client, test_store_id):
    h = _h(client, test_store_id)
    game = _game(client, h)
    _active_pack(client, h, game["id"], "0001")
    assert client.post("/api/v2/lottery/packs", headers=h, json={
        "game_id": game["id"], "pack_number": "0002", "received_on": "2026-08-01",
    }).status_code == 201
    settled = _active_pack(client, h, game["id"], "0003")
    assert client.post(f"/api/v2/lottery/packs/{settled['id']}/settle",
                       headers=h, json={"on": "2026-08-02"}).status_code == 200

    open_ = client.get("/api/v2/lottery/packs?status=received,active",
                       headers=h).json()["packs"]
    assert sorted(p["pack_number"] for p in open_) == ["0001", "0002"]
    assert len(client.get("/api/v2/lottery/packs", headers=h).json()["packs"]) == 3
    assert client.get("/api/v2/lottery/packs?status=active,lost",
                      headers=h).status_code == 422


def test_returning_a_pack_on_sale_books_its_last_tickets(client, test_store_id):
    """The tickets sold since the last count were lost with the pack."""
    h = _h(client, test_store_id)
    pack = _active_pack(client, h, _game(client, h)["id"], day="2026-08-01")["id"]
    _count(client, h, pack, "2026-08-02", 10)
    url = f"/api/v2/lottery/packs/{pack}/return"
    assert client.post(url, headers=h, json={"on": "2026-08-03"}).status_code == 409
    for early in ("2026-07-31", "2026-08-01"):
        assert client.post(
            url, headers=h, json={"on": early, "next_ticket": 12},
        ).status_code == 409
    ok = client.post(url, headers=h, json={"on": "2026-08-03", "next_ticket": 14})
    assert ok.status_code == 200 and ok.json()["pack"]["status"] == "returned"
    day = client.get("/api/v2/lottery/day/2026-08-03", headers=h).json()
    assert [r["closing_ticket"] for r in day["rows"]] == [14]
    # One never put on sale has nothing to count.
    other = client.post("/api/v2/lottery/packs", headers=h, json={
        "game_id": _game(client, h, number="99")["id"], "pack_number": "7", "received_on": "2026-08-02",
    }).json()["pack"]["id"]
    assert client.post(
        f"/api/v2/lottery/packs/{other}/return", headers=h, json={"on": "2026-08-03"},
    ).status_code == 200


def test_a_game_without_a_price_can_get_one(client, test_store_id):
    from api.Modules.Lottery.Models import LotteryGame
    from tests._app import db, db_session
    h = _h(client, test_store_id)
    assert client.post("/api/v2/lottery/games", headers=h, json={
        "game_number": "1", "name": "Free", "ticket_price": 0, "tickets_per_pack": 10,
    }).status_code == 422
    game = _game(client, h)["id"]
    _count(client, h, _active_pack(client, h, game)["id"], "2026-08-02", 3)
    with db_session():
        db.session.get(LotteryGame, game).ticket_price_cents = 0
        db.session.commit()
    url = f"/api/v2/lottery/games/{game}"
    assert client.put(url, headers=h, json={"ticket_price": 2}).status_code == 200
    assert client.put(url, headers=h, json={"ticket_price": 3}).status_code == 409
