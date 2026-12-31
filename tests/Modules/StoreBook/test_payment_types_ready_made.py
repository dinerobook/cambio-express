"""Every store starts with the six usual Passport payment numbers set up
(owner, 2026-12-28: "haar store k liya uper wala hi kardo but agar usko
edit karna ho toh kar sake aur delete ki permission ho toh delete bhi
kar sake").

Each test is a row of ``api/Modules/StoreBook/SCENARIOS.md``.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from api.Modules.PosImport.Models import PosMiscSummaryMovement
from api.Modules.StoreBook.Models import StoreBookLine, StorePaymentType
from api.Modules.StoreBook.Services import (
    StoreBookError, entry_for_reading, get_cents, get_or_create_entry,
    set_lock,
)
from api.Modules.StoreBook.Services.accounts import overview
from api.Modules.StoreBook.Services.lines import (
    layout_for, off_lines, own_lines, update_line,
)
from api.Modules.StoreBook.Services.payment_types import (
    PaymentTypeNotFound, delete_payment_type, payment_places,
    payment_type_rows, save_payment_types, unplaced_summary,
)
from api.Modules.StoreBook.Services.register_day import (
    is_pending, pull_register_day, register_day, register_lines,
    take_register_days,
)
from tests._app import db, db_session
from tests._modules import give_admin_boxes
from tests.conftest import login_admin
from tests.Modules.StoreBook.test_register_day import (
    DAY, _flag_on, _header, _seed_reports, _setup_departments, _store,
)

URL = "/api/v2/storebook/accounts"
SIX = {
    "1": ("Cash", "cash"), "3": ("Credit card", "card"),
    "4": ("Debit card", "card"), "8": ("EBT Food", "ebt"),
    "202": ("Pump credit", "pump"), "203": ("Pump debit", "pump"),
}
EBT_CENTS = 1_250


def _new_store(slug):
    """A store that never said anything about payments; its register's
    departments are set up, as the day needs them."""
    sid = _store(slug)
    _setup_departments(sid)
    db.session.query(StorePaymentType).filter_by(store_id=sid).delete()
    _flag_on(sid)
    db.session.commit()
    return sid


def _pays(sid, code, cents, *, day=DAY, seq=400):
    """The register's money under one payment number that day."""
    db.session.add(PosMiscSummaryMovement(
        **_header(sid, seq, day=day), summary_code="sales",
        summary_sub_code="MOP", summary_sub_code_modifier=code,
        summary_amount_cents=cents,
    ))
    db.session.commit()


def _close_with_the_six(sid):
    """The day's reports, the seeded unknown number 6 sent as EBT."""
    _seed_reports(sid)
    row = db.session.query(PosMiscSummaryMovement).filter_by(
        store_id=sid, summary_code="sales", summary_sub_code="MOP",
        summary_sub_code_modifier="6",
    ).one()
    row.summary_sub_code_modifier = "8"
    row.summary_amount_cents = EBT_CENTS
    db.session.commit()


def _save(sid, *items):
    done = save_payment_types(db.session, sid, [
        {"code": c, "place": p, "name": n} for c, p, n in items
    ], user_id=None)
    db.session.commit()
    return done


def _delete(sid, code):
    done = delete_payment_type(db.session, sid, code)
    db.session.commit()
    return done


def _list(sid):
    return {r["code"]: (r["name"], r["place"])
            for r in payment_type_rows(db.session, sid)}


def _stored(sid):
    return db.session.query(StorePaymentType).filter_by(store_id=sid).count()


def _boxes(sid, day=DAY):
    entry = get_or_create_entry(db.session, sid, day)
    return {f["key"] for column in layout_for(db.session, sid, entry)
            for section in column["sections"] for f in section["fields"]}


def test_a_new_store_has_the_six():
    with db_session():
        sid = _store("rm-new")
        _flag_on(sid)
        rows = payment_type_rows(db.session, sid)
        assert [r["code"] for r in rows] == ["1", "3", "4", "8", "202", "203"]
        assert _list(sid) == SIX
        assert {r["code"]: r["line"] for r in rows} == {
            "1": None, "3": "cards", "4": "cards", "8": "ebt",
            "202": "gas_pos_cards", "203": "gas_pos_cards",
        }
        assert all(r["last_date"] is None for r in rows)
        fixed = {f["line"]: f["detail"] for f in overview(db.session, sid)["fixed"]}
        assert (fixed["cards"], fixed["gas_pos_cards"]) == ("3, 4", "202, 203")
        # Read, never written.
        db.session.commit()
        assert _stored(sid) == 0
        assert db.session.query(StoreBookLine).filter_by(store_id=sid).count() == 0


def test_the_first_day_close_lands_whole():
    with db_session():
        sid = _new_store("rm-first")
        _close_with_the_six(sid)
        figures = register_day(db.session, sid, DAY)
        assert figures.ready and figures.unplaced == []
        assert figures.values["cards"] == 55_000
        assert figures.values["gas_pos_cards"] == 54_000
        assert figures.values["ebt"] == EBT_CENTS
        assert unplaced_summary(
            db.session, sid, DAY + timedelta(days=1)) == (0, None)
        # And on the sheet, with nobody opening the payment page.
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, "ebt") == EBT_CENTS
        assert get_cents(entry, "cards") == 55_000


def test_the_ebt_line_is_there_while_a_number_is_on_it():
    """Not by what the register sent: the box is there from the start,
    with the register's 0.00 on a day without EBT."""
    with db_session():
        sid = _new_store("rm-ebt")
        assert "ebt" in _boxes(sid)
        _seed_reports(sid)
        assert "ebt" in register_lines(db.session, sid)
        assert register_day(db.session, sid, DAY).values["ebt"] == 0
        _pays(sid, "8", EBT_CENTS)
        assert register_day(db.session, sid, DAY).values["ebt"] == EBT_CENTS
        # The two that start off have no number, so no box.
        assert {"house_account", "loyalty_rewards"} <= off_lines(db.session, sid)
        assert not {"house_account", "loyalty_rewards"} & _boxes(sid)
        # Deleted before the register sent it: its empty box goes too.
        other = _new_store("rm-ebt-other")
        _save(other, ("8", "own", "Gift card"))
        _save(other, ("8", "ebt", "EBT Food"))
        assert "ebt" in _boxes(other)
        _delete(other, "8")
        assert "ebt" not in _boxes(other)
        assert "ebt" not in register_lines(db.session, other)
        assert "ebt" in _boxes(sid)


def test_a_close_sent_again_without_ebt_empties_the_box():
    """The register corrects itself: 12.50 was a credit card, not EBT.
    Left on both, Out was 12.50 too high and nothing asked for it."""
    with db_session():
        sid = _new_store("rm-again-sent")
        _seed_reports(sid)
        _pays(sid, "8", EBT_CENTS)
        assert take_register_days(db.session, sid, [DAY]) == [DAY]
        db.session.commit()
        entry = get_or_create_entry(db.session, sid, DAY)
        assert (get_cents(entry, "ebt"), get_cents(entry, "cards")) == (
            EBT_CENTS, 55_000)

        db.session.query(PosMiscSummaryMovement).filter_by(
            store_id=sid, summary_sub_code_modifier="8",
        ).update({"summary_sub_code_modifier": "3"})
        db.session.commit()
        assert is_pending(entry, register_day(db.session, sid, DAY))
        assert take_register_days(db.session, sid, [DAY]) == [DAY]
        db.session.commit()
        assert (get_cents(entry, "ebt"), get_cents(entry, "cards")) == (
            0, 55_000 + EBT_CENTS)


def test_a_line_switched_off_keeps_only_what_the_register_still_says():
    with db_session():
        sid = _new_store("rm-off-sent")
        _seed_reports(sid)
        _pays(sid, "8", EBT_CENTS)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        update_line(db.session, sid, "ebt", hidden=True, user_id=None)
        db.session.commit()
        # Switched off: the day already filled keeps its money.
        assert not is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        assert get_cents(entry, "ebt") == EBT_CENTS
        # Sent again, the money under 3 now: not on both.
        db.session.query(PosMiscSummaryMovement).filter_by(
            store_id=sid, summary_sub_code_modifier="8",
        ).update({"summary_sub_code_modifier": "3"})
        db.session.commit()
        assert is_pending(entry, register_day(db.session, sid, DAY))
        pull_register_day(db.session, entry)
        db.session.commit()
        assert (get_cents(entry, "ebt"), get_cents(entry, "cards")) == (
            0, 55_000 + EBT_CENTS)
        assert not is_pending(entry, register_day(db.session, sid, DAY))


def test_a_line_that_comes_later_has_nothing_for_an_old_day():
    """A locked day said "The register has numbers this day has not
    taken" for the 0.00 of a line it never had."""
    with db_session():
        sid = _new_store("rm-later")
        _delete(sid, "8")
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        set_lock(db.session, entry, locked=True, user_id=None)
        db.session.commit()
        _save(sid, ("8", "ebt", "EBT Food"))
        figures = register_day(db.session, sid, DAY)
        assert figures.values["ebt"] == 0
        assert not is_pending(entry, figures)
        # Money there is news.
        _pays(sid, "8", EBT_CENTS)
        assert is_pending(entry, register_day(db.session, sid, DAY))
        # And a day never taken waits, also when every figure is 0.
        for row in db.session.query(PosMiscSummaryMovement).filter_by(store_id=sid):
            row.summary_amount_cents = 0
        figures = register_day(db.session, sid, DAY)
        figures.values = {line: 0 for line in figures.values}
        figures.counts = {}
        fresh = entry_for_reading(db.session, sid, DAY + timedelta(days=9))
        assert is_pending(fresh, figures)


def test_a_number_that_leaves_a_line_is_no_news_for_an_old_day():
    """A store without EBT deletes 8: its days hold a recorded 0.00 for
    EBT, and a locked one has nothing to take."""
    with db_session():
        sid = _new_store("rm-left")
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        assert "ebt" in {o.field_key for o in entry.originals}
        set_lock(db.session, entry, locked=True, user_id=None)
        db.session.commit()
        _delete(sid, "8")
        assert not is_pending(entry, register_day(db.session, sid, DAY))
        # The empty box goes from that day too.
        assert "ebt" not in _boxes(sid)
        # A line that held money and is gone is news.
        _save(sid, ("3", "none", "Check"), ("4", "none", "Check 2"))
        assert is_pending(entry, register_day(db.session, sid, DAY))


def test_an_own_line_named_ebt_from_before_is_not_doubled():
    """Typed by hand until the register's day close was switched on: the
    built-in EBT stays off and the day names its money, till the store's
    own is deleted."""
    from api.Modules.StoreBook.Services import (
        StoreBookError, get_or_create_entry, set_cents,
    )
    from api.Modules.StoreBook.Services.lines import add_line, delete_line
    from api.Modules.StoreBook.Services.payment_types import check_line_name
    with db_session():
        sid = _new_store("rm-own-ebt")
        own = add_line(
            db.session, sid, name="EBT", column="tenders", user_id=None)
        db.session.commit()
        _close_with_the_six(sid)
        assert "ebt" in off_lines(db.session, sid)
        figures = register_day(db.session, sid, DAY)
        assert "ebt" not in figures.values
        assert [(i.kind, i.code, i.amount_cents) for i in figures.unplaced] == [
            ("line", "ebt", EBT_CENTS)]
        # Never both: the page's switch says what to do first.
        with pytest.raises(StoreBookError, match="Your store has added a field"):
            check_line_name(db.session, sid, key="ebt", switch_on=True)
        # Its own one deleted, with money on an old day or without: filled.
        key = f"line:{own.id}"
        old = get_or_create_entry(db.session, sid, DAY - timedelta(days=9))
        set_cents(old, key, 500)
        db.session.commit()
        delete_line(db.session, sid, key)
        assert register_day(db.session, sid, DAY).values["ebt"] == EBT_CENTS
        update_line(db.session, sid, key, hidden=False, user_id=None)
        assert "ebt" not in register_day(db.session, sid, DAY).values
        set_cents(old, key, 0)
        db.session.commit()
        delete_line(db.session, sid, key)
        db.session.commit()
        assert register_day(db.session, sid, DAY).values["ebt"] == EBT_CENTS
        # One of that name in In is other money.
        add_line(db.session, sid, name="EBT", column="sales", user_id=None)
        assert "ebt" not in off_lines(db.session, sid)


def test_a_store_without_the_register_feed_has_none_of_them():
    """The register's day close is off for it: the sheet is typed by
    hand, and there is no Chart of accounts to change a number on."""
    from api.Modules.Billing.Models import StoreFeatureOverride
    with db_session():
        sid = _new_store("rm-nofeed")
        db.session.query(StoreFeatureOverride).filter_by(store_id=sid).delete()
        db.session.commit()
        _close_with_the_six(sid)
        assert payment_places(db.session, sid) == {}
        assert "ebt" not in _boxes(sid)


def test_the_first_own_answer_moves_the_days_taken(client, test_store_id):
    """3 is a house account here: the days taken as a card follow at
    once, also when it got a new name first; a second change waits until
    the day is opened."""
    sid = test_store_id
    with db_session():
        _setup_departments(sid)
        db.session.query(StorePaymentType).filter_by(store_id=sid).delete()
        _flag_on(sid)
        _seed_reports(sid)
        take_register_days(db.session, sid, [DAY])
        db.session.commit()
    h = {"Authorization": f"Bearer {login_admin(client, sid)}"}

    def after(place):
        r = client.put(URL, headers=h, json={"payment_types": [
            {"code": "3", "place": place, "name": "Local"}]})
        assert r.status_code == 200, r.text
        with db_session():
            entry = get_or_create_entry(db.session, sid, DAY)
            return get_cents(entry, "cards"), get_cents(entry, "house_account")

    with db_session():
        entry = get_or_create_entry(db.session, sid, DAY)
        assert get_cents(entry, "cards") == 55_000
    assert after("card") == (55_000, 0)
    assert after("house") == (25_000, 30_000)
    assert after("card") == (25_000, 30_000)
    client.post(f"/api/v2/storebook/{DAY.isoformat()}/register", headers=h)
    with db_session():
        entry = get_or_create_entry(db.session, sid, DAY)
        assert get_cents(entry, "cards") == 55_000


def test_answering_a_deleted_one_fills_the_days_that_waited(client, test_store_id):
    """8 was deleted, the register sent it after all, and the day was
    filled without it: the answer puts it there, nobody opens the day."""
    sid = test_store_id
    with db_session():
        _setup_departments(sid)
        db.session.query(StorePaymentType).filter_by(store_id=sid).delete()
        _flag_on(sid)
        _delete(sid, "8")
        _seed_reports(sid)
        _pays(sid, "8", EBT_CENTS)
        assert take_register_days(db.session, sid, [DAY]) == [DAY]
        db.session.commit()
        assert get_cents(get_or_create_entry(db.session, sid, DAY), "ebt") == 0
    h = {"Authorization": f"Bearer {login_admin(client, sid)}"}
    r = client.put(URL, headers=h, json={"payment_types": [
        {"code": "8", "place": "ebt", "name": "EBT Food"}]})
    assert r.status_code == 200, r.text
    with db_session():
        assert get_cents(
            get_or_create_entry(db.session, sid, DAY), "ebt") == EBT_CENTS


def test_a_second_line_named_ebt_is_refused(client, test_store_id):
    """Typed there and filled on the built-in one, EBT counted twice."""
    with db_session():
        _flag_on(test_store_id)
    give_admin_boxes(test_store_id, "custom_fields.update")
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    url = "/api/v2/storebook/lines"
    r = client.post(url, headers=h, json={"name": " ebt ", "column": "tenders"})
    assert r.status_code == 422
    assert r.json()["detail"] == "There is already a field named 'EBT'."
    # One its Daily book does not show is free, and so is another name.
    for name in ("House account", "EBT cash"):
        r = client.post(url, headers=h, json={"name": name, "column": "tenders"})
        assert r.status_code == 200, r.text
    # In In it is other money: a customer paying back a card sale.
    r = client.post(url, headers=h, json={"name": "Cards", "column": "sales"})
    assert r.status_code == 200, r.text
    # Not by a new name either; one called so from before keeps it.
    with db_session():
        house, cash = (
            f"line:{x.id}" for x in own_lines(db.session, test_store_id)
            if x.column == "tenders")
        old = StoreBookLine(store_id=test_store_id, name="EBT", column="tenders")
        db.session.add(old)
        db.session.commit()
        old = f"line:{old.id}"
    for key, name, status in (
        (cash, "EBT", 422), (cash, "EBT by hand", 200),
        (house, "House account", 200), (old, "EBT", 200), (old, "Food", 200),
        (old, "EBT", 422),      # the built-in one shows again
    ):
        r = client.patch(f"{url}/{key}", headers=h, json={"name": name})
        assert r.status_code == status, (key, name, r.text)


def test_a_store_that_switches_ebt_off_keeps_it_off():
    with db_session():
        sid = _new_store("rm-off")
        _close_with_the_six(sid)
        assert update_line(
            db.session, sid, "ebt", hidden=True, user_id=None) == "ebt: off"
        db.session.commit()
        assert "ebt" in off_lines(db.session, sid)
        figures = register_day(db.session, sid, DAY)
        assert "ebt" not in figures.values
        assert [(i.kind, i.code, i.amount_cents) for i in figures.unplaced] == [
            ("line", "ebt", EBT_CENTS)]
        # Off twice says nothing; on again fills it again.
        assert update_line(
            db.session, sid, "ebt", hidden=True, user_id=None) == ""
        assert update_line(
            db.session, sid, "ebt", hidden=False, user_id=None) == "ebt: on"
        db.session.commit()
        assert register_day(db.session, sid, DAY).values["ebt"] == EBT_CENTS


def test_a_store_changes_one_for_itself_only():
    with db_session():
        sid, other = _new_store("rm-mine"), _new_store("rm-theirs")
        assert _save(sid, ("3", "none", "Check")) == [
            "payment type 3 (Check): card -> none"]
        assert _list(sid) == {**SIX, "3": ("Check", "none")}
        assert _list(other) == SIX
        _close_with_the_six(sid)
        assert register_day(db.session, sid, DAY).values["cards"] == 25_000


def test_a_new_name_keeps_the_kind_and_the_line():
    with db_session():
        sid = _new_store("rm-name")
        _save(sid, ("8", "ebt", "SNAP"))
        assert _list(sid)["8"] == ("SNAP", "ebt")
        _close_with_the_six(sid)
        assert register_day(db.session, sid, DAY).values["ebt"] == EBT_CENTS
        # Switched off by the store: a new name does not bring it back.
        update_line(db.session, sid, "ebt", hidden=True, user_id=None)
        assert _save(sid, ("8", "ebt", "Food stamps")) == [
            "payment type 8 (Food stamps): ebt -> ebt"]
        assert "ebt" in off_lines(db.session, sid)


def test_saving_one_as_it_is_writes_nothing():
    with db_session():
        sid = _new_store("rm-same")
        assert _save(sid, ("3", "card", "Credit card")) == []
        assert _stored(sid) == 0
        # Changed and changed back: the store's own answer from then on.
        _save(sid, ("3", "none", "Credit card"))
        _save(sid, ("3", "card", "Credit card"))
        assert _list(sid) == SIX


def test_ebt_made_a_gift_card_leaves_the_ebt_line():
    with db_session():
        sid = _new_store("rm-gift")
        _close_with_the_six(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        db.session.commit()
        assert get_cents(entry, "ebt") == EBT_CENTS

        done = _save(sid, ("8", "own", "Gift card"))
        assert "new daily book line 'Gift card' (tenders)" in done
        line = f"line:{own_lines(db.session, sid)[-1].id}"
        assert "ebt" in off_lines(db.session, sid)
        # The day taken before moves when it is opened: once, not twice.
        pull_register_day(db.session, entry)
        db.session.commit()
        assert (get_cents(entry, "ebt"), get_cents(entry, line)) == (0, EBT_CENTS)
        assert "ebt" not in _boxes(sid)
        # And back.
        _save(sid, ("8", "ebt", "EBT Food"))
        pull_register_day(db.session, entry)
        assert get_cents(entry, "ebt") == EBT_CENTS


def test_the_stores_own_answers_win():
    with db_session():
        sid = _new_store("rm-own")
        db.session.add_all([
            StorePaymentType(store_id=sid, code="3", place="none", name="Check"),
            StorePaymentType(store_id=sid, code="11", place="card", name="Amex"),
        ])
        db.session.commit()
        assert _list(sid) == {
            **SIX, "3": ("Check", "none"), "11": ("Amex", "card")}


def test_a_deleted_one_stays_gone():
    with db_session():
        sid = _new_store("rm-del")
        assert _delete(sid, "203") == ["payment type 203 (Pump debit) deleted"]
        left = {c: v for c, v in SIX.items() if c != "203"}
        assert _list(sid) == left
        _save(sid, ("4", "card", "Debit"))
        assert _list(sid) == {**left, "4": ("Debit", "card")}
        with pytest.raises(PaymentTypeNotFound):
            delete_payment_type(db.session, sid, "203")
        # One the store had changed goes the same way, with its line.
        _save(sid, ("8", "own", "Gift card"))
        assert _delete(sid, "8") == [
            "payment type 8 (Gift card) deleted",
            "daily book line 'Gift card' deleted (empty)",
        ]
        assert "8" not in _list(sid)
        # A store's own number leaves no row behind.
        _save(sid, ("77", "none", "Old coupon"))
        before = _stored(sid)
        _delete(sid, "77")
        assert _stored(sid) == before - 1


def test_a_deleted_one_the_register_sends_is_asked_for():
    with db_session():
        sid = _new_store("rm-back")
        _delete(sid, "8")
        _close_with_the_six(sid)
        assert _list(sid)["8"] == ("", None)
        figures = register_day(db.session, sid, DAY)
        assert [(i.code, i.amount_cents) for i in figures.unplaced] == [
            ("8", EBT_CENTS)]
        assert "ebt" not in figures.values and "ebt" not in _boxes(sid)
        assert unplaced_summary(
            db.session, sid, DAY + timedelta(days=1)) == (1, DAY)


def test_a_deleted_one_can_be_added_again():
    with db_session():
        sid = _new_store("rm-again")
        _delete(sid, "8")
        save_payment_types(db.session, sid, [
            {"code": "8", "place": "house", "name": "Local", "add": True},
        ], user_id=None)
        db.session.commit()
        assert _list(sid)["8"] == ("Local", "house")
        assert "house_account" not in off_lines(db.session, sid)


def test_one_the_register_sent_is_not_deleted():
    with db_session():
        sid = _new_store("rm-sent")
        _close_with_the_six(sid)
        for code in SIX:
            with pytest.raises(StoreBookError, match=f"has sent payment type {code}"):
                delete_payment_type(db.session, sid, code)
        assert _list(sid) == SIX


def test_deleting_needs_the_box(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        _setup_departments(test_store_id)
        db.session.query(StorePaymentType).delete()
        _flag_on(test_store_id)
        db.session.commit()
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    assert [r["code"] for r in client.get(URL, headers=h).json()["payment_types"]] == list(SIX)
    url = "/api/v2/storebook/payment-types/203"
    assert client.delete(url, headers=h).status_code == 403
    give_admin_boxes(test_store_id, "chart_of_accounts.delete")
    gone = client.delete(url, headers=h)
    assert gone.status_code == 200, gone.text
    assert [r["code"] for r in gone.json()["payment_types"]] == [
        "1", "3", "4", "8", "202"]
    assert client.delete(url, headers=h).status_code == 404
    with db_session():
        row = db.session.query(StorePaymentType).filter_by(code="203").one()
        assert row.updated_by is not None
        assert [a.summary for a in db.session.query(OperatorAuditLog).filter_by(
            target_type="store_book_account")] == [
            "changed the chart of accounts: payment type 203 (Pump debit) deleted"]


def test_adding_one_of_the_six_is_refused(client, test_store_id):
    with db_session():
        _flag_on(test_store_id)
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    r = client.put(URL, headers=h, json={"payment_types": [
        {"code": "3", "place": "none", "name": "Check", "add": True}]})
    assert r.status_code == 422
    assert "in the list already" in r.json()["detail"]


def test_a_locked_day_keeps_its_figures():
    with db_session():
        sid = _new_store("rm-lock")
        _seed_reports(sid)
        entry = get_or_create_entry(db.session, sid, DAY)
        pull_register_day(db.session, entry)
        set_lock(db.session, entry, locked=True, user_id=None)
        db.session.commit()
        _pays(sid, "8", EBT_CENTS)
        assert take_register_days(db.session, sid, [DAY]) == []
        assert get_cents(entry, "ebt") == 0
        set_lock(db.session, entry, locked=False, user_id=None)
        db.session.commit()
        assert take_register_days(db.session, sid, [DAY]) == [DAY]
        assert get_cents(entry, "ebt") == EBT_CENTS


def test_a_purged_store_keeps_none_of_them():
    """The number it changed and the one it deleted go with the store;
    another store's stay."""
    from api.Core.Clock import utc_now
    from api.Modules.Billing.Services import purge_expired_stores
    from api.Modules.Tenancy.Models import Store
    with db_session():
        sid, other = _new_store("rm-purge"), _new_store("rm-purge-other")
        for store_id in (sid, other):
            _save(store_id, ("3", "none", "Check"))
            _delete(store_id, "8")
            assert _stored(store_id) == 2
        store = db.session.get(Store, sid)
        store.plan = "inactive"
        store.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        purge_expired_stores(db.session)
        assert (_stored(sid), _stored(other)) == (0, 2)
