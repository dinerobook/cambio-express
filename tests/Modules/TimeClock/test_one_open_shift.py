"""One open shift per person, whatever screen it is made on.

Payroll's "New entry" without a clock out, or "Edit entry" with the
clock out emptied, left somebody who was already on the clock with two
open shifts; the Time clock then failed on every punch of theirs
(owner, 2026-12-29: "Haan, band karo").
"""
from datetime import datetime

import pytest
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from api.Modules.TimeClock import Services
from api.Modules.TimeClock.Models import TimeClockEntry
from tests._app import db, db_session
from tests.Modules.TimeClock.test_timeclock_endpoint import _login, _seed_employee

SECOND = (
    "Ali is already clocked in, since {at}. Fill in Clock out for this "
    "shift, or finish the other one first."
)


@pytest.fixture
def shop(client, test_store_id):
    """Ali and Sara, and the calls the two pages make."""
    with db_session():
        ali = _seed_employee(test_store_id, name="Ali")
        sara = _seed_employee(test_store_id, name="Sara")
    head = {"Authorization": f"Bearer {_login(client, test_store_id)}"}

    class Shop:
        def __init__(self):
            self.ali, self.sara = ali, sara

        def punch(self, what, who=ali):
            return client.post(
                f"/api/v2/timeclock/{what}",
                json={"store_employee_id": who} | (
                    {} if what.startswith("break") else {"notes": ""}
                ), headers=head,
            )

        def new_entry(self, start, end=None, who=ali):
            return client.post("/api/v2/admin/timeclock", headers=head, json={
                "store_employee_id": who, "clock_in_at": start,
                "clock_out_at": end, "notes": "",
            })

        def edit(self, entry_id, **patch):
            return client.put(
                f"/api/v2/admin/timeclock/{entry_id}", headers=head, json=patch,
            )

        def seed(self, start, end=None, who=ali):
            with db_session():
                row = TimeClockEntry(
                    store_id=test_store_id, store_employee_id=who,
                    clock_in_at=start, clock_out_at=end,
                    hours_worked=8.0 if end else None,
                )
                db.session.add(row)
                db.session.commit()
                return row.id

        def shifts(self, who=ali):
            """(id, is it open) of every shift, oldest first."""
            with db_session():
                return [
                    (r.id, r.clock_out_at is None)
                    for r in db.session.query(TimeClockEntry)
                    .filter_by(store_employee_id=who)
                    .order_by(TimeClockEntry.clock_in_at)
                ]

    return Shop()


def test_payroll_makes_no_second_open_shift(shop):
    first = shop.seed(datetime(2026, 5, 16, 14))
    r = shop.new_entry("2026-05-17T14:00:00")
    assert r.status_code == 409
    assert r.get_json()["detail"] == SECOND.format(at="2026-05-16T14:00:00")
    assert shop.shifts() == [(first, True)]
    # The Time clock goes on as if nothing happened.
    assert shop.punch("clock-out").status_code == 200
    assert shop.shifts() == [(first, False)]


def test_a_shift_with_its_end_is_added_while_they_are_on_the_clock(shop):
    now = shop.seed(datetime(2026, 5, 16, 14))
    r = shop.new_entry("2026-05-14T14:00:00", "2026-05-14T22:00:00")
    assert r.status_code == 201
    assert r.get_json()["entry"]["hours_worked"] == 8.0
    assert [is_open for _, is_open in shop.shifts()] == [False, True]
    assert shop.shifts()[1][0] == now


def test_payroll_opens_no_finished_shift_beside_an_open_one(shop):
    old = shop.seed(datetime(2026, 5, 14, 14), datetime(2026, 5, 14, 22))
    now = shop.seed(datetime(2026, 5, 16, 14))
    r = shop.edit(old, clock_out_at=None, notes="oops")
    assert r.status_code == 409
    assert r.get_json()["detail"] == SECOND.format(at="2026-05-16T14:00:00")
    assert shop.shifts() == [(old, False), (now, True)]
    with db_session():
        row = db.session.get(TimeClockEntry, old)
        assert (row.notes or "", row.hours_worked, row.adjusted) == ("", 8.0, False)


def test_the_open_shift_itself_is_still_corrected(shop):
    """The form sends the empty clock out along with the change."""
    now = shop.seed(datetime(2026, 5, 16, 14))
    r = shop.edit(now, clock_in_at="2026-05-16T13:00:00", clock_out_at=None)
    assert r.status_code == 200
    assert shop.edit(now, clock_out_at="2026-05-16T21:00:00").status_code == 200
    # Nothing is open now, so it may be opened again.
    assert shop.edit(now, clock_out_at=None).status_code == 200
    assert shop.shifts() == [(now, True)]


def test_somebody_elses_open_shift_is_no_reason(shop):
    shop.seed(datetime(2026, 5, 16, 14))
    assert shop.new_entry("2026-05-16T15:00:00", who=shop.sara).status_code == 201


def test_two_open_shifts_from_before_are_closed_one_by_one(shop):
    old = shop.seed(datetime(2026, 5, 14, 14))
    new = shop.seed(datetime(2026, 5, 16, 14))
    assert shop.punch("clock-in").status_code == 409
    # Either is still corrected on Payroll: it makes no new open shift.
    assert shop.edit(old, clock_in_at="2026-05-14T13:00:00", clock_out_at=None).status_code == 200
    assert shop.edit(old, notes="forgot to clock out").status_code == 200
    assert shop.punch("break/start").status_code == 200
    assert shop.punch("break/stop").status_code == 200
    assert shop.punch("clock-out").status_code == 200
    assert shop.shifts() == [(old, True), (new, False)]
    assert shop.punch("clock-out").status_code == 200
    assert shop.shifts() == [(old, False), (new, False)]
    assert shop.punch("clock-out").status_code == 409


@pytest.mark.parametrize("way", ["clock in", "new entry", "edit entry"])
def test_two_screens_at_the_same_moment_open_one(shop, monkeypatch, way):
    """The second screen waits on the person's row, and looks for an open
    shift only once the first has saved its own."""
    old = shop.seed(datetime(2026, 5, 14, 14), datetime(2026, 5, 14, 22))
    held = []

    def other_screen_saves_first(session, person):
        held.append(person)
        session.add(TimeClockEntry(
            store_id=session.get(TimeClockEntry, old).store_id,
            store_employee_id=person, clock_in_at=datetime(2026, 5, 16, 14),
        ))
        session.flush()

    monkeypatch.setattr(Services, "_hold_person", other_screen_saves_first)
    r = {
        "clock in": lambda: shop.punch("clock-in"),
        "new entry": lambda: shop.new_entry("2026-05-16T15:00:00"),
        "edit entry": lambda: shop.edit(old, clock_out_at=None),
    }[way]()
    assert r.status_code == 409
    assert held == [shop.ali]


def test_two_tabs_opening_the_same_shift_are_not_each_others_reason(shop, monkeypatch):
    old = shop.seed(datetime(2026, 5, 14, 14), datetime(2026, 5, 14, 22))

    def other_tab_opened_it(session, _person):
        session.query(TimeClockEntry).filter_by(id=old).update(
            {"clock_out_at": None}, synchronize_session=False,
        )

    monkeypatch.setattr(Services, "_hold_person", other_tab_opened_it)
    assert shop.edit(old, clock_out_at=None).status_code == 200
    assert shop.shifts() == [(old, True)]


def test_the_persons_row_is_locked_on_the_live_database(shop):
    """SQLite has one writer and drops the lock from the SQL; Postgres,
    where the stores are, must get it."""
    sent = []
    with db_session():
        session = Session(bind=db.session.get_bind())
        event.listen(session, "do_orm_execute", lambda s: sent.append(s.statement))
        Services._hold_person(session, shop.ali)
        session.close()
    sql = [str(q.compile(dialect=postgresql.dialect())) for q in sent]
    assert len(sql) == 1
    assert "FROM tenancy_store_employee" in sql[0]
    assert sql[0].endswith("FOR NO KEY UPDATE")
