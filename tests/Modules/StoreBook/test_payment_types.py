"""The register's payment type numbers (owner, 2026-12-14 and -15).

Passport's day close gives a way of paying as a number only, and the
number is each store's own Passport setup, so the store says what each
is on the Chart of accounts page.

Pinned:
* a number that is not one of the six every store starts with
  (``READY_MADE``; test_payment_types_ready_made.py) is never guessed
  (owner, 2026-12-15: "har store ka MOP alag hota, map karna parega; jo
  missing hoga woh apne ko bata de"): it goes on no line and is listed
  as not placed, and the bell counts it;
* the store's choice moves a number onto Cards or off it; "none" takes
  it off the sheet without listing it as not placed;
* every choice is a row;
* the page lists every reported or set number with its latest amount,
  and the Cards row's read-only numbers follow the choices;
* saving is audited, all or nothing, and an empty save is refused.
"""
from __future__ import annotations

from datetime import timedelta

from api.Modules.StoreBook.Models import StorePaymentType
from api.Modules.StoreBook.Services import StoreBookError
from api.Modules.StoreBook.Services.payment_types import (
    LOOK_BACK_DAYS, READY_MADE, delete_payment_type, numbers_by_line,
    payment_type_rows, save_payment_types, unplaced_summary,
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


def test_a_number_never_set_goes_on_no_line():
    """No guess: every number the store deleted, and one that was
    never in its list, is on no line and listed as not placed."""
    with db_session():
        sid = _store("pt-none")
        _flag_on(sid)
        _setup_departments(sid)
        for code, _name, _place in READY_MADE:
            delete_payment_type(db.session, sid, code)
        db.session.commit()
        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.values["cards"] == 0
        assert sorted(i.code for i in figures.unplaced) == sorted(
            ["1", "3", "4", "6", "202", "203"])
        assert numbers_by_line(db.session, sid) == {}


def test_the_stores_choice_moves_numbers_on_and_off_cards():
    with db_session():
        sid = _store("pt-move")
        _flag_on(sid)
        _setup_departments(sid)  # places 1, 3, 4, 202 and 203
        _seed_reports(sid)
        before = register_day(db.session, sid, DAY)
        assert before.values["cards"] == 55_000  # 3 + 4
        assert [i.code for i in before.unplaced] == ["6"]

        save_payment_types(db.session, sid, [
            {"code": "6", "place": "card", "name": "EBT"},
            {"code": "3", "place": "none", "name": ""},
        ], user_id=None)
        db.session.commit()
        after = register_day(db.session, sid, DAY)
        # 4 + 8; 3 is off the sheet and not listed as not placed.
        assert after.values["cards"] == 25_000 + 500
        assert after.unplaced == []
        assert numbers_by_line(db.session, sid) == {
            "cards": ["4", "6"], "ebt": ["8"],
            "gas_pos_cards": ["202", "203"],
        }


def test_every_choice_is_a_row():
    with db_session():
        sid = _store("pt-rows")
        _flag_on(sid)
        changed = save_payment_types(db.session, sid, [
            {"code": "3", "place": "card", "name": ""},
            {"code": "4", "place": "card", "name": "Debit"},
        ], user_id=None)
        db.session.commit()
        rows = {r.code: (r.place, r.name) for r in
                db.session.query(StorePaymentType).filter_by(store_id=sid)}
        assert rows == {"3": ("card", ""), "4": ("card", "Debit")}
        assert changed == [
            "payment type 3: card -> card",
            "payment type 4 (Debit): card -> card",
        ]
        # Saving the same again changes nothing.
        assert save_payment_types(db.session, sid, [
            {"code": "3", "place": "card", "name": ""},
        ], user_id=None) == []


def test_a_bad_item_is_refused():
    with db_session():
        sid = _store("pt-bad")
        _flag_on(sid)
        for items in (
            [{"code": "6", "place": "check", "name": ""}],
            [{"code": "6", "place": "card"}, {"code": "6", "place": "none"}],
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
        _flag_on(sid)
        _seed_reports(sid)
        save_payment_types(db.session, sid, [
            {"code": "77", "place": "none", "name": "Old Coupon"},
            {"code": "202", "place": "pump", "name": ""},
        ], user_id=None)
        db.session.commit()
        rows = {r["code"]: r for r in payment_type_rows(db.session, sid)}
    assert list(rows) == ["1", "3", "4", "6", "8", "77", "202", "203"]
    assert rows["6"] == {
        "code": "6", "name": "", "place": None, "line": None,
        "last_date": DAY.isoformat(), "last_amount_cents": 500,
    }
    assert rows["77"]["place"] == "none" and rows["77"]["last_amount_cents"] is None
    assert rows["202"]["place"] == "pump"


def test_the_bell_counts_numbers_used_and_not_placed():
    """The bell's figure: numbers with a non-zero amount in the last
    LOOK_BACK_DAYS store days that the store has not placed."""
    with db_session():
        sid = _store("pt-bell")
        _flag_on(sid)
        _seed_reports(sid)
        today = DAY + timedelta(days=1)
        # All but 6 are what every store starts with.
        assert unplaced_summary(db.session, sid, today) == (1, DAY)
        save_payment_types(db.session, sid, [
            {"code": "6", "place": "none", "name": ""},
        ], user_id=None)
        db.session.commit()
        assert unplaced_summary(db.session, sid, today) == (0, None)

        # Too old to count.
        late = DAY + timedelta(days=LOOK_BACK_DAYS + 1)
        sid2 = _store("pt-bell-old")
        _flag_on(sid2)
        _seed_reports(sid2)
        assert unplaced_summary(db.session, sid2, late) == (0, None)


def test_the_page_saves_payment_types(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        _setup_departments(test_store_id)
        _seed_reports(test_store_id)
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    body = client.get(URL, headers=h).json()
    assert [r["code"] for r in body["payment_types"]][:5] == [
        "1", "3", "4", "6", "8"]
    cards = next(f for f in body["fixed"] if f["line"] == "cards")
    assert cards["detail"] == "3, 4"

    # Nothing to save is refused.
    assert client.put(URL, headers=h, json={}).status_code == 422
    r = client.put(URL, headers=h, json={"payment_types": [
        {"code": "6", "place": "card", "name": "EBT"},
    ]})
    assert r.status_code == 200, r.text
    row = next(p for p in r.json()["payment_types"] if p["code"] == "6")
    assert (row["place"], row["name"]) == ("card", "EBT")
    cards = next(f for f in r.json()["fixed"] if f["line"] == "cards")
    assert cards["detail"] == "3, 4, 6"
    with db_session():
        summaries = [a.summary for a in db.session.query(OperatorAuditLog).filter_by(
            target_type="store_book_account")]
    assert any("payment type 6 (EBT): not placed -> card" in s for s in summaries)

    # A bad place is refused whole.
    bad = client.put(URL, headers=h, json={"payment_types": [
        {"code": "6", "place": "none"}, {"code": "3", "place": "check"},
    ]})
    assert bad.status_code == 422
    with db_session():
        row8 = db.session.query(StorePaymentType).filter_by(
            store_id=test_store_id, code="6").one()
        assert row8.place == "card"
