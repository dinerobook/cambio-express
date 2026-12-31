"""A store adds its payment types itself (owner, 2026-12-24: "agar new
store hua toh us mein toh dalna pharega").

Pinned:
* a number the register never sent can be added, before any day close,
  and the first day close then lands whole;
* ``own``: a gift card, a coupon, a delivery app... gets a line of its
  own in Out, called by its name, made once and shared by a second
  number of that name; it needs a name;
* the line follows the payment type's name while it is only its, and an
  empty one goes when the payment type leaves it;
* ``house`` goes on House account, ``pump`` on Gas POS cards, by the
  numbers alone: the register's own totals of the same money are never
  read (owner, 2026-12-25: "number se hi pharo");
* a number typed by mistake can be deleted; one the register sent not.
"""
from __future__ import annotations

import pytest

from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.StoreBook.Models import StoreBookLine, StorePaymentType
from api.Modules.StoreBook.Services import (
    StoreBookError, get_cents, get_or_create_entry, originals_for,
)
from api.Modules.StoreBook.Services.lines import (
    add_line, delete_line, off_lines, own_lines, update_line,
)
from api.Modules.StoreBook.Services.payment_types import (
    PaymentTypeNotFound, delete_payment_type, payment_type_rows,
    save_payment_types,
)
from api.Modules.StoreBook.Services.register_day import (
    pull_register_day, register_day, register_lines,
)
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _header, _seed_reports, _setup_departments, _store,
)

URL = "/api/v2/storebook/accounts"


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _save(sid, *items):
    done = save_payment_types(db.session, sid, [
        {"code": c, "place": p, "name": n} for c, p, n in items
    ], user_id=None)
    db.session.commit()
    return done


def _row(sid, code):
    return db.session.query(StorePaymentType).filter_by(
        store_id=sid, code=code).one()


def _names(sid):
    return sorted(str(x.name) for x in own_lines(db.session, sid)
                  if x.type_key is None)


def test_types_added_before_the_first_day_close_are_ready_for_it():
    with db_session():
        sid = _store("pa-new")
        _setup_departments(sid)
        db.session.query(StorePaymentType).filter_by(store_id=sid).delete()
        db.session.commit()
        done = _save(
            sid, ("1", "cash", "Cash"), ("3", "card", "Credit"),
            ("4", "card", "Debit"), ("6", "own", "Gift card"),
            ("202", "pump", "Pump credit"), ("203", "pump", "Pump debit"),
        )
        assert "new daily book line 'Gift card' (tenders)" in done
        rows = {r["code"]: r for r in payment_type_rows(db.session, sid)}
        line = rows["6"]["line"]
        assert line.startswith("line:") and rows["6"]["last_date"] is None
        assert (rows["3"]["line"], rows["1"]["line"]) == ("cards", None)

        _seed_reports(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.unplaced == []
        assert figures.values["cards"] == 55_000
        assert figures.values[line] == 500
        assert line in register_lines(db.session, sid)
        # And it lands on the sheet, in Out.
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, line) == 500


def test_two_numbers_of_one_name_share_a_line():
    with db_session():
        sid = _store("pa-share")
        _save(sid, ("6", "own", "Gift card"), ("9", "own", "gift card"))
        assert _row(sid, "6").line == _row(sid, "9").line
        assert _names(sid) == ["Gift card"]
        # A line a person added by hand is used too, and shown again.
        line = add_line(db.session, sid, name="DoorDash", column="tenders",
                        user_id=None)
        line.hidden = True
        _save(sid, ("10", "own", "DoorDash"))
        assert _row(sid, "10").line == f"line:{line.id}"
        assert line.hidden is False


def test_a_name_taken_in_sales_gets_a_name_that_says_what_it_is():
    """A store that sells gift cards has a "Gift card" line in In."""
    with db_session():
        sid = _store("pa-taken")
        add_line(db.session, sid, name="Gift card", column="sales", user_id=None)
        _save(sid, ("6", "own", "Gift card"))
        assert _names(sid) == ["Gift card", "Gift card payments"]
        # Saved again: the same line.
        assert _save(sid, ("6", "own", "Gift card")) == []
        assert _names(sid) == ["Gift card", "Gift card payments"]


def test_an_own_line_needs_a_name():
    with db_session():
        sid = _store("pa-noname")
        with pytest.raises(StoreBookError, match="Give payment type 6 a name"):
            save_payment_types(db.session, sid, [
                {"code": "6", "place": "own", "name": "  "},
            ], user_id=None)
        db.session.rollback()


def test_the_line_follows_the_payment_types_name():
    with db_session():
        sid = _store("pa-rename")
        _save(sid, ("6", "own", "Gift crd"))
        key = _row(sid, "6").line
        _save(sid, ("6", "own", "Gift card"))
        assert _row(sid, "6").line == key and _names(sid) == ["Gift card"]
        # Shared: the other one keeps the line, this one gets its own.
        _save(sid, ("9", "own", "Gift card"))
        _save(sid, ("9", "own", "Coupon"))
        assert _row(sid, "6").line == key
        assert _names(sid) == ["Coupon", "Gift card"]
        # A line a person called something else stays the number's.
        db.session.get(StoreBookLine, int(key.split(":")[1])).name = "Vouchers"
        db.session.commit()
        _save(sid, ("6", "own", "Gift cards"))
        assert _row(sid, "6").line == key
        assert _names(sid) == ["Coupon", "Vouchers"]


def test_an_empty_line_goes_when_its_payment_type_leaves():
    with db_session():
        sid = _store("pa-leave")
        _setup_departments(sid)
        _save(sid, ("77", "own", "Coupon"))
        done = _save(sid, ("77", "card", "Coupon"))
        assert "daily book line 'Coupon' deleted (empty)" in done
        assert _names(sid) == [] and _row(sid, "77").line is None
        # One with the register's money on a day stays.
        _save(sid, ("6", "own", "Coupon"))
        _seed_reports(sid)
        pull_register_day(db.session, get_or_create_entry(db.session, sid, DAY))
        _save(sid, ("6", "card", "Coupon"))
        assert _names(sid) == ["Coupon"]
        figures = register_day(db.session, sid, DAY)
        assert figures.values["cards"] == 55_500


def test_a_line_with_a_payment_type_on_it_cannot_be_deleted():
    with db_session():
        sid = _store("pa-inuse")
        _flag_on(sid)
        _save(sid, ("6", "own", "Coupon"))
        with pytest.raises(StoreBookError, match="Payment types on 'Coupon': Coupon"):
            delete_line(db.session, sid, _row(sid, "6").line)


def _msm(sid, code, sub, modifier, cents, seq):
    db.session.add(PosMiscSummaryMovement(
        **_header(sid, seq), summary_code=code, summary_sub_code=sub,
        summary_sub_code_modifier=modifier, summary_amount_cents=cents,
    ))
    db.session.commit()


def _pay(sid, code, cents):
    """Change what one payment number took on the day close."""
    db.session.query(PosMiscSummaryMovement).filter_by(
        store_id=sid, summary_code="sales", summary_sub_code="MOP",
        summary_sub_code_modifier=code,
    ).one().summary_amount_cents = cents
    db.session.commit()


def _seeded(slug):
    sid = _store(slug)
    _setup_departments(sid)
    _seed_reports(sid)
    return sid


def test_house_account_is_the_number_never_the_registers_total():
    with db_session():
        sid = _seeded("pa-house")
        # Passport sends the total in two rows: proprietary and store.
        _msm(sid, "methodOfPaymentTotals", "houseAccount", None, 0, 300)
        _msm(sid, "methodOfPaymentTotals", "houseAccount", None, 2_500, 301)
        assert "house_account" in off_lines(db.session, sid)
        # Switched on with no number on it: a line a person types.
        update_line(db.session, sid, "house_account", hidden=False, user_id=None)
        assert "house_account" not in register_day(db.session, sid, DAY).values
        assert "house_account" not in register_lines(db.session, sid)
        update_line(db.session, sid, "house_account", hidden=True, user_id=None)
        done = _save(sid, ("6", "house", "Local account"))
        assert "daily book line house_account: on" in done
        assert register_day(db.session, sid, DAY).values["house_account"] == 500


def test_a_car_wash_paid_at_the_pump_is_in_gas_pos_cards():
    """The register's outside fuel total has no car wash in it (its
    outsideWashSales is a row of its own), the payment number has."""
    with db_session():
        sid = _seeded("pa-wash")
        _msm(sid, "totalizer", "sales", "outsideWashSales", 1_000, 300)
        _pay(sid, "202", 35_000)
        assert register_day(db.session, sid, DAY).values["gas_pos_cards"] == 55_000


def test_a_pump_number_put_on_cards_is_counted_once():
    """Two lines swap money; what is in Out stays the same."""
    with db_session():
        sid = _seeded("pa-swap")
        before = register_day(db.session, sid, DAY).values
        _save(sid, ("202", "card", "Pump credit"))
        after = register_day(db.session, sid, DAY).values
        assert (after["cards"], after["gas_pos_cards"]) == (89_000, 20_000)
        assert after["cards"] + after["gas_pos_cards"] == (
            before["cards"] + before["gas_pos_cards"])


def test_pump_numbers_nobody_placed_are_named_not_guessed():
    with db_session():
        sid = _seeded("pa-unset")
        entry = _take(sid)
        assert get_cents(entry, "gas_pos_cards") == 54_000
        # Deleted before the register ever sent them.
        for row in db.session.query(StorePaymentType).filter(
            StorePaymentType.store_id == sid,
            StorePaymentType.code.in_(("202", "203")),
        ):
            row.place = "removed"
        db.session.commit()
        figures = register_day(db.session, sid, DAY)
        assert figures.values["gas_pos_cards"] == 0
        assert {i.code for i in figures.unplaced} == {"6", "202", "203"}
        # Named again, the day has the money back.
        _save(sid, ("202", "pump", ""), ("203", "pump", ""))
        assert register_day(db.session, sid, DAY).values["gas_pos_cards"] == 54_000


def test_a_pump_number_switches_the_line_back_on():
    with db_session():
        sid = _store("pa-pumpoff")
        update_line(db.session, sid, "gas_pos_cards", hidden=True, user_id=None)
        done = _save(sid, ("205", "pump", "Pump gift card"))
        assert "daily book line gas_pos_cards: on" in done
        assert "gas_pos_cards" not in off_lines(db.session, sid)


def test_a_number_typed_by_mistake_is_deleted():
    with db_session():
        sid = _store("pa-del")
        _seed_reports(sid)
        _save(sid, ("88", "own", "Coupon"), ("6", "card", "EBT"))
        assert delete_payment_type(db.session, sid, "88") == [
            "payment type 88 (Coupon) deleted",
            "daily book line 'Coupon' deleted (empty)",
        ]
        db.session.commit()
        assert "88" not in [r["code"] for r in payment_type_rows(db.session, sid)]
        assert _names(sid) == []
        with pytest.raises(StoreBookError, match="has sent payment type 6"):
            delete_payment_type(db.session, sid, "6")
        with pytest.raises(PaymentTypeNotFound):
            delete_payment_type(db.session, sid, "99")


def test_the_page_adds_and_deletes(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        _setup_departments(test_store_id)
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    r = client.put(URL, headers=h, json={"payment_types": [
        {"code": "55", "place": "own", "name": "DoorDash"},
    ]})
    assert r.status_code == 200, r.text
    row = next(p for p in r.json()["payment_types"] if p["code"] == "55")
    assert row["place"] == "own"
    # Named among the lines, and among what the register fills.
    assert next(x for x in r.json()["lines"]
                if x["key"] == row["line"])["name"] == "DoorDash"
    fixed = next(f for f in r.json()["fixed"] if f["line"] == row["line"])
    assert (fixed["source"], fixed["detail"]) == ("payment_types", "55")

    assert client.put(URL, headers=h, json={"payment_types": [
        {"code": "56", "place": "own", "name": ""},
    ]}).status_code == 422

    url = "/api/v2/storebook/payment-types/55"
    assert client.delete(url, headers=h).status_code == 403
    give_admin_boxes(test_store_id, "chart_of_accounts.delete")
    gone = client.delete(url, headers=h)
    assert gone.status_code == 200, gone.text
    assert "55" not in [p["code"] for p in gone.json()["payment_types"]]
    assert client.delete(url, headers=h).status_code == 404
    with db_session():
        assert any(
            "payment type 55 (DoorDash) deleted" in a.summary
            for a in db.session.query(OperatorAuditLog).filter_by(
                target_type="store_book_account"))
        _seed_reports(test_store_id)
    assert client.delete(
        "/api/v2/storebook/payment-types/6", headers=h).status_code == 404
    assert client.delete(
        "/api/v2/storebook/payment-types/3", headers=h).status_code == 409


def test_another_store_and_a_person_without_the_box(client, test_store_id):
    give_admin_boxes(test_store_id, "chart_of_accounts.delete")
    from tests.conftest import make_employee_client
    with db_session():
        _flag_on(test_store_id)
        other = _store("pa-other")
        _save(other, ("55", "card", "Theirs"))
    h = _h(login_admin(client, test_store_id))
    assert client.delete(
        "/api/v2/storebook/payment-types/55", headers=h).status_code == 404
    with db_session():
        assert _row(other, "55").name == "Theirs"
    ec, jwt = make_employee_client(test_store_id)
    assert ec.delete(
        "/api/v2/storebook/payment-types/55", headers=_h(jwt)).status_code == 403


def _take(sid):
    entry = get_or_create_entry(db.session, sid, DAY)
    pull_register_day(db.session, entry)
    db.session.commit()
    return entry


def _add(client, h, code, place, name, **more):
    return client.put(URL, headers=h, json={"payment_types": [
        {"code": code, "place": place, "name": name, **more}]})


def test_a_number_the_register_never_sent_moves_no_day(client, test_store_id):
    """Typed by mistake or not used yet: nothing on a day already
    taken moves."""
    sid = test_store_id
    with db_session():
        _setup_departments(sid)
        _flag_on(sid)
        _seed_reports(sid)
        entry = _take(sid)
        cards = get_cents(entry, "cards")
        # A choice that reaches a taken day only when it is opened.
        _save(sid, ("3", "none", "Credit"))
    h = _h(login_admin(client, sid))
    assert _add(client, h, "88", "house", "House").status_code == 200
    with db_session():
        entry = get_or_create_entry(db.session, sid, DAY)
        assert get_cents(entry, "house_account") == 0
        assert get_cents(entry, "cards") == cards


def test_a_first_answer_still_fills_the_days_that_have_the_number(
    client, test_store_id,
):
    sid = test_store_id
    with db_session():
        _setup_departments(sid)
        _flag_on(sid)
        _seed_reports(sid)
        db.session.query(StorePaymentType).filter_by(
            store_id=sid, code="6").delete()
        _take(sid)
    h = _h(login_admin(client, sid))
    assert _add(client, h, "6", "own", "Gift card").status_code == 200
    with db_session():
        entry = get_or_create_entry(db.session, sid, DAY)
        assert get_cents(entry, _row(sid, "6").line) == 500


def test_a_mistake_leaves_no_line_on_days_already_taken():
    with db_session():
        sid = _store("pa-zero")
        _setup_departments(sid)
        _seed_reports(sid)
        _save(sid, ("88", "own", "Coupn"))
        key = _row(sid, "88").line
        entry = _take(sid)                       # the register's 0.00 on it
        assert originals_for(entry)[key] == 0
        assert "daily book line 'Coupn' deleted (empty)" in (
            delete_payment_type(db.session, sid, "88"))
        db.session.commit()
        db.session.expire_all()
        assert _names(sid) == []
        assert key not in originals_for(entry)


def test_adding_never_changes_one_that_is_there(client, test_store_id):
    """Two people with the page open add the same number."""
    with db_session():
        _setup_departments(test_store_id)
        _flag_on(test_store_id)
    h = _h(login_admin(client, test_store_id))
    assert _add(client, h, "55", "own", "Gift card", add=True).status_code == 200
    second = _add(client, h, "55", "cash", "Checks", add=True)
    assert second.status_code == 422
    assert "55 is in the list already" in second.json()["detail"]
    with db_session():
        assert (_row(test_store_id, "55").name, _row(test_store_id, "55").place) == (
            "Gift card", "own")


def test_a_line_a_person_added_stays_when_its_number_leaves():
    with db_session():
        sid = _store("pa-byhand")
        add_line(db.session, sid, name="DoorDash", column="tenders", user_id=None)
        _save(sid, ("55", "own", "DoorDash"))
        _save(sid, ("55", "card", "DoorDash"))
        assert _names(sid) == ["DoorDash"]


def test_a_spelling_put_right_keeps_the_money_on_one_line():
    with db_session():
        sid = _store("pa-spell")
        _save(sid, ("6", "own", "Gift crd"), ("9", "own", "Gift crd"))
        key = _row(sid, "6").line
        # Both at once: the line is renamed, not made anew.
        _save(sid, ("6", "own", "Gift card"), ("9", "own", "Gift card"))
        assert (_row(sid, "6").line, _row(sid, "9").line) == (key, key)
        assert _names(sid) == ["Gift card"]
        # Two that swap names each go to the other's line.
        _save(sid, ("51", "own", "Aaa"), ("52", "own", "Bbb"))
        a, b = _row(sid, "51").line, _row(sid, "52").line
        _save(sid, ("51", "own", "Bbb"), ("52", "own", "Aaa"))
        assert (_row(sid, "51").line, _row(sid, "52").line) == (b, a)

        other = _store("pa-spell-in")
        add_line(db.session, other, name="Coupon", column="sales", user_id=None)
        _save(other, ("6", "own", "Coupn"))
        key = _row(other, "6").line
        _save(other, ("6", "own", "Coupon"))
        assert _row(other, "6").line == key
        assert _names(other) == ["Coupon", "Coupon payments"]


def test_a_line_that_comes_back_is_in_the_log():
    with db_session():
        sid = _store("pa-log")
        line = add_line(db.session, sid, name="DoorDash", column="tenders",
                        user_id=None)
        line.hidden = True
        assert "daily book line 'DoorDash': brought back" in _save(
            sid, ("55", "own", "DoorDash"))


@pytest.mark.parametrize("name", ["House account", "ebt", "Cards"])
def test_an_own_line_is_never_called_like_a_built_in_one(name):
    with db_session():
        sid = _store("pa-builtin-" + name[:3].lower())
        with pytest.raises(StoreBookError, match="Choose that kind of payment"):
            _save(sid, ("6", "own", name))
        db.session.rollback()
