"""A day nobody counted never reaches the Monthly P&L as a loss
(owner, 2026-12-22; DailyBook INVARIANTS "A day nobody counted").
Figures are made up."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin

Y, M = 2026, 10


def _days(sid, *rows):
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        for day, fields in rows:
            r = DailyReport(store_id=sid, report_date=day, **fields)
            r.over_short_cents = r.computed_over_short_cents
            db.session.add(r)
        db.session.commit()


def _get(client, sid, path, **params):
    r = client.get(f"/api/v2{path}", query_string=params, headers={
        "Authorization": f"Bearer {login_admin(client, sid)}"})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def _month(client, sid, m=M):
    return _get(client, sid, f"/monthly/{Y}/{m}")["report"]


COUNTED = dict(forward_balance=1000.0, taxable_sales=200.0, safe_balance=1195.0)
OPEN = dict(forward_balance=1195.0, from_bank=60000.0)


def test_uncounted_days_take_nothing_off_the_profit(client, test_store_id):
    _days(test_store_id, (date(Y, M, 1), COUNTED), (date(Y, M, 2), OPEN),
          (date(Y, M, 3), dict(forward_balance=1195.0, safe_balance=1197.0)))
    r = _month(client, test_store_id)
    assert r["over_short"] == -3.0
    assert r["uncounted_days"] == ["2026-10-02"]
    assert r["net_profit"] == 197.0


def test_the_rows_add_up_and_name_the_days_counted_together(client, test_store_id):
    _days(test_store_id, (date(Y, M, 1), COUNTED),
          (date(Y, M, 2), dict(forward_balance=1195.0, taxable_sales=500.0)),
          (date(Y, M, 3), dict(forward_balance=1195.0, safe_balance=1697.0)))
    body = _get(client, test_store_id, f"/monthly/{Y}/{M}/transactions",
                line="over_short", per_page=100)
    rows = [x for x in body["rows"] if x["counted"]]
    assert [(x["day"], x["amount"], x["counted_with"]) for x in rows
            if x["day"] == "2026-10-03"] == [("2026-10-03", 2.0, ["2026-10-02"])]
    assert "2026-10-02" not in [x["day"] for x in rows]
    assert round(sum(x["amount"] for x in rows), 2) == _month(
        client, test_store_id)["over_short"] == -3.0


def test_a_count_in_the_next_month_belongs_to_that_month(client, test_store_id):
    _days(test_store_id, (date(Y, M, 30), COUNTED),
          (date(Y, M, 31), dict(forward_balance=1195.0, taxable_sales=500.0)),
          (date(Y, M + 1, 1), dict(forward_balance=1195.0, safe_balance=1697.0)))
    october = _month(client, test_store_id)
    assert (october["over_short"], october["uncounted_days"]) == (-5.0, ["2026-10-31"])
    november = _month(client, test_store_id, M + 1)
    assert (november["over_short"], november["uncounted_days"]) == (2.0, [])
    both = _get(client, test_store_id, "/monthly/range",
                **{"from": "2026-10-31", "to": "2026-11-01"})["report"]
    assert (both["over_short"], both["uncounted_days"]) == (2.0, ["2026-10-31"])


def _saved(sid, over_short):
    from api.Modules.Monthly.Models import MonthlyFinancial
    with db_session():
        db.session.add(MonthlyFinancial(
            store_id=sid, year=Y, month=M, over_short=over_short))
        db.session.commit()


@pytest.mark.parametrize("later", [
    [],
    [(date(Y, M, 3), dict(forward_balance=1000.0, taxable_sales=40.0))],
    [(date(Y, M, 3), dict(forward_balance=1000.0, taxable_sales=50.0, safe_balance=1085.0))],
])
def test_an_old_saved_copy_of_the_sum_does_not_come_back(client, test_store_id, later):
    """Months saved before 2026-12-22 hold the daily books' sum of the
    day they were saved, whatever was entered since."""
    _days(test_store_id, (date(Y, M, 2), dict(forward_balance=1000.0, taxable_sales=35.0)))
    _saved(test_store_id, -1035.0)
    _days(test_store_id, *later)
    r = _month(client, test_store_id)
    assert r["over_short"] == 0.0
    assert r["net_profit"] == 35.0 + sum(f["taxable_sales"] for _, f in later)
    rows = _get(client, test_store_id, f"/monthly/{Y}/{M}/transactions", per_page=100)["rows"]
    assert not [x for x in rows if x["source"] == "typed"]


def test_an_old_copy_stays_out_when_the_days_cancel_out(client, test_store_id):
    """-1,300 on the forgotten day, +1,300 on the next: the column adds
    up to 0, and the books still speak for the line."""
    _days(test_store_id, (date(Y, M, 1), dict(forward_balance=1000.0, safe_balance=1000.0)),
          (date(Y, M, 2), dict(forward_balance=1000.0, taxable_sales=500.0, outside_cash_drops=200.0)),
          (date(Y, M, 3), dict(forward_balance=200.0, taxable_sales=100.0, safe_balance=1600.0)))
    _saved(test_store_id, -1300.0)
    assert _month(client, test_store_id)["over_short"] == 0.0


def test_the_book_taken_up_again_is_no_profit(client, test_store_id):
    """Every page: the P&L, its rows, the calendar and the day itself."""
    sid = test_store_id
    pin = dict(forward_balance=400.0, forward_balance_override_cents=40000)
    _days(sid, (date(Y, M, 1), COUNTED),
          (date(Y, M, 2), dict(forward_balance=1195.0, checks_deposit=700.0)),
          (date(Y, M, 20), dict(pin, taxable_sales=100.0, safe_balance=501.0)))
    assert _month(client, sid)["over_short"] == -4.0          # -5 and +1
    rows = _get(client, sid, f"/monthly/{Y}/{M}/transactions", per_page=100)["rows"]
    assert sorted(x["amount"] for x in rows if x["item_kind"] == "over_short") == [-5.0, 1.0]
    day = _get(client, sid, f"/daily/{sid}/{date(Y, M, 20)}")["report"]
    assert (day["over_short_counted"], day["counted_with"]) == (1.0, [])


def test_a_day_not_yet_counted_says_what_waits_before_it(client, test_store_id):
    sid = test_store_id
    _days(sid, (date(Y, M, 1), COUNTED),
          (date(Y, M, 2), dict(forward_balance=1195.0, taxable_sales=500.0)),
          (date(Y, M, 3), dict(forward_balance=1195.0, taxable_sales=300.0)))
    day = _get(client, sid, f"/daily/{sid}/2026-10-03")
    day = day.get("report") or day
    assert (day["over_short_counted"], day["counted_with"], day["over_short_brought"]) == (
        None, ["2026-10-02"], [-500.0])
    # A day with no row yet says the same, before anything is typed.
    new = _get(client, sid, f"/daily/{sid}/2026-10-04")
    new = new.get("report") or new
    assert (new["id"], new["over_short_counted"], new["counted_with"]) == (
        0, None, ["2026-10-02", "2026-10-03"])
    assert new["over_short_brought"] == [-800.0]


def test_a_store_that_counts_nothing_is_not_told_so(client, test_store_id):
    _days(test_store_id, (date(Y, M, 2), dict(forward_balance=1000.0, taxable_sales=35.0)))
    assert _month(client, test_store_id)["uncounted_days"] == []


def test_a_closed_day_is_not_listed(client, test_store_id):
    _days(test_store_id, (date(Y, M, 1), COUNTED), (date(Y, M, 2), dict(forward_balance=1195.0)))
    r = _month(client, test_store_id)
    assert (r["over_short"], r["uncounted_days"]) == (-5.0, [])


def test_every_reader_shows_the_same_figure(client, test_store_id):
    """The day after a forgotten one: 5,000 over by its own formula,
    really 2 short."""
    from api.Modules.Admin.Services.tax_pack import _daily_summary_csv
    from api.Modules.Notifications.Services.daily_summary import compute_daily_totals
    from api.Modules.Superadmin.Services import big_over_short_anomalies
    sid, last = test_store_id, date(Y, M, 3)
    _days(sid, (date(Y, M, 1), dict(forward_balance=1000.0, safe_balance=1000.0)),
          (date(Y, M, 2), dict(forward_balance=1000.0, taxable_sales=5000.0)),
          (last, dict(forward_balance=1000.0, taxable_sales=300.0, safe_balance=6298.0)))
    assert _month(client, sid)["over_short"] == -2.0
    day = _get(client, sid, f"/daily/{sid}/{last}")
    day = day.get("report") or day
    assert (day["over_short"], day["over_short_counted"], day["counted_with"]) == (
        4998.0, -2.0, ["2026-10-02"])
    with db_session():
        assert compute_daily_totals(db.session, sid, last).over_short == -2.0
        assert "-2.00" in _daily_summary_csv(db.session, sid, Y)
        assert "4998" not in _daily_summary_csv(db.session, sid, Y)
        assert not [a for a in big_over_short_anomalies(db.session, last)
                    if a["store"].id == sid]


def test_a_month_reads_the_daily_books_in_two_queries(test_store_id):
    from sqlalchemy import event

    from api.Modules.DailyBook.Services import cash_counts
    _days(test_store_id, *[
        (date(Y, 1, 1) + timedelta(days=n), dict(forward_balance=10.0, taxable_sales=5.0))
        for n in range(300)])
    with db_session():
        seen = []
        engine = db.session.get_bind()
        note = lambda *a: seen.append(a[2])                       # noqa: E731
        event.listen(engine, "before_cursor_execute", note)
        try:
            cash_counts(db.session, test_store_id, date(Y, M, 1), date(Y, M, 31))
        finally:
            event.remove(engine, "before_cursor_execute", note)
    assert len([q for q in seen if "msb_daily_report" in q]) == 2


def test_the_calendar_and_the_day_say_not_counted(client, test_store_id):
    _days(test_store_id, (date(Y, M, 1), COUNTED), (date(Y, M, 2), OPEN))
    listed = _get(client, test_store_id, f"/daily/{test_store_id}/period",
                  **{"from": "2026-10-01", "to": "2026-10-31"})
    said = {r["report_date"]: r["over_short_counted"] for r in listed["rows"]}
    assert said == {"2026-10-01": -5.0, "2026-10-02": None}
    for day, figure in said.items():
        one = _get(client, test_store_id, f"/daily/{test_store_id}/{day}")
        assert (one.get("report") or one)["over_short_counted"] == figure


def test_the_tax_file_leaves_the_cell_empty(test_store_id):
    from api.Modules.Admin.Services.tax_pack import _daily_summary_csv
    _days(test_store_id, (date(Y, M, 1), COUNTED), (date(Y, M, 2), OPEN))
    with db_session():
        text = _daily_summary_csv(db.session, test_store_id, Y)
    lines = [x.split(",") for x in str(text).splitlines()]
    col = [h.lower().replace(" ", "") for h in lines[0]].index("over/short")
    assert [x[col] for x in lines[1:3]] == ["-5.00", ""]


def test_another_stores_count_changes_nothing(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="other", slug="other-count", plan="basic", email="o@example.com")
        db.session.add(other)
        db.session.commit()
        oid = other.id
    _days(test_store_id, (date(Y, M, 1), COUNTED), (date(Y, M, 2), OPEN))
    _days(oid, (date(Y, M, 3), dict(safe_balance=61195.0)))
    assert _month(client, test_store_id)["over_short"] == -5.0
