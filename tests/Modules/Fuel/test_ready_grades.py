"""The grades every store starts with (owner, 2026-12-29: ready in
every store like the payment types; Edit for whoever may, Delete only
with its box).

Each test is a row of ``api/Modules/Fuel/SCENARIOS.md``."""
import random
from dataclasses import asdict
from datetime import date, timedelta

import pytest
from sqlalchemy import event

from api.Core.Clock import utc_now
from api.Modules.Audit.Models import OperatorAuditLog
from api.Modules.Fuel.Models import (
    FuelBlendPart, FuelDay, FuelDayLine, FuelGrade, FuelInvoiceLine,
)
from api.Modules.Fuel.Services import (
    FuelError, FuelGradeInUse, FuelGradeNotFound, add_grade, delete_grade,
    fuel_day, own_grade, save_day, update_grade,
)
from api.Modules.Fuel import Services as fuel
from api.Modules.Fuel.Services import ready_grades
from api.Modules.Fuel.Services.invoices import create_invoice
from api.Modules.Fuel.Services.ready_grades import store_grades
from tests._app import db, db_session
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin
from tests.Modules.Fuel.test_fuel_book import _fgm, _grades
from tests.Modules.Fuel.test_fuel_boxes import _person
from tests.Modules.Fuel.test_fuel_switch import _h, _new_store, _same_on_and_off
from tests.Modules.RetailPL.test_retail_pl import _day, _pl

DAY = date(2026, 11, 10)
GRADES = "/api/v2/fuel/grades"
INVOICES = "/api/v2/fuel/invoices"
THREE = [("001", "Regular", "tank"), ("002", "Plus", "blend"),
         ("003", "Super", "tank")]


def _url(day=DAY):
    return f"/api/v2/fuel/day/{day.isoformat()}"


def _rows(store_id):
    """The grades the store has in the database."""
    with db_session():
        return [
            (g.code, g.name, g.kind) for g in
            db.session.query(FuelGrade).filter_by(store_id=store_id)
            .order_by(FuelGrade.code)
        ]


def _audit(store_id):
    with db_session():
        return [
            (a.action, a.summary, a.target_id) for a in db.session.query(OperatorAuditLog)
            .filter_by(store_id=store_id, target_type="fuel_grade")
            .order_by(OperatorAuditLog.id)
        ]


class Shop:
    """A Retail store and its Admin, as sign-up leaves them."""

    def __init__(self, client, *boxes):
        self.id = _new_store("gas_station")
        if boxes:
            give_admin_boxes(self.id, *boxes)
        self.client = client
        self.h = _h(login_admin(client, self.id))

    def grades(self):
        r = self.client.get(GRADES, headers=self.h)
        assert r.status_code == 200, r.text
        return r.get_json()

    def ids(self):
        return {g["code"]: g["id"] for g in self.grades()["grades"]}

    def listed(self):
        return [(g["code"], g["name"], g["kind"]) for g in self.grades()["grades"]]

    def day(self, day=DAY):
        r = self.client.get(_url(day), headers=self.h)
        assert r.status_code == 200, r.text
        return r.get_json()

    def line(self, code, day=DAY):
        """The day's line of a grade number."""
        sheet = self.day(day)
        gid = next(g["id"] for g in sheet["grades"] if g["code"] == code)
        return next(x for x in sheet["lines"] if x["grade_id"] == gid)

    def save(self, grade_id, day=DAY, **figures):
        return self.client.patch(_url(day), headers=self.h, json={
            "lines": [{"grade_id": grade_id, **figures}],
        })

    def edit(self, grade_id, **body):
        return self.client.patch(
            f"{GRADES}/{grade_id}", headers=self.h, json=body,
        )

    def add(self, code, name, **body):
        return self.client.post(
            GRADES, headers=self.h, json={"code": code, "name": name, **body},
        )

    def delete(self, grade_id):
        return self.client.delete(f"{GRADES}/{grade_id}", headers=self.h)

    def invoice(self, *lines, invoice_id=None, number="A-1"):
        body = {
            "invoice_date": DAY.isoformat(), "payee": "Jobber",
            "invoice_no": number,
            "lines": [{"grade_id": g, "net_gallons": n, "amount_cents": c}
                      for g, n, c in lines],
        }
        if invoice_id is None:
            return self.client.post(INVOICES, headers=self.h, json=body)
        return self.client.put(
            f"{INVOICES}/{invoice_id}", headers=self.h, json=body,
        )


# ── What a new store sees ────────────────────────────────────


def test_a_new_store_has_the_three_and_nothing_is_written(client):
    shop = Shop(client)
    assert shop.listed() == THREE
    ids = shop.ids()
    plus = shop.grades()["grades"][1]
    assert plus["blend"] == [
        {"source_grade_id": ids["001"], "source_name": "Regular", "percent": 66},
        {"source_grade_id": ids["003"], "source_name": "Super", "percent": 34},
    ]
    sheet = shop.day()
    assert [x["grade_id"] for x in sheet["lines"]] == list(ids.values())
    assert sheet["totals"] == {"gallons": 0, "amount_cents": 0}
    assert client.get(INVOICES, headers=shop.h).status_code == 200
    assert _rows(shop.id) == []


def test_the_registers_gallons_find_them(client):
    shop = Shop(client)
    with db_session():
        _fgm(shop.id, DAY, {"001": [(500, 150_000)], "002": [(100, 35_000)],
                            "003": [(50, 20_000)]})
    sheet = shop.day()
    assert sheet["unset"] == []
    assert sheet["totals"] == {"gallons": 650, "amount_cents": 205_000}
    assert shop.line("001")["blend_out_gallons"] == 66
    assert shop.line("003")["blend_out_gallons"] == 34
    assert shop.grades()["register_codes"] == []
    assert _rows(shop.id) == []


# ── The first thing saved ────────────────────────────────────


def test_the_first_figure_makes_them_the_stores_own(client):
    shop, neighbour = Shop(client), Shop(client)
    before = shop.ids()
    assert shop.save(before["001"], closing_gallons=2_000).status_code == 200
    assert _rows(shop.id) == THREE
    assert _rows(neighbour.id) == []
    after = shop.ids()
    assert all(new > 0 for new in after.values())
    assert after != before
    assert shop.line("001")["closing_gallons"] == 2_000
    # Somebody's page from before still has the old ids.
    r = shop.save(before["003"], closing_gallons=900)
    assert r.status_code == 200, r.text
    assert shop.line("003")["closing_gallons"] == 900
    assert shop.line("001")["closing_gallons"] == 2_000
    assert _rows(shop.id) == THREE
    with db_session():
        assert db.session.query(FuelDayLine).filter_by(
            store_id=shop.id).count() == 2
        assert db.session.query(FuelBlendPart).filter_by(
            store_id=shop.id).count() == 2


def test_nothing_typed_keeps_them_ready_made(client):
    shop = Shop(client)
    ids = shop.ids()
    with db_session():
        _fgm(shop.id, DAY, {"001": [(500, 150_000)]})
    r = client.patch(_url(), headers=shop.h, json={"notes": "Pump 3 closed"})
    assert r.status_code == 200
    assert shop.save(ids["001"], closing_gallons=None).status_code == 200
    # The register's own figure is not a typed one.
    assert shop.save(ids["001"], gallons_sold=500,
                     amount_sold_cents=150_000).status_code == 200
    assert shop.day()["notes"] == "Pump 3 closed"
    assert _rows(shop.id) == []


def test_the_first_invoice_and_its_correction(client):
    shop = Shop(client)
    old = shop.ids()["001"]
    made = shop.invoice((old, 1_000, 285_000))
    assert made.status_code == 201, made.text
    assert _rows(shop.id) == THREE
    line = made.get_json()["invoice"]["lines"][0]
    assert line["grade_id"] == shop.ids()["001"]
    assert shop.line("001")["invoice_gallons"] == 1_000
    # Corrected on a page that still has the old ids.
    fixed = shop.invoice((old, 1_100, 313_500),
                         invoice_id=made.get_json()["invoice"]["id"])
    assert fixed.status_code == 200, fixed.text
    assert shop.line("001")["invoice_gallons"] == 1_100
    with db_session():
        assert db.session.query(FuelInvoiceLine).count() >= 1
        assert [
            x.net_gallons for x in db.session.query(FuelInvoiceLine)
            .filter_by(store_id=shop.id)
        ] == [1_100]


def test_a_refused_first_save_writes_nothing(client):
    shop = Shop(client)
    ids = shop.ids()
    refused = [
        shop.invoice((ids["001"], 100, 1), (ids["001"], 100, 1)),
        shop.invoice((ids["001"], 0, 1)),
        # A blend has no tank to deliver into.
        shop.invoice((ids["002"], 100, 1)),
        shop.invoice((-99, 100, 1)),
        shop.invoice((0, 100, 1)),
        shop.edit(ids["001"], name="plus"),
        shop.edit(ids["001"], code="003"),
        shop.edit(ids["001"], kind="blend"),
        shop.edit(ids["002"], blend=[
            {"source_grade_id": ids["001"], "percent": 60},
        ]),
        shop.edit(ids["002"], blend=[
            {"source_grade_id": ids["002"], "percent": 100},
        ]),
        shop.add("001", "Unleaded"),
        shop.add("021", "Mid", kind="blend", blend=[
            {"source_grade_id": ids["001"], "percent": 10},
        ]),
        shop.save(-99, closing_gallons=1),
        shop.save(0, closing_gallons=1),
        shop.edit(-99, name="X"),
        shop.edit(0, name="X"),
    ]
    assert [r.status_code for r in refused] == (
        [422] * 12 + [404, 404, 422, 404]
    )
    assert _rows(shop.id) == []
    assert _audit(shop.id) == []
    assert shop.listed() == THREE


def test_two_first_saves_make_one_set(monkeypatch):
    """The second person's save lands while the first one waits for the
    store."""
    sid = _new_store("gas_station")
    real = ready_grades.lock_store
    with db_session():
        def other_first(session, store_id):
            monkeypatch.setattr(ready_grades, "lock_store", real)
            save_day(session, store_id, DAY - timedelta(days=1), lines=[
                {"grade_id": -3, "closing_gallons": 900},
            ], user_id=None)
        monkeypatch.setattr(ready_grades, "lock_store", other_first)
        save_day(db.session, sid, DAY, lines=[
            {"grade_id": -1, "closing_gallons": 2_000},
        ], user_id=None)
        db.session.commit()
        kept = {
            (day, code, line.closing_gallons) for day, code, line in
            db.session.query(FuelDay.day, FuelGrade.code, FuelDayLine)
            .join(FuelDayLine, FuelDayLine.fuel_day_id == FuelDay.id)
            .join(FuelGrade, FuelGrade.id == FuelDayLine.grade_id)
            .filter(FuelDay.store_id == sid)
        }
    assert _rows(sid) == THREE
    assert kept == {(DAY, "001", 2_000), (DAY - timedelta(days=1), "003", 900)}


# ── Edit and add ─────────────────────────────────────────────


def test_changing_one_changes_that_one_in_that_store(client):
    shop, neighbour = Shop(client), Shop(client)
    ids = shop.ids()
    r = shop.edit(ids["003"], name="Premium", code="004")
    assert r.status_code == 200, r.text
    assert shop.listed() == [THREE[0], THREE[1], ("004", "Premium", "tank")]
    assert neighbour.listed() == THREE
    # Plus still comes out of the grade that has another name now.
    now = shop.ids()
    assert [p["source_name"] for p in shop.grades()["grades"][1]["blend"]] == [
        "Regular", "Premium",
    ]
    # The popup of Plus, open since before the first save.
    r = shop.edit(ids["002"], kind="blend", blend=[
        {"source_grade_id": ids["001"], "percent": 50},
        {"source_grade_id": now["004"], "percent": 50},
    ])
    assert r.status_code == 200, r.text
    assert {p["percent"] for p in shop.grades()["grades"][1]["blend"]} == {50}
    # A tank under Plus.
    assert shop.edit(now["002"], kind="tank").status_code == 200
    assert shop.listed()[1] == ("002", "Plus", "tank")
    log = _audit(shop.id)
    assert [what for what, _s, _t in log] == ["update"] * 3
    assert log[0][1].startswith("renamed Super to Premium")
    # Under the id the grade has from then on.
    assert [target for _w, _s, target in log] == [
        str(now["004"]), str(now["002"]), str(now["002"]),
    ]
    assert _audit(neighbour.id) == []


def test_an_old_page_never_saves_on_another_grade(client):
    """Super moved to 004 and Diesel came as 003, while somebody's page
    still has the ready-made Super."""
    shop = Shop(client, "fuel_setup.delete")
    ids = shop.ids()
    assert shop.edit(ids["003"], code="004").status_code == 200
    assert shop.add("003", "Diesel").status_code == 201
    listed, log = shop.grades()["grades"], _audit(shop.id)
    for r, code in (
        (shop.save(ids["003"], closing_gallons=1_234), 404),
        (shop.edit(ids["003"], name="Premium"), 404),
        (shop.delete(ids["003"]), 404),
        (shop.invoice((ids["003"], 500, 1)), 422),
        (shop.edit(ids["002"], kind="blend", blend=[
            {"source_grade_id": ids["001"], "percent": 50},
            {"source_grade_id": ids["003"], "percent": 50},
        ]), 404),
    ):
        assert r.status_code == code, r.text
        assert r.get_json()["detail"] == ready_grades.GRADES_CHANGED
    assert shop.grades()["grades"] == listed
    assert _audit(shop.id) == log
    with db_session():
        assert db.session.query(FuelDayLine).filter_by(
            store_id=shop.id).count() == 0
    # One nobody touched is still found.
    assert shop.save(ids["001"], closing_gallons=700).status_code == 200
    assert shop.line("001")["closing_gallons"] == 700


def test_saving_one_unchanged_writes_nothing(client):
    shop = Shop(client)
    ids = shop.ids()
    # As the popup sends it: every box, the mix too.
    for body in (
        {"name": "Regular", "kind": "tank"},
        {"name": "Plus", "kind": "blend", "blend": [
            {"source_grade_id": ids["001"], "percent": 66},
            {"source_grade_id": ids["003"], "percent": 34},
        ]},
    ):
        gid = ids["002" if "blend" in body else "001"]
        r = shop.edit(gid, **body)
        assert r.status_code == 200, r.text
        assert [g["id"] for g in r.get_json()["grades"]] == list(ids.values())
    assert _rows(shop.id) == []
    assert _audit(shop.id) == []


def test_adding_one_more_keeps_the_three(client):
    shop = Shop(client)
    r = shop.add("021", "Diesel")
    assert r.status_code == 201, r.text
    assert shop.listed() == [*THREE, ("021", "Diesel", "tank")]
    assert [what for what, _s, _t in _audit(shop.id)] == ["create"]
    assert len(_rows(shop.id)) == 4


def test_adding_one_of_the_three_is_refused(client):
    shop = Shop(client)
    r = shop.add("001", "Unleaded")
    assert (r.status_code, "already set up" in r.text) == (422, True)
    r = shop.add("009", " plus ")
    assert (r.status_code, "already a grade named" in r.text) == (422, True)
    assert shop.listed() == THREE


def test_a_first_blend_is_mixed_from_the_three(client):
    shop = Shop(client)
    ids = shop.ids()
    r = shop.add("005", "Midgrade", kind="blend", blend=[
        {"source_grade_id": ids["001"], "percent": 40},
        {"source_grade_id": ids["003"], "percent": 60},
    ])
    assert r.status_code == 201, r.text
    now = shop.ids()
    mid = next(g for g in r.get_json()["grades"] if g["code"] == "005")
    assert mid["blend"] == [
        {"source_grade_id": now["001"], "source_name": "Regular", "percent": 40},
        {"source_grade_id": now["003"], "source_name": "Super", "percent": 60},
    ]
    with db_session():
        assert db.session.query(FuelBlendPart).filter(
            FuelBlendPart.source_grade_id < 0).count() == 0


# ── Delete ───────────────────────────────────────────────────


def test_a_deleted_one_does_not_come_back(client):
    shop = Shop(client, "fuel_setup.delete")
    ids = shop.ids()
    r = shop.delete(ids["002"])
    assert r.status_code == 200, r.text
    left = [THREE[0], THREE[2]]
    assert shop.listed() == left
    assert shop.save(ids["001"], closing_gallons=10).status_code == 200
    assert shop.listed() == left
    # The page that still shows Plus.
    assert shop.save(ids["002"], gallons_sold=5).status_code == 404
    # Nothing is mixed from Super any more.
    assert shop.delete(ids["003"]).status_code == 200
    assert shop.listed() == [THREE[0]]
    log = _audit(shop.id)
    assert [what for what, _s, _t in log] == ["delete"] * 2
    assert all(int(target) > 0 for _w, _s, target in log)


def test_without_the_delete_box_only_edit_works(client):
    shop = Shop(client)
    ids = shop.ids()
    assert shop.delete(ids["002"]).status_code == 403
    assert shop.edit(ids["002"], name="Midgrade").status_code == 200
    assert shop.delete(shop.ids()["002"]).status_code == 403
    assert shop.listed()[1] == ("002", "Midgrade", "blend")
    c, h = _person(shop.id, "fuel_setup.update", suffix="edit")
    gid = str(shop.ids()["003"])
    assert c.patch(f"{GRADES}/{gid}", headers=h,
                   json={"name": "Premium"}).status_code == 200
    assert c.delete(f"{GRADES}/{gid}", headers=h).status_code == 403
    c, h = _person(shop.id, "fuel.update", suffix="typist")
    assert c.patch(f"{GRADES}/{gid}", headers=h,
                   json={"name": "Super"}).status_code == 403


def test_one_in_use_is_not_deleted(client):
    shop = Shop(client, "fuel_setup.delete")
    ids = shop.ids()

    def held(shop):
        return [
            (g["in_use"], g["has_figures"]) for g in shop.grades()["grades"]
        ]
    # Plus is mixed from the other two.
    assert held(shop) == [(True, False), (False, False), (True, False)]
    r = shop.delete(ids["001"])
    assert (r.status_code, "so it stays" in r.text) == (409, True)
    assert _rows(shop.id) == []
    # The register sold it.
    with db_session():
        _fgm(shop.id, DAY, {"002": [(100, 35_000)]})
    assert held(shop) == [(True, False), (True, True), (True, False)]
    assert shop.delete(ids["002"]).status_code == 409
    # Somebody typed it.
    typed = Shop(client, "fuel_setup.delete")
    ids = typed.ids()
    typed.save(ids["002"], gallons_sold=5)
    assert held(typed) == [(True, False), (True, True), (True, False)]
    assert typed.delete(ids["002"]).status_code == 409
    assert typed.listed() == THREE


def test_a_grade_that_sold_nothing_holds_no_figure(client):
    """A day report lists every grade, also with 0 gallons."""
    shop = Shop(client, "fuel_setup.delete")
    with db_session():
        _fgm(shop.id, DAY, {"001": [(500, 150_000)], "002": [(0, 0)],
                            "003": [(0, 0)], "021": [(0, 0)]})
    listed = shop.grades()
    assert listed["register_codes"] == []
    assert [g["has_figures"] for g in listed["grades"]] == [True, False, False]
    assert shop.day()["unset"] == []
    assert shop.day()["has_register_data"] is True
    assert shop.delete(shop.ids()["002"]).status_code == 200
    assert shop.listed() == [THREE[0], THREE[2]]
    # Free gallons, or money without gallons, is a sale.
    with db_session():
        _fgm(shop.id, DAY + timedelta(days=1),
             {"003": [(2, 0)], "021": [(0, 500)]}, seq_start=20)
    listed = shop.grades()
    assert [c["code"] for c in listed["register_codes"]] == ["021"]
    assert [g["has_figures"] for g in listed["grades"]] == [True, True]


def _delete_all(shop):
    for code in ("002", "003", "001"):
        r = shop.delete(shop.ids()[code])
        assert r.status_code == 200, r.text


def test_all_deleted_stay_deleted(client):
    shop = Shop(client, "fuel_setup.delete")
    old = shop.ids()
    _delete_all(shop)
    assert shop.listed() == []
    sheet = shop.day()
    assert (sheet["grades"], sheet["lines"]) == ([], [])
    assert client.patch(_url(), headers=shop.h,
                        json={"notes": "x"}).status_code == 200
    for r in (shop.save(old["001"], closing_gallons=1),
              shop.edit(old["001"], name="X"), shop.delete(old["001"])):
        assert r.status_code == 404
    assert shop.invoice((old["001"], 10, 1)).status_code == 422
    assert shop.listed() == []
    # The program's own note of it is on no list and has no other use.
    with db_session():
        note, = db.session.query(FuelGrade).filter_by(store_id=shop.id)
        gone = int(note.id)
    assert shop.save(gone, closing_gallons=1).status_code == 404
    assert shop.delete(gone).status_code == 404
    # A number of its own again: that one alone.
    r = shop.add("001", "Unleaded")
    assert r.status_code == 201, r.text
    assert shop.listed() == [("001", "Unleaded", "tank")]
    assert _rows(shop.id) == [("001", "Unleaded", "tank")]
    # Deleted again, and another number added.
    assert shop.delete(shop.ids()["001"]).status_code == 200
    assert shop.listed() == []
    assert shop.add("021", "Diesel").status_code == 201
    assert _rows(shop.id) == [("021", "Diesel", "tank")]


def test_a_deleted_one_the_register_sells_is_asked_for(client):
    shop = Shop(client, "fuel_setup.delete")
    _delete_all(shop)
    with db_session():
        _fgm(shop.id, DAY, {"001": [(500, 150_000)]})
    assert [u["code"] for u in shop.day()["unset"]] == ["001"]
    assert shop.grades()["register_codes"] == [
        {"code": "001", "last_day": DAY.isoformat()},
    ]
    assert shop.listed() == []


def test_the_last_one_deleted_leaves_no_row_to_save_on(client):
    """A stick saved on it at the same moment is stopped by the
    database, as on any deleted grade."""
    shop = Shop(client, "fuel_setup.delete")
    shop.delete(shop.ids()["002"])
    shop.delete(shop.ids()["003"])
    last, said = shop.ids()["001"], []

    def note(_conn, _cur, statement, *_rest):
        said.append(statement)
    with db_session():
        engine = db.session.get_bind()
    event.listen(engine, "before_cursor_execute", note)
    try:
        assert shop.delete(last).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", note)
    # The grade's own row goes; the note of it is another one.
    writes = [x.split(" (")[0].split(" WHERE")[0] for x in said
              if "retail_fuel_grade" in x and not x.startswith("SELECT")]
    assert writes == ["DELETE FROM retail_fuel_grade", "INSERT INTO retail_fuel_grade"]
    assert _rows(shop.id) == [("removed", "removed", "removed")]


def test_one_added_while_the_last_is_deleted_is_the_only_one(monkeypatch):
    """The delete lands while the one who adds waits for the store."""
    sid = _new_store("gas_station")
    real = fuel.lock_store
    with db_session():
        delete_grade(db.session, sid, -2)
        db.session.commit()
        delete_grade(db.session, sid, -3)
        db.session.commit()

        def other_first(session, store_id):
            monkeypatch.setattr(fuel, "lock_store", real)
            delete_grade(session, store_id, -1)
        monkeypatch.setattr(fuel, "lock_store", other_first)
        add_grade(db.session, sid, code="021", name="Diesel", user_id=None)
        db.session.commit()
    assert _rows(sid) == [("021", "Diesel", "tank")]


def test_all_deleted_keeps_the_pl(client):
    """Nobody uses the Fuel page there, as in a store that never
    opened it."""
    shop, never = Shop(client, "fuel_setup.delete"), Shop(client)
    _delete_all(shop)
    with db_session():
        for sid in (shop.id, never.id):
            _fgm(sid, DAY, {"001": [(100, 35_000)]})
            _day(sid, DAY, fuel_amount=35_000)
    assert asdict(_same_on_and_off(shop.id)) == asdict(_same_on_and_off(never.id))


# ── Stores from before, and the rest of the app ──────────────


@pytest.mark.parametrize("own", [
    [("001", "Regular", "tank")],
    [("004", "Diesel", "tank")],
    [("1", "Unleaded", "tank"), ("2", "Premium", "tank")],
])
def test_a_store_with_its_own_grades_gets_none(client, own):
    shop = Shop(client)
    with db_session():
        for code, name, kind in own:
            db.session.add(FuelGrade(
                store_id=shop.id, code=code, name=name, kind=kind,
            ))
        db.session.commit()
    first = shop.ids()[own[0][0]]
    assert shop.listed() == own
    assert shop.save(first, closing_gallons=10).status_code == 200
    assert shop.invoice((first, 10, 100)).status_code == 201
    assert shop.edit(first, name="Changed").status_code == 200
    assert [code for code, _n, _k in _rows(shop.id)] == [c for c, _n, _k in own]


def test_off_and_on_keeps_the_list(client):
    never, saved = Shop(client), Shop(client)
    saved.edit(saved.ids()["001"], name="Unleaded")
    for shop, first in ((never, "Regular"), (saved, "Unleaded")):
        set_store_modules(shop.id, "fuel_book", enabled=False)
        assert client.get(GRADES, headers=shop.h).status_code == 404
        set_store_modules(shop.id, "fuel_book")
        assert [name for _c, name, _k in shop.listed()] == [
            first, "Plus", "Super",
        ]


def test_the_purge_takes_them(client):
    from api.Modules.Billing.Services import purge_expired_stores
    from api.Modules.Tenancy.Models import Store
    used = Shop(client)
    used.save(used.ids()["001"], closing_gallons=10)
    empty = Shop(client, "fuel_setup.delete")
    _delete_all(empty)
    with db_session():
        for sid in (used.id, empty.id):
            store = db.session.get(Store, sid)
            store.plan = "inactive"
            store.data_retention_until = utc_now() - timedelta(days=1)
        db.session.commit()
        assert purge_expired_stores(db.session) == 2
    assert _rows(used.id) == _rows(empty.id) == []


def _sheet(store_id, day):
    """The day without ids, which differ between two stores."""
    figures = fuel_day(db.session, store_id, day)
    lines = []
    for line in figures.lines:
        out = {**vars(line)}
        out["grade"] = (line.grade.code, line.grade.name, line.grade.kind)
        lines.append(out)
    return lines, figures.unset, figures.notes


@pytest.mark.parametrize("seed", range(25))
def test_the_same_books_as_grades_made_by_hand(seed):
    """Two stores live the same random weeks; in one a person had set
    the three grades up first, the other just began."""
    rng = random.Random(seed)
    by_hand, ready = _new_store("gas_station"), _new_store("gas_station")
    first = date(2026, 11, 2)
    with db_session():
        ids = {by_hand: dict(zip(("001", "002", "003"), _grades(by_hand))),
               ready: {"001": -1, "002": -2, "003": -3}}

        def both(work):
            for sid in (by_hand, ready):
                work(sid, ids[sid])
            db.session.commit()

        saved = False
        for n in range(rng.randint(3, 14)):
            day = first + timedelta(days=n)
            if rng.random() < 0.85:
                sales = {
                    code: [(round(rng.uniform(1, 900), 3), rng.randint(1, 400_000))]
                    for code in ("001", "002", "003", "021")
                    if rng.random() < (0.1 if code == "021" else 0.9)
                }
                both(lambda sid, _i: _fgm(sid, day, sales))
                if rng.random() < 0.8:
                    total = sum(r[0][1] for r in sales.values())
                    both(lambda sid, _i: _day(sid, day, fuel_amount=total))
            if rng.random() < 0.4:
                code, gallons = rng.choice(["001", "003"]), rng.randint(500, 8_000)
                cents = rng.choice([0, gallons * rng.randint(200, 380)])
                both(lambda sid, i: create_invoice(db.session, sid, {
                    "invoice_date": day, "invoice_no": f"N{n}",
                    "lines": [{"grade_id": i[code], "net_gallons": gallons,
                               "amount_cents": cents}],
                }, user_id=None))
                saved = True
            if rng.random() < 0.5:
                code = rng.choice(["001", "002", "003"])
                figures = rng.choice([
                    {"closing_gallons": rng.randint(0, 9_000)},
                    {"gallons_sold": rng.randint(0, 900)},
                    {"delivered_gallons": rng.randint(0, 5_000)},
                ])
                both(lambda sid, i: save_day(db.session, sid, day, lines=[
                    {"grade_id": i[code], **figures},
                ], user_id=None))
                saved = True
            if rng.random() < 0.1:
                name = f"Super {n}"
                both(lambda sid, i: update_grade(
                    db.session, sid, own_grade(db.session, sid, i["003"], None).id,
                    name=name, user_id=None,
                ))
                # The page reads the grades again after a change of one.
                ids[ready] = {
                    g.code: g.id for g in store_grades(db.session, ready)
                }
                saved = True
            assert _sheet(ready, day) == _sheet(by_hand, day), day
        for n in range(16):
            day = first + timedelta(days=n)
            assert _sheet(ready, day) == _sheet(by_hand, day), day
        if saved:
            assert asdict(_pl(ready)) == asdict(_pl(by_hand))
        else:
            assert db.session.query(FuelGrade).filter_by(store_id=ready).count() == 0


def test_the_services_take_the_same_ids_as_the_pages():
    """What the routes rely on, without them."""
    sid = _new_store("gas_station")
    with db_session():
        assert [g.id for g in store_grades(db.session, sid)] == [-1, -2, -3]
        with pytest.raises(FuelGradeNotFound):
            own_grade(db.session, sid, -4, None)
        with pytest.raises(FuelGradeInUse):
            delete_grade(db.session, sid, -1)
        db.session.rollback()
        with pytest.raises(FuelError):
            add_grade(db.session, sid, code="003", name="Three", user_id=None)
        db.session.rollback()
        assert delete_grade(db.session, sid, -2) == "Plus"
        db.session.commit()
    assert _rows(sid) == [THREE[0], THREE[2]]
