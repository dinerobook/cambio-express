"""The fuel book: grades, the register's gallons and the day's book
inventory and over / short.

The figures are the shapes of real days read in the store's current
back office (Regular / Plus / Super, Plus = 66% Regular + 34% Super):
the same formula reproduced every one of them.
"""
from datetime import date, time, timedelta

import pytest

from api.Modules.Fuel.Models import FuelBlendPart, FuelDay, FuelDayLine, FuelGrade
from api.Modules.Fuel.Services import (
    FUEL_FLAG, FuelError, FuelGradeInUse, FuelGradeNotFound, add_grade,
    delete_grade, fuel_day, grades_overview, register_sales, save_day,
    update_grade,
)
from api.Modules.PosImport.Models import PosFuelGradeMovement
from tests._app import db, db_session
from tests._fuel_grades import no_grades
from tests._modules import give_admin_boxes, set_store_modules
from tests.conftest import login_admin

D25 = date(2026, 11, 25)
D24 = D25 - timedelta(days=1)


def _store(slug):
    from api.Modules.Tenancy.Models import Store
    s = Store(name=slug, slug=slug, email=f"{slug}@x.com", plan="basic")
    db.session.add(s)
    db.session.commit()
    return s.id


def _fgm(store_id, day, sales, *, period=2, seq_start=1):
    """The register's fuel report for ``day``: grade → list of
    (gallons, cents), one row per pump position. An 11:59 PM store:
    the report BEGAN the day before (its BusinessDate) and the books
    file it under ``day``, which holds most of it."""
    seq = seq_start
    for grade, rows in sales.items():
        for position, (gallons, cents) in enumerate(rows, 1):
            db.session.add(PosFuelGradeMovement(
                store_id=store_id, source_file="fgm.xml",
                report_sequence_number=1, primary_report_period=period,
                secondary_report_period=0, business_date=day - timedelta(days=1),
                begin_date=day - timedelta(days=1), begin_time=time(23, 59),
                end_date=day, end_time=time(23, 58),
                detail_seq=seq, fuel_grade_id=grade,
                fuel_position_id=str(position), price_tier_code="1",
                sales_volume=gallons, sales_amount_cents=cents,
            ))
            seq += 1
    db.session.commit()


def _grades(store_id):
    """Regular and Super with a tank, Plus mixed 66 / 34, each made by
    a person."""
    no_grades(store_id)
    regular = add_grade(db.session, store_id, code="001", name="Regular",
                        user_id=None)
    plus = add_grade(db.session, store_id, code="002", name="Plus",
                     kind="blend", user_id=None)
    super_ = add_grade(db.session, store_id, code="003", name="Super",
                       user_id=None)
    update_grade(db.session, store_id, plus.id,
                 blend=[(regular.id, 66), (super_.id, 34)], user_id=None)
    db.session.commit()
    return regular.id, plus.id, super_.id


def _line(figures, grade_id):
    return next(f for f in figures.lines if int(f.grade.id) == grade_id)


def _stick(store_id, day, grade_id, gallons, inches=None, **kw):
    save_day(db.session, store_id, day, lines=[{
        "grade_id": grade_id, "closing_gallons": gallons,
        "closing_inches": inches, **kw,
    }], user_id=None)
    db.session.commit()


# ── The register's gallons ───────────────────────────────────


def test_the_register_adds_every_pump_of_a_grade_and_skips_shift_reports():
    with db_session():
        sid = _store("fuel-reg")
        _fgm(sid, D25, {"001": [(300.114, 90_000), (208.0, 60_044)],
                        "002": [(25.471, 8_503)]})
        # A shift report of the same day is not read twice.
        _fgm(sid, D25, {"001": [(50.0, 15_000)]}, period=1, seq_start=10)
        assert register_sales(db.session, sid, D25, D25) == {
            D25: {"001": (508.114, 150_044), "002": (25.471, 8_503)},
        }


# ── The day ──────────────────────────────────────────────────


def test_a_day_with_a_reading_the_day_before():
    """11/25: Regular opened at 2,360 (11/24's stick), sold 508.114,
    and Plus took 66% of its 25.471: books 1,835.075, stick 1,834."""
    with db_session():
        sid = _store("fuel-day")
        reg, plus, sup = _grades(sid)
        _fgm(sid, D25, {"001": [(508.114, 151_044)],
                        "002": [(25.471, 8_503)],
                        "003": [(33.548, 12_744)]})
        _stick(sid, D24, reg, 2360, 29.89)
        _stick(sid, D24, sup, 1739, 52.72)
        _stick(sid, D25, reg, 1834, 25.02)
        _stick(sid, D25, sup, 1695, 51.71)

        day = fuel_day(db.session, sid, D25)
        r = _line(day, reg)
        assert (r.opening_gallons, r.opening_inches, r.opening_estimated) == (
            2360, 29.89, False,
        )
        assert r.sold_gallons == 508.114 and r.sold_amount_cents == 151_044
        assert r.blend_out_gallons == 16.811
        assert r.books_gallons == 1835.075
        assert r.over_short_gallons == -1.075
        assert not r.large_over_short
        s = _line(day, sup)
        assert s.blend_out_gallons == 8.660
        assert s.books_gallons == 1696.792 and s.over_short_gallons == -1.792
        # A blend has no tank: no opening, books or stick of its own.
        p = _line(day, plus)
        assert p.sold_gallons == 25.471
        assert p.opening_gallons is None and p.books_gallons is None
        assert day.has_register_data and day.unset == []


def test_a_delivery_adds_to_the_tank():
    """11/11: 1,082 + 7,442 delivered − 320.005 sold − 66% of Plus's
    48.296 = 8,172.12; the stick said 8,257."""
    with db_session():
        sid = _store("fuel-delivery")
        reg, _plus, _sup = _grades(sid)
        d = date(2026, 11, 11)
        _fgm(sid, d, {"001": [(320.005, 108_101)], "002": [(48.296, 18_710)]})
        _stick(sid, d - timedelta(days=1), reg, 1082, 17.34)
        _stick(sid, d, reg, 8257, 77.28, delivered_gallons=7442)
        r = _line(fuel_day(db.session, sid, d), reg)
        assert r.delivered_gallons == 7442
        assert r.books_gallons == 8172.12
        assert r.over_short_gallons == 84.88
        # Big enough to be looked at.
        assert r.large_over_short


def test_a_day_nobody_stuck_carries_the_book_forward():
    """No stick on 11/24: 11/25 opens at 11/23's reading less what was
    sold on 11/24, marked estimated — never at 0."""
    with db_session():
        sid = _store("fuel-gap")
        reg, _plus, _sup = _grades(sid)
        d23 = D24 - timedelta(days=1)
        _stick(sid, d23, reg, 3214, 37.28)
        _fgm(sid, D24, {"001": [(506.488, 151_422)], "002": [(41.661, 14_160)]})
        save_day(db.session, sid, D24, lines=[
            {"grade_id": reg, "delivered_gallons": 100},
        ], user_id=None)
        db.session.commit()
        r = _line(fuel_day(db.session, sid, D25), reg)
        # 3214 + 100 − 506.488 − 0.66 × 41.661
        assert r.opening_gallons == 2780.016
        assert r.opening_estimated and r.opening_from == d23
        assert r.opening_inches is None


def test_before_the_first_reading_there_is_no_book():
    with db_session():
        sid = _store("fuel-first")
        reg, _plus, _sup = _grades(sid)
        _fgm(sid, D25, {"001": [(10.0, 3_000)]})
        _stick(sid, D25, reg, 5000, 50)
        r = _line(fuel_day(db.session, sid, D25), reg)
        assert r.opening_gallons is None and r.books_gallons is None
        assert r.over_short_gallons is None
        assert r.closing_gallons == 5000


def test_a_typed_figure_is_kept_over_the_registers():
    with db_session():
        sid = _store("fuel-typed")
        reg, _plus, _sup = _grades(sid)
        _fgm(sid, D25, {"001": [(508.114, 151_044)]})
        save_day(db.session, sid, D25, lines=[{
            "grade_id": reg, "gallons_sold": 500.0, "amount_sold_cents": 150_000,
        }], user_id=None)
        db.session.commit()
        r = _line(fuel_day(db.session, sid, D25), reg)
        assert (r.gallons_sold, r.sold_gallons) == (500.0, 500.0)
        assert r.register_gallons == 508.114
        assert r.sold_amount_cents == 150_000

        # Typing the register's own figure back is "take the register's".
        save_day(db.session, sid, D25, lines=[{
            "grade_id": reg, "gallons_sold": 508.114,
            "amount_sold_cents": 151_044,
        }], user_id=None)
        db.session.commit()
        r = _line(fuel_day(db.session, sid, D25), reg)
        assert r.gallons_sold is None and r.amount_sold_cents is None
        # Nothing typed is left: no line is kept for the grade.
        assert db.session.query(FuelDayLine).count() == 0


def test_a_grade_the_register_sold_that_is_not_set_up_is_listed():
    with db_session():
        sid = _store("fuel-unset")
        _grades(sid)
        _fgm(sid, D25, {"001": [(10.0, 3_000)], "004": [(55.5, 20_000)]})
        day = fuel_day(db.session, sid, D25)
        assert day.unset == [("004", 55.5, 20_000)]
        assert grades_overview(db.session, sid)["register_codes"] == [
            {"code": "004", "last_day": D25.isoformat()},
        ]


def test_opening_a_day_writes_nothing():
    with db_session():
        sid = _store("fuel-read")
        _grades(sid)
        fuel_day(db.session, sid, D25)
        assert db.session.query(FuelDay).filter_by(store_id=sid).count() == 0


# ── Grades ───────────────────────────────────────────────────


def test_grade_names_and_numbers_are_the_stores_own():
    with db_session():
        sid = _store("fuel-names")
        other = _store("fuel-names-2")
        no_grades(sid)
        no_grades(other)
        add_grade(db.session, sid, code="001", name="Regular", user_id=None)
        with pytest.raises(FuelError, match="already a grade named"):
            add_grade(db.session, sid, code="009", name=" regular ",
                      user_id=None)
        with pytest.raises(FuelError, match="already set up"):
            add_grade(db.session, sid, code="001", name="Unleaded",
                      user_id=None)
        with pytest.raises(FuelError):
            add_grade(db.session, sid, code="0 1", name="Diesel",
                      user_id=None)
        # Another store may use the same number and name.
        add_grade(db.session, other, code="001", name="Regular", user_id=None)


@pytest.mark.parametrize("parts, message", [
    ([(0, 60), (1, 30)], "add up to 100"),
    ([(0, 66), (0, 34)], "twice"),
    ([(2, 100)], "from itself"),
])
def test_a_blends_mix(parts, message):
    with db_session():
        sid = _store(f"fuel-mix-{message[:4]}")
        ids = _grades(sid)
        regular, plus, super_ = ids
        by_index = [regular, super_, plus]
        with pytest.raises(FuelError, match=message):
            update_grade(db.session, sid, plus, user_id=None, blend=[
                (by_index[i], pct) for i, pct in parts
            ])


def test_a_blend_is_mixed_only_from_tanks_and_a_source_keeps_its_tank():
    with db_session():
        sid = _store("fuel-sources")
        regular, plus, _super = _grades(sid)
        mid = add_grade(db.session, sid, code="005", name="Mid",
                        kind="blend", user_id=None)
        with pytest.raises(FuelError, match="is a blend"):
            update_grade(db.session, sid, mid.id, user_id=None,
                         blend=[(plus, 100)])
        with pytest.raises(FuelError, match="keeps its tank"):
            update_grade(db.session, sid, regular, kind="blend", user_id=None)
        with pytest.raises(FuelError, match="Only a blend"):
            update_grade(db.session, sid, regular, user_id=None,
                         blend=[(_super, 100)])
        # Back to a tank: the mix goes.
        update_grade(db.session, sid, plus, kind="tank", user_id=None)
        db.session.commit()
        assert db.session.query(FuelBlendPart).filter_by(store_id=sid).count() == 0


def test_only_a_grade_that_holds_nothing_is_deleted():
    with db_session():
        sid = _store("fuel-delete")
        regular, plus, super_ = _grades(sid)
        # Regular is in Plus's mix.
        with pytest.raises(FuelGradeInUse):
            delete_grade(db.session, sid, regular)
        _stick(sid, D25, plus, None, None, gallons_sold=1.0)
        with pytest.raises(FuelGradeInUse):
            delete_grade(db.session, sid, plus)
        diesel = add_grade(db.session, sid, code="004", name="Diesel",
                           user_id=None)
        assert delete_grade(db.session, sid, diesel.id) == "Diesel"
        with pytest.raises(FuelGradeNotFound):
            delete_grade(db.session, sid, 999_999)
        db.session.commit()
        assert {g.name for g in db.session.query(FuelGrade).filter_by(
            store_id=sid,
        )} == {"Regular", "Plus", "Super"}


def test_retention_purges_the_fuel_book_children_first():
    from api.Modules.Billing.Services.retention import STORE_OWNED_MODELS
    order = [STORE_OWNED_MODELS.index(n) for n in (
        "FuelDayLine", "FuelDay", "FuelBlendPart", "FuelGrade", "User",
    )]
    assert order == sorted(order)


# ── Routes ───────────────────────────────────────────────────


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def _flag_on(store_id):
    set_store_modules(store_id, FUEL_FLAG)


DAY_URL = f"/api/v2/fuel/day/{D25.isoformat()}"


def test_strangers_and_stores_switched_off(client, test_store_id):
    set_store_modules(test_store_id, FUEL_FLAG, enabled=False)
    assert client.get(DAY_URL).status_code == 401
    assert client.get("/api/v2/fuel/grades").status_code == 401
    tok = login_admin(client, test_store_id)
    for r in (
        client.get(DAY_URL, headers=_h(tok)),
        client.get("/api/v2/fuel/grades", headers=_h(tok)),
        client.patch(DAY_URL, headers=_h(tok), json={"notes": "x"}),
    ):
        assert r.status_code == 404


def test_the_switch_is_sent_to_the_sidebar(client, test_store_id):
    set_store_modules(test_store_id, FUEL_FLAG, enabled=False)
    tok = login_admin(client, test_store_id)
    features = client.get(
        "/api/v2/auth/session-status", headers=_h(tok),
    ).get_json()["features"]
    assert FUEL_FLAG not in features
    _flag_on(test_store_id)
    features = client.get(
        "/api/v2/auth/session-status", headers=_h(tok),
    ).get_json()["features"]
    assert FUEL_FLAG in features


def test_set_up_type_and_read_a_day(client, test_store_id):
    _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    with db_session():
        no_grades(test_store_id)
        _fgm(test_store_id, D25, {"001": [(508.114, 151_044)],
                                  "002": [(25.471, 8_503)]})
    r = client.post("/api/v2/fuel/grades", headers=_h(tok), json={
        "code": "001", "name": "Regular",
    })
    assert r.status_code == 201, r.get_data(as_text=True)
    body = r.get_json()
    assert [g["name"] for g in body["grades"]] == ["Regular"]
    assert body["register_codes"] == [
        {"code": "002", "last_day": D25.isoformat()},
    ]
    regular = body["grades"][0]["id"]
    plus = client.post("/api/v2/fuel/grades", headers=_h(tok), json={
        "code": "002", "name": "Plus", "kind": "blend",
    }).get_json()["grades"][1]["id"]
    r = client.patch(f"/api/v2/fuel/grades/{plus}", headers=_h(tok), json={
        "blend": [{"source_grade_id": regular, "percent": 100}],
    })
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["grades"][1]["blend"] == [
        {"source_grade_id": regular, "source_name": "Regular", "percent": 100},
    ]
    assert r.get_json()["grades"][0]["in_use"] is True

    client.patch(
        f"/api/v2/fuel/day/{D24.isoformat()}", headers=_h(tok),
        json={"lines": [{"grade_id": regular, "closing_gallons": 2360}]},
    )
    r = client.patch(DAY_URL, headers=_h(tok), json={
        "lines": [{"grade_id": regular, "closing_gallons": 1834,
                   "closing_inches": 25.02}],
        "notes": "  stick read by the morning shift ",
    })
    assert r.status_code == 200, r.get_data(as_text=True)
    day = r.get_json()
    line = day["lines"][0]
    # 2360 − 508.114 − 25.471 (all of Plus from Regular)
    assert line["books_gallons"] == 1826.415
    assert line["over_short_gallons"] == 7.585
    assert line["opening_from"] == D24.isoformat()
    assert day["totals"] == {"gallons": 533.585, "amount_cents": 159_547}
    assert day["notes"] == "stick read by the morning shift"
    assert day["large_over_short_gallons"] == 50.0

    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        kinds = {
            (a.target_type, a.action) for a in db.session.query(
                OperatorAuditLog,
            ).filter_by(store_id=test_store_id)
        }
    assert {("fuel_grade", "create"), ("fuel_grade", "update"),
            ("fuel_day", "update")} <= kinds


def test_a_blend_is_added_with_its_mix_in_one_step(client, test_store_id):
    """Choosing Blend in the Add popup shows the shares right there
    (owner, 2026-12-17), so the add carries the mix: all of it or
    nothing — a wrong mix adds no grade."""
    _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    with db_session():
        no_grades(test_store_id)
    ids = {}
    for code, name in (("001", "Regular"), ("003", "Super")):
        grades = client.post("/api/v2/fuel/grades", headers=_h(tok), json={
            "code": code, "name": name,
        }).get_json()["grades"]
        ids[name] = next(g["id"] for g in grades if g["name"] == name)

    def add_plus(blend, kind="blend"):
        return client.post("/api/v2/fuel/grades", headers=_h(tok), json={
            "code": "002", "name": "Plus", "kind": kind, "blend": blend,
        })

    # 66 + 33 is not a whole mix: refused, and no Plus is left behind.
    r = add_plus([{"source_grade_id": ids["Regular"], "percent": 66},
                  {"source_grade_id": ids["Super"], "percent": 33}])
    assert r.status_code == 422
    assert "100%" in r.get_json()["detail"]
    # A tank is never mixed from other grades.
    assert add_plus([{"source_grade_id": ids["Regular"], "percent": 100}],
                    kind="tank").status_code == 422
    names = [g["name"] for g in client.get(
        "/api/v2/fuel/grades", headers=_h(tok)).get_json()["grades"]]
    assert "Plus" not in names

    r = add_plus([{"source_grade_id": ids["Regular"], "percent": 66},
                  {"source_grade_id": ids["Super"], "percent": 34}])
    assert r.status_code == 201, r.get_data(as_text=True)
    plus = next(g for g in r.get_json()["grades"] if g["name"] == "Plus")
    assert plus["kind"] == "blend"
    assert plus["blend"] == [
        {"source_grade_id": ids["Regular"], "source_name": "Regular",
         "percent": 66},
        {"source_grade_id": ids["Super"], "source_name": "Super",
         "percent": 34},
    ]

    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        summary = db.session.query(OperatorAuditLog).filter_by(
            store_id=test_store_id, target_type="fuel_grade",
            action="create", target_id=str(plus["id"]),
        ).one().summary
    assert summary.endswith(": 66% Regular, 34% Super")


def test_a_grade_of_another_store_is_not_found(client, test_store_id):
    give_admin_boxes(test_store_id, "fuel_setup.delete")
    _flag_on(test_store_id)
    with db_session():
        other = _store("fuel-other")
        no_grades(other)
        theirs = add_grade(db.session, other, code="001", name="Regular",
                           user_id=None).id
        db.session.commit()
    tok = login_admin(client, test_store_id)
    assert client.patch(DAY_URL, headers=_h(tok), json={
        "lines": [{"grade_id": theirs, "closing_gallons": 10}],
    }).status_code == 404
    assert client.patch(f"/api/v2/fuel/grades/{theirs}", headers=_h(tok),
                        json={"name": "Mine"}).status_code == 404
    assert client.delete(f"/api/v2/fuel/grades/{theirs}",
                         headers=_h(tok)).status_code == 404


@pytest.mark.parametrize("line", [
    {"closing_gallons": -1},
    {"delivered_gallons": "NaN"},
    {"amount_sold_cents": -5},
    {"closing_inches": 5000},
    {"tank": 1},
])
def test_bad_numbers_are_refused(client, test_store_id, line):
    _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    assert client.patch(DAY_URL, headers=_h(tok), json={
        "lines": [{"grade_id": 1, **line}],
    }).status_code == 422


def test_a_grade_in_use_is_refused_with_a_conflict(client, test_store_id):
    _flag_on(test_store_id)
    tok = login_admin(client, test_store_id)
    with db_session():
        no_grades(test_store_id)
    gid = client.post("/api/v2/fuel/grades", headers=_h(tok), json={
        "code": "001", "name": "Regular",
    }).get_json()["grades"][0]["id"]
    client.patch(DAY_URL, headers=_h(tok), json={
        "lines": [{"grade_id": gid, "closing_gallons": 100}],
    })
    url = f"/api/v2/fuel/grades/{gid}"
    assert client.delete(url, headers=_h(tok)).status_code == 403
    give_admin_boxes(test_store_id, "fuel_setup.delete")
    assert client.delete(url, headers=_h(tok)).status_code == 409
    assert client.post("/api/v2/fuel/grades", headers=_h(tok), json={
        "code": "001", "name": "Other",
    }).status_code == 422


def test_view_only_reads_but_does_not_type(client, test_store_id):
    from api.Core.Permissions import clear_user_permissions, set_user_permissions
    from api.Modules.Tenancy.Models import User
    _flag_on(test_store_id)
    with db_session():
        u = User(store_id=test_store_id, username="fuel-view@x.com",
                 email="fuel-view@x.com", role="employee",
                 full_name="Viewer", is_active=True)
        u.set_password("viewerpw1!")
        db.session.add(u)
        db.session.commit()
        uid = u.id
        set_user_permissions(test_store_id, uid, {"fuel": {"read": True}})
    try:
        tok = client.post("/api/v2/auth/login", json={
            "username": "fuel-view@x.com", "password": "viewerpw1!",
            "store_id": test_store_id,
        }).get_json()["access_token"]
        assert client.get(DAY_URL, headers=_h(tok)).status_code == 200
        assert client.get("/api/v2/fuel/grades", headers=_h(tok)).status_code == 200
        assert client.patch(DAY_URL, headers=_h(tok), json={
            "notes": "x",
        }).status_code == 403
        assert client.post("/api/v2/fuel/grades", headers=_h(tok), json={
            "code": "001", "name": "Regular",
        }).status_code == 403
    finally:
        clear_user_permissions(test_store_id, uid)
