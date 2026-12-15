"""The register's payment type numbers (owner, 2026-12-14).

Passport's day close gives a way of paying as a number only, and the
number is each store's own Passport setup, so the store says what each
is on the Chart of accounts page.

Pinned:
* a number the store never set keeps the starting guess (1 cash, 3 and
  4 cards, 200+ the pump), so no figure changes until the store chooses;
* the store's choice moves a number onto Cards or off it; "none" takes
  it off the sheet without listing it as not placed;
* a choice equal to the guess with no name is stored as no row;
* the page lists every reported or set number with its latest amount,
  and the Cards row's read-only numbers follow the choices;
* saving is audited, all or nothing, and an empty save is refused.
"""
from __future__ import annotations

from api.Modules.StoreBook.Models import StorePaymentType
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.payment_types import (
    card_numbers, default_place, payment_type_rows, save_payment_types,
)
from api.Modules.StoreBook.Services.register_day import register_day
from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _seed_reports, _setup_departments, _store,
)

URL = "/api/v2/storebook/accounts"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_starting_guess():
    assert default_place("1") == "cash"
    assert (default_place("3"), default_place("4")) == ("card", "card")
    assert (default_place("200"), default_place("203")) == ("pump", "pump")
    assert default_place("8") is None and default_place("2") is None


def test_the_stores_choice_moves_numbers_on_and_off_cards():
    with db_session():
        sid = _store("pt-move")
        _setup_departments(sid)
        _seed_reports(sid)
        before = register_day(db.session, sid, DAY)
        assert before.values["cards"] == 55_000  # 3 + 4, the guess
        assert [i.code for i in before.unplaced] == ["8"]

        save_payment_types(db.session, sid, [
            {"code": "8", "place": "card", "name": "EBT"},
            {"code": "3", "place": "none", "name": ""},
        ], user_id=None)
        db.session.commit()
        after = register_day(db.session, sid, DAY)
        # 4 + 8; 3 is off the sheet and not listed as not placed.
        assert after.values["cards"] == 25_000 + 500
        assert after.unplaced == []
        assert card_numbers(db.session, sid) == ["4", "8"]


def test_a_choice_equal_to_the_guess_is_no_row():
    with db_session():
        sid = _store("pt-rows")
        save_payment_types(db.session, sid, [
            {"code": "3", "place": "card", "name": ""},     # the guess: no row
            {"code": "4", "place": "card", "name": "Debit"},  # a name: a row
            {"code": "202", "place": "card", "name": ""},   # moved: a row
        ], user_id=None)
        db.session.commit()
        rows = {r.code: (r.place, r.name) for r in
                db.session.query(StorePaymentType).filter_by(store_id=sid)}
        assert rows == {"4": ("card", "Debit"), "202": ("card", "")}
        # Back to the guess with no name: the row goes.
        changed = save_payment_types(db.session, sid, [
            {"code": "202", "place": "pump", "name": ""},
        ], user_id=None)
        db.session.commit()
        assert changed == ["payment type 202: card -> pump"]
        assert db.session.query(StorePaymentType).filter_by(
            store_id=sid, code="202").first() is None


def test_a_bad_item_is_refused():
    with db_session():
        sid = _store("pt-bad")
        for items in (
            [{"code": "8", "place": "check", "name": ""}],
            [{"code": "8", "place": "card"}, {"code": "8", "place": "none"}],
            [{"code": "", "place": "card"}],
        ):
            try:
                save_payment_types(db.session, sid, items, user_id=None)
            except StoreBookError:
                db.session.rollback()
            else:
                raise AssertionError(f"accepted {items!r}")


def test_the_page_lists_every_number_with_its_latest_amount():
    with db_session():
        sid = _store("pt-list")
        _seed_reports(sid)
        save_payment_types(db.session, sid, [
            {"code": "77", "place": "none", "name": "Old coupon"},
        ], user_id=None)
        db.session.commit()
        rows = {r["code"]: r for r in payment_type_rows(db.session, sid)}
    assert list(rows) == ["1", "3", "4", "8", "77", "202", "203"]
    assert rows["8"] == {
        "code": "8", "name": "", "place": None, "default_place": None,
        "is_set": False, "last_date": DAY.isoformat(), "last_amount_cents": 500,
    }
    assert rows["77"]["is_set"] and rows["77"]["last_amount_cents"] is None
    assert rows["202"]["place"] == "pump"


def test_the_page_saves_payment_types(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    body = client.get(URL, headers=h).json()
    assert [r["code"] for r in body["payment_types"]][:4] == ["1", "3", "4", "8"]
    cards = next(f for f in body["fixed"] if f["line"] == "cards")
    assert cards["detail"] == "3, 4"

    # Nothing to save is refused.
    assert client.put(URL, headers=h, json={}).status_code == 422
    r = client.put(URL, headers=h, json={"payment_types": [
        {"code": "8", "place": "card", "name": "EBT"},
    ]})
    assert r.status_code == 200, r.text
    row = next(p for p in r.json()["payment_types"] if p["code"] == "8")
    assert (row["place"], row["name"], row["is_set"]) == ("card", "EBT", True)
    cards = next(f for f in r.json()["fixed"] if f["line"] == "cards")
    assert cards["detail"] == "3, 4, 8"
    with db_session():
        summaries = [a.summary for a in db.session.query(OperatorAuditLog).filter_by(
            target_type="store_book_account")]
    assert any("payment type 8 (EBT): not placed -> card" in s for s in summaries)

    # A bad place is refused whole.
    bad = client.put(URL, headers=h, json={"payment_types": [
        {"code": "1", "place": "card"}, {"code": "3", "place": "check"},
    ]})
    assert bad.status_code == 422
    with db_session():
        assert db.session.query(StorePaymentType).filter_by(
            store_id=test_store_id, code="1").first() is None
