"""Typing beside an automatic bank (owner, 2026-12-22): the same money
counts once, a typed number is never lost, a refund takes back what it
refunds. Monthly INVARIANTS "Typed beside the bank"; BankSync
INVARIANTS "A rule asks first"."""
import os
from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests.Modules.Monthly.test_transactions_ledger import (
    M, Y, _account, _admin, _all_rows, _bank, _categorize, _entry, _flags,
)

RENT = "pl_money_order_rent"


def _pl(client, sid, y=Y, m=M):
    return client.get(f"/api/v2/monthly/{y}/{m}", headers=_admin(client, sid)).get_json()["report"]


def _save(client, sid, **fields):
    r = client.put(f"/api/v2/monthly/{Y}/{M}", json={"notes": "", **fields},
                   headers=_admin(client, sid))
    assert r.status_code == 200, r.get_json()


def _rule(sid, words="LANDLORD", target=RENT, **kw):
    from api.Modules.BankSync.Models import BankRule
    with db_session():
        r = BankRule(store_id=sid, enabled=True, priority=10, desc_match_type="contains",
                     desc_match_value=words, target_kind=target, **kw)
        db.session.add(r)
        db.session.commit()
        return r.id


def _run(client, sid):
    r = client.post("/api/v2/bank/reconcile/run", headers=_admin(client, sid))
    assert r.status_code == 200, r.get_json()


def _slug(txn_id):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        return db.session.get(BankTransaction, txn_id).category_slug or ""


def _row(client, sid, txn_id):
    rows = client.get("/api/v2/bank/transactions", query_string={"per_page": 200},
                      headers=_admin(client, sid)).get_json()["rows"]
    return next(r for r in rows if r["id"] == txn_id)


def _post(client, sid, txn_id, what, **body):
    return client.post(f"/api/v2/bank/transactions/{txn_id}/{what}", json=body,
                       headers=_admin(client, sid))


def _adds_up(client, sid):
    """The Transactions rows are the statement, line by line."""
    report = _pl(client, sid)
    body, rows = _all_rows(client, sid)
    got: dict[str, float] = {}
    for r in rows:
        if r["counted"]:
            got[r["line"]] = round(got.get(r["line"], 0) + r["amount"], 2)
    from api.Modules.Monthly.Services import EXPENSE_FIELDS, INCOME_FIELDS
    for line in (*INCOME_FIELDS, *EXPENSE_FIELDS):
        assert got.get(line, 0) == report[line], line
    for c in report["custom_lines"]:
        assert got.get(c["slug"], 0) == c["amount"], c["slug"]
    assert body["net_profit"] == report["net_profit"]
    return report


@pytest.fixture
def sid(test_store_id):
    _flags(test_store_id)
    return test_store_id


# ── A typed number is never lost ────────────────────────────


def test_saving_keeps_what_a_person_typed_under_the_banks_figure(client, sid):
    acct = _account(sid)
    _save(client, sid, money_order_rent=2000)
    t = _bank(sid, acct, -180000, datetime(Y, M, 5, 9), RENT)
    assert _pl(client, sid)["money_order_rent"] == 1800.0
    _save(client, sid, other_taxes=10)      # any later save
    assert _pl(client, sid)["money_order_rent"] == 1800.0
    # The bank row was something else: the typed rent is there again.
    assert _categorize(client, sid, t, "internal_transfer").status_code == 200
    assert _pl(client, sid)["money_order_rent"] == 2000.0


def test_moving_a_bank_row_after_a_save_counts_it_once(client, sid):
    acct = _account(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), RENT)
    _save(client, sid)
    assert _categorize(client, sid, t, "pl_emaginenet_tech").status_code == 200
    r = _adds_up(client, sid)
    assert (r["money_order_rent"], r["emaginenet_tech"]) == (0.0, 2000.0)
    assert r["total_expenses"] == 2000.0


def test_the_banks_figure_sent_back_is_not_stored_as_typed(client, sid):
    acct = _account(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), RENT)
    _save(client, sid, money_order_rent=2000)
    assert _categorize(client, sid, t, "pl_emaginenet_tech").status_code == 200
    assert _pl(client, sid)["total_expenses"] == 2000.0


def test_typed_bank_charges_survive_a_month_the_bank_fed(client, sid):
    acct = _account(sid)
    _save(client, sid, bank_charges_total=35)
    t = _bank(sid, acct, -1200, datetime(Y, M, 5, 9), "bank_charge")
    _save(client, sid, bank_charges_total=12)
    assert _pl(client, sid)["bank_charges_total"] == 12.0
    assert _post(client, sid, t, "uncategorize").status_code == 200
    assert _pl(client, sid)["bank_charges_total"] == 35.0


def test_typed_sales_survive_a_day_typed_and_taken_back(client, sid):
    from api.Modules.DailyBook.Models import DailyReport
    _save(client, sid, taxable_sales=5000)
    with db_session():
        db.session.add(DailyReport(store_id=sid, report_date=date(Y, M, 3), taxable_sales=300.0))
        db.session.commit()
    _save(client, sid)
    assert _pl(client, sid)["taxable_sales"] == 300.0
    with db_session():
        db.session.query(DailyReport).filter_by(store_id=sid).delete()
        db.session.commit()
    assert _pl(client, sid)["taxable_sales"] == 5000.0


# ── A refund takes back what it refunds ─────────────────────


def test_a_refund_on_an_expense_lowers_it(client, sid):
    acct = _account(sid)
    _bank(sid, acct, -20000, datetime(Y, M, 5, 9), "pl_emaginenet_tech")
    _bank(sid, acct, 5000, datetime(Y, M, 9, 9), "pl_emaginenet_tech")
    r = _adds_up(client, sid)
    assert r["emaginenet_tech"] == 150.0 and r["total_expenses"] == 150.0


def test_money_taken_back_from_an_income_lowers_it(client, sid):
    acct = _account(sid)
    _bank(sid, acct, 30000, datetime(Y, M, 5, 9), "pl_mt_commission_in_bank")
    _bank(sid, acct, -4000, datetime(Y, M, 9, 9), "pl_mt_commission_in_bank")
    r = _adds_up(client, sid)
    assert r["mt_commission_in_bank"] == 260.0 and r["total_income"] == 260.0


@pytest.mark.parametrize("slug,line", [
    ("pl_emaginenet_tech", "emaginenet_tech"), ("bank_charge", "bank_charges_total"),
])
def test_a_month_with_only_the_refund_is_a_minus(client, sid, slug, line):
    acct = _account(sid)
    _bank(sid, acct, 5000, datetime(Y, M, 9, 9), slug)
    r = _adds_up(client, sid)
    assert r[line] == -50.0 and r["net_profit"] == 50.0 and line in r["bank_locked"]


def test_a_full_refund_leaves_the_line_at_zero_and_the_banks(client, sid):
    acct = _account(sid)
    _save(client, sid, emaginenet_tech=80)
    _bank(sid, acct, -5000, datetime(Y, M, 5, 9), "pl_emaginenet_tech")
    _bank(sid, acct, 5000, datetime(Y, M, 9, 9), "pl_emaginenet_tech")
    r = _adds_up(client, sid)
    assert r["emaginenet_tech"] == 0.0 and "emaginenet_tech" in r["bank_locked"]


@pytest.mark.parametrize("section,cents,want", [
    ("expense", (-9000, 2500), 65.0), ("income", (9000, -2500), 65.0),
    ("expense", (2500,), -25.0),
])
def test_a_store_category_is_signed_the_same_way(client, sid, section, cents, want):
    acct = _account(sid)
    c = client.post("/api/v2/monthly/categories/custom",
                    json={"name": "Internet", "section": section},
                    headers=_admin(client, sid))
    assert c.status_code == 201, c.get_json()
    from api.Modules.Monthly.Models import MonthlyPLCategory
    with db_session():
        slug = f"plc_{db.session.query(MonthlyPLCategory.id).filter_by(store_id=sid).scalar()}"
    for n, amount in enumerate(cents):
        _bank(sid, acct, amount, datetime(Y, M, 5 + n, 9), slug)
    r = _adds_up(client, sid)
    assert [x["amount"] for x in r["custom_lines"]] == [want]


def test_the_bank_charges_breakdown_adds_up_with_a_refund(client, sid):
    from api.Modules.BankSync.Services.charges import (
        bank_charges_breakdown_for_month, bank_charges_for_month,
    )
    acct = _account(sid)
    _bank(sid, acct, -3000, datetime(Y, M, 5, 9), "bank_charge", desc="FEE")
    _bank(sid, acct, 1000, datetime(Y, M, 9, 9), "bank_charge", desc="FEE REFUND")
    with db_session():
        groups = bank_charges_breakdown_for_month(db.session, sid, Y, M)
        total = bank_charges_for_month(db.session, sid, Y, M, prefix="bank_charge")
    assert sum(g["total"] for g in groups) == total == 20.0


# ── A rule asks first, like a person's click does ───────────


def test_a_rule_leaves_a_typed_check_to_a_person(client, sid):
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2000, "rent")
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    _run(client, sid)       # and it does not slip in on the next sync
    assert _slug(t) == ""
    assert _row(client, sid, t)["review_reason"] == "entries_fit"
    assert _pl(client, sid)["total_expenses"] == 2000.0


def test_same_money_links_it_and_keeps_the_rules_line(client, sid):
    acct = _account(sid)
    _rule(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000, "rent")
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _post(client, sid, t, "match", line_ids=[e]).status_code == 200
    r = _adds_up(client, sid)
    assert r["money_order_rent"] == 2000.0 and r["check_expenses"] == 0.0
    assert r["total_expenses"] == 2000.0


def test_different_money_lets_the_rule_go_on_at_once(client, sid):
    acct = _account(sid)
    _rule(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000, "a new freezer")
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _post(client, sid, t, "reject", line_ids=[e]).status_code == 200
    assert _slug(t) == RENT
    assert _adds_up(client, sid)["total_expenses"] == 4000.0


def test_none_of_these_answers_every_check_at_once(client, sid):
    acct = _account(sid)
    _rule(sid)
    old = [_entry(sid, date(Y, M - 1, d), "check_expense", 500) for d in (1, 5, 9, 13, 17, 21)]
    t = _bank(sid, acct, -50000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _slug(t) == ""
    assert _post(client, sid, t, "reject", line_ids=old).status_code == 200
    assert _slug(t) == RENT


def test_a_row_no_rule_knows_stays_to_review_after_different(client, sid):
    acct = _account(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="WHO KNOWS")
    assert _post(client, sid, t, "reject", line_ids=[e]).status_code == 200
    assert _slug(t) == ""


def test_one_typed_check_holds_back_one_bank_row(client, sid):
    """$500 every week, one of them typed: the total is right before
    anybody answers."""
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 500)
    rows = [_bank(sid, acct, -50000, datetime(Y, M, d, 9), desc="LANDLORD") for d in (3, 10, 17, 24)]
    _run(client, sid)
    assert [_slug(t) for t in rows] == ["", RENT, RENT, RENT]
    assert _adds_up(client, sid)["total_expenses"] == 2000.0


def test_two_typed_checks_hold_back_two(client, sid):
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 500)
    _entry(sid, date(Y, M, 15), "check_expense", 500)
    rows = [_bank(sid, acct, -50000, datetime(Y, M, d, 9), desc="LANDLORD") for d in (3, 10, 17, 24)]
    _run(client, sid)
    assert [_slug(t) for t in rows] == ["", RENT, "", RENT]
    assert _adds_up(client, sid)["total_expenses"] == 2000.0


def test_applying_a_rule_now_says_what_it_left(client, sid):
    acct = _account(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2000)
    _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _bank(sid, acct, -7000, datetime(Y, M, 6, 9), desc="LANDLORD LATE FEE")
    r = client.post(f"/api/v2/bank/rules/{_rule(sid)}/apply", headers=_admin(client, sid))
    assert r.get_json()["applied"] == {
        "tagged": 1, "booked": 0, "matched": 0, "locked_skipped": 0, "maybe_in_daily_book": 1,
    }


def test_a_built_in_rule_asks_too(client, sid):
    acct = _account(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2.10)
    t = _bank(sid, acct, -210, datetime(Y, M, 5, 9), desc="REMOTE DEPOSIT FEE")
    u = _bank(sid, acct, -310, datetime(Y, M, 5, 9), desc="REMOTE DEPOSIT FEE")
    _run(client, sid)
    assert _slug(t) == "" and _slug(u).startswith("bank_charge")


def test_a_refund_is_never_a_typed_checks_twin(client, sid):
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, 200000, datetime(Y, M, 5, 9), desc="LANDLORD REFUND")
    _run(client, sid)
    assert _slug(t) == RENT
    assert _adds_up(client, sid)["total_expenses"] == 0.0


# ── The check typed after the bank row ──────────────────────


def _type_check(client, sid, day, amount, note="", kind="check_expense"):
    r = client.post(
        f"/api/v2/daily/{sid}/{day.isoformat()}/line-items",
        json={"kind": kind, "amount": amount, "note": note, "at_time": ""},
        headers=_admin(client, sid),
    )
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()["id"]


def test_a_check_typed_later_puts_the_rules_row_back_to_ask(client, sid):
    acct = _account(sid)
    _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _slug(t) == RENT
    _type_check(client, sid, date(Y, M, 1), 2000, "rent")
    assert _slug(t) == ""
    assert _adds_up(client, sid)["total_expenses"] == 2000.0


def test_a_check_typed_later_puts_back_only_the_nearest_row(client, sid):
    acct = _account(sid)
    _rule(sid)
    rows = [_bank(sid, acct, -50000, datetime(Y, M, d, 9), desc="LANDLORD") for d in (3, 10, 17)]
    _run(client, sid)
    _type_check(client, sid, date(Y, M, 9), 500)
    assert [_slug(t) for t in rows] == [RENT, "", RENT]
    assert _adds_up(client, sid)["total_expenses"] == 1500.0


def test_a_persons_own_tag_stands_and_is_listed_as_twice(client, sid):
    acct = _account(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    assert _categorize(client, sid, t, RENT).status_code == 200
    e = _type_check(client, sid, date(Y, M, 1), 2000, "rent")
    assert _slug(t) == RENT
    rows = client.get("/api/v2/bank/reconcile/doubles", headers=_admin(client, sid)).get_json()["rows"]
    assert [(r["transaction"]["id"], r["typed_entry"]["id"], r["bank_entry"]) for r in rows] == [(t, e, None)]
    # "Same money": counted once, on the line the person had picked.
    assert _post(client, sid, t, "use-entry", line_id=e).status_code == 200
    r = _adds_up(client, sid)
    assert r["money_order_rent"] == 2000.0 and r["total_expenses"] == 2000.0
    assert client.get("/api/v2/bank/reconcile/doubles", headers=_admin(client, sid)).get_json()["rows"] == []


def test_two_that_a_person_said_are_different_are_not_listed_again(client, sid):
    acct = _account(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    assert _categorize(client, sid, t, RENT).status_code == 409
    assert _categorize(client, sid, t, RENT, force=True).status_code == 200
    assert client.get("/api/v2/bank/reconcile/doubles", headers=_admin(client, sid)).get_json()["rows"] == []
    # ... nor asked again when the row moves to another line.
    assert _categorize(client, sid, t, "pl_other_taxes").status_code == 200


def test_doubles_list_each_typed_check_once(client, sid):
    acct = _account(sid)
    for d in (3, 10, 17):
        _bank(sid, acct, -50000, datetime(Y, M, d, 9), RENT)
    _entry(sid, date(Y, M, 9), "check_expense", 500)
    rows = client.get("/api/v2/bank/reconcile/doubles", headers=_admin(client, sid)).get_json()["rows"]
    assert [r["transaction"]["bank_date"] for r in rows] == [f"{Y}-{M:02d}-10"]


def test_doubles_leave_out_a_check_a_waiting_row_already_asks_about(client, sid):
    acct = _account(sid)
    _rule(sid)
    _bank(sid, acct, -50000, datetime(Y, M, 10, 9), desc="LANDLORD")
    _bank(sid, acct, -50000, datetime(Y, M, 17, 9), RENT)
    _entry(sid, date(Y, M, 9), "check_expense", 500)
    assert _doubles(client, sid) == []


def test_a_row_nothing_recognises_hides_no_double(client, sid):
    acct = _account(sid)
    _bank(sid, acct, -50000, datetime(Y, M, 10, 9), desc="WHO KNOWS")
    t = _bank(sid, acct, -50000, datetime(Y, M, 17, 9), RENT)
    e = _entry(sid, date(Y, M, 9), "check_expense", 500)
    assert _doubles(client, sid) == [(t, e)]


# ── What an independent review broke (2026-12-22) ───────────

# A store as main left it: October's rent typed AND tagged by the rule.
OCT = M - 1


def _doubles(client, sid):
    rows = client.get("/api/v2/bank/reconcile/doubles", headers=_admin(client, sid)).get_json()["rows"]
    return [(r["transaction"]["id"], r["typed_entry"]["id"]) for r in rows]


def _old_double(sid, acct, rule_id, m=OCT, cents=-200000):
    from api.Modules.BankSync.Models import BankTransaction
    e = _entry(sid, date(Y, m, 1), "check_expense", -cents / 100, "rent")
    t = _bank(sid, acct, cents, datetime(Y, m, 5, 9), RENT, desc="LANDLORD LLC")
    with db_session():
        db.session.get(BankTransaction, t).matched_rule_id = rule_id
        db.session.commit()
    return e, t


@pytest.mark.parametrize("months", [1, 2, 6])
def test_an_old_double_never_moves_when_this_month_is_typed(client, sid, months):
    acct, rule = _account(sid), _rule(sid)
    old = [_old_double(sid, acct, rule, m) for m in range(M - months, M)]
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    # An old double holds back no later row ...
    assert _slug(t) == RENT and _pl(client, sid)["total_expenses"] == 2000.0
    # ... and typing this month's check changes this month only.
    _type_check(client, sid, date(Y, M, 1), 2000, "rent")
    assert _slug(t) == "" and _pl(client, sid)["total_expenses"] == 2000.0
    for m in range(M - months, M):
        assert _pl(client, sid, m=m)["total_expenses"] == 4000.0
    assert sorted(_doubles(client, sid)) == sorted((b, e) for e, b in old)
    _run(client, sid)
    assert _slug(t) == ""


def _line_url(sid, entry):
    return f"/api/v2/daily/{sid}/line-items/{entry}"


def test_a_check_typed_by_mistake_and_deleted_gives_the_row_back(client, sid):
    acct = _account(sid)
    _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    e = _type_check(client, sid, date(Y, M, 1), 2000)
    assert _slug(t) == ""
    assert client.delete(_line_url(sid, e), headers=_admin(client, sid)).status_code == 204
    assert _slug(t) == RENT and _pl(client, sid)["total_expenses"] == 2000.0


def test_a_check_given_its_right_amount_gives_the_row_back(client, sid):
    acct = _account(sid)
    _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    e = _type_check(client, sid, date(Y, M, 1), 2000)
    _run(client, sid)
    assert _slug(t) == ""
    r = client.patch(_line_url(sid, e), json={"amount": 200}, headers=_admin(client, sid))
    assert r.status_code == 200, r.get_json()
    assert _slug(t) == RENT and _pl(client, sid)["total_expenses"] == 2200.0


@pytest.mark.parametrize("undo", ["retag", "uncategorize"])
def test_different_money_can_be_taken_back(client, sid, undo):
    acct = _account(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    assert _categorize(client, sid, t, RENT, force=True).status_code == 200
    if undo == "retag":
        assert _categorize(client, sid, t, "check_expense").status_code == 200
    else:
        assert _post(client, sid, t, "uncategorize").status_code == 200
        assert _post(client, sid, t, "match", line_ids=[e]).status_code == 200
    assert _adds_up(client, sid)["total_expenses"] == 2000.0


def test_a_plain_no_is_kept_whatever_the_tag(client, sid):
    acct = _account(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="WHO KNOWS")
    assert _post(client, sid, t, "reject", line_ids=[e]).status_code == 200
    assert _categorize(client, sid, t, RENT).status_code == 200
    assert _post(client, sid, t, "uncategorize").status_code == 200
    got = client.get(f"/api/v2/bank/transactions/{t}/candidates", headers=_admin(client, sid))
    assert got.get_json()["candidates"] == []


@pytest.mark.parametrize("words", ["PC CU TRANSFER 99", "SOMETHING ELSE"])
def test_an_unknown_row_of_the_same_amount_lets_no_rule_past(client, sid, words):
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, M, 1), "check_expense", 2000, "rent")
    _bank(sid, acct, -200000, datetime(Y, M, 2, 9), desc=words)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _slug(t) == "" and _pl(client, sid)["total_expenses"] == 2000.0


def test_yes_on_one_row_lets_the_other_go_on_at_once(client, sid):
    acct = _account(sid)
    _rule(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000, "a freezer")
    c = _bank(sid, acct, -200000, datetime(Y, M, 9, 9), desc="CHECK 1042")
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert (_slug(c), _slug(t)) == ("", "")      # both ask
    assert _post(client, sid, c, "match", line_ids=[e]).status_code == 200
    assert _slug(t) == RENT and _pl(client, sid)["total_expenses"] == 4000.0
    assert _audited("bank_rule_goes_on") == [str(t)]


def _audited(action):
    from api.Modules.Audit.Models import OperatorAuditLog
    with db_session():
        return [a.target_id for a in
                db.session.query(OperatorAuditLog).filter_by(action=action).all()]


def test_a_newer_row_never_takes_the_check_an_older_one_waits_on(client, sid):
    acct = _account(sid)
    _rule(sid)
    _entry(sid, date(Y, OCT, 1), "check_expense", 2000, "rent")
    t = _bank(sid, acct, -200000, datetime(Y, OCT, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="CHECK 1050")
    _run(client, sid)
    assert _slug(t) == "" and _pl(client, sid, m=OCT)["total_expenses"] == 2000.0


# ── A check typed up to 7 days after the bank paid it (owner) ─


@pytest.mark.parametrize("day,same", [(6, True), (12, True), (13, False)])
def test_a_check_typed_after_the_bank_paid_it(client, sid, day, same):
    acct = _account(sid)
    _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    e = _type_check(client, sid, date(Y, M, day), 2000, "rent")
    assert _slug(t) == ("" if same else RENT)
    assert _pl(client, sid)["total_expenses"] == (2000.0 if same else 4000.0)
    if same:
        assert _post(client, sid, t, "match", line_ids=[e]).status_code == 200
        r = _adds_up(client, sid)
        assert r["money_order_rent"] == 2000.0 and r["total_expenses"] == 2000.0


def test_a_late_check_is_asked_about_never_linked_by_itself(client, sid):
    acct = _account(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), "check_expense", desc="CHECK 9")
    _type_check(client, sid, date(Y, M, 6), 2000)
    _run(client, sid)
    row = _row(client, sid, t)
    assert (row["books_status"], row["review_reason"]) == ("suggested", "entries_fit")


def test_next_weeks_check_goes_to_next_weeks_payment(client, sid):
    """$500 every Wednesday, the check typed the Sunday before: it is
    the next payment's, not last week's typed late."""
    acct = _account(sid)
    _rule(sid)
    a = _bank(sid, acct, -50000, datetime(Y, M, 4, 9), desc="LANDLORD")
    _run(client, sid)
    _type_check(client, sid, date(Y, M, 8), 500)
    b = _bank(sid, acct, -50000, datetime(Y, M, 11, 9), desc="LANDLORD")
    _run(client, sid)
    assert (_slug(a), _slug(b)) == (RENT, "")
    assert _pl(client, sid)["total_expenses"] == 1000.0


# ── Typing in one month never moves another ─────────────────


def test_the_rent_of_two_months_typed_a_day_late(client, sid):
    acct = _account(sid)
    _rule(sid)
    oct_ = _bank(sid, acct, -200000, datetime(Y, OCT, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    _type_check(client, sid, date(Y, OCT, 6), 2000)
    nov = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert (_slug(oct_), _slug(nov)) == ("", RENT)
    assert [_pl(client, sid, m=m)["total_expenses"] for m in (OCT, M)] == [2000.0, 2000.0]


def _months(client, sid, *months):
    """Each month's expenses (a month nothing counts in has no report)."""
    got = [client.get(f"/api/v2/monthly/{Y}/{m}", headers=_admin(client, sid)).get_json()
           for m in months]
    return [g["report"]["total_expenses"] if "report" in g else 0.0 for g in got]


def test_a_late_check_near_month_end_stays_in_its_month(client, sid):
    """Paid Oct 25, typed Oct 30, and the next payment comes Nov 2,
    nearer to the check than the one it is for."""
    acct = _account(sid)
    _rule(sid)
    oct_ = _bank(sid, acct, -200000, datetime(Y, OCT, 25, 9), desc="LANDLORD LLC")
    _entry(sid, date(Y, OCT, 30), "check_expense", 2000, "rent")
    _run(client, sid)
    nov = _bank(sid, acct, -200000, datetime(Y, M, 2, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert (_slug(oct_), _slug(nov)) == ("", RENT)
    assert _months(client, sid, OCT, M) == [2000.0, 2000.0]


def test_two_checks_that_only_fit_as_a_chain_stay_in_their_month(client, sid):
    acct = _account(sid)
    _rule(sid)
    for paid, typed in ((23, 28), (28, 31)):
        _bank(sid, acct, -200000, datetime(Y, OCT, paid, 9), desc="LANDLORD")
        _entry(sid, date(Y, OCT, typed), "check_expense", 2000)
    _run(client, sid)
    assert _months(client, sid, OCT) == [4000.0]
    _bank(sid, acct, -200000, datetime(Y, M, 3, 9), desc="LANDLORD")
    _run(client, sid)
    assert _months(client, sid, OCT, M) == [4000.0, 2000.0]


def test_an_answered_no_does_not_open_a_month_to_the_next(client, sid):
    """Oct 25 is not the September check (a person said so); Oct 22
    can be, which leaves the October check for Oct 25."""
    acct = _account(sid)
    _rule(sid)
    sep = _entry(sid, date(Y, OCT - 1, 28), "check_expense", 2000)
    _entry(sid, date(Y, OCT, 20), "check_expense", 2000)
    _bank(sid, acct, -200000, datetime(Y, OCT, 22, 9), desc="LANDLORD")
    t = _bank(sid, acct, -200000, datetime(Y, OCT, 25, 9), desc="LANDLORD")
    _run(client, sid)
    assert _post(client, sid, t, "reject", line_ids=[sep]).status_code == 200
    assert _months(client, sid, OCT - 1, OCT) == [2000.0, 2000.0]
    _bank(sid, acct, -200000, datetime(Y, M, 3, 9), desc="LANDLORD")
    _run(client, sid)
    assert _months(client, sid, OCT - 1, OCT, M) == [2000.0, 2000.0, 2000.0]


def test_a_check_another_payment_waits_on_is_not_sure(client, sid):
    """Paid Oct 27, typed Oct 30: that row waits. A November CHECK row
    without the check's number could be it too, so it asks."""
    acct = _account(sid)
    _rule(sid)
    _rule(sid, "CHECK", "check_expense")
    oct_ = _bank(sid, acct, -200000, datetime(Y, OCT, 27, 9), desc="LANDLORD")
    _entry(sid, date(Y, OCT, 30), "check_expense", 2000)
    _run(client, sid)
    c = _bank(sid, acct, -200000, datetime(Y, M, 6, 9), desc="CHECK 77")
    _run(client, sid)
    assert _row(client, sid, c)["books_status"] == "suggested"
    assert _slug(oct_) == "" and _months(client, sid, OCT) == [2000.0]


def test_a_check_after_month_end_waits_for_its_own_payment(client, sid):
    """Rent paid Oct 30; another $2,000 check typed Nov 3 clears Nov 10."""
    acct = _account(sid)
    _rule(sid)
    _bank(sid, acct, -200000, datetime(Y, OCT, 30, 9), desc="LANDLORD LLC")
    _run(client, sid)
    _type_check(client, sid, date(Y, M, 3), 2000)
    assert _months(client, sid, OCT, M) == [2000.0, 2000.0]
    nov = _bank(sid, acct, -200000, datetime(Y, M, 10, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _slug(nov) == "" and _doubles(client, sid) == []
    assert _months(client, sid, OCT, M) == [2000.0, 2000.0]


def test_a_check_linked_by_its_number_lets_the_other_row_go(client, sid):
    """In the same sync, not in the next one."""
    acct = _account(sid)
    _rule(sid)
    _rule(sid, "CHECK", "check_expense")
    _entry(sid, date(Y, M, 1), "check_expense", 2000, "1042")
    t = _bank(sid, acct, -200000, datetime(Y, M, 4, 9), desc="LANDLORD LLC")
    c = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="CHECK 1042")
    _run(client, sid)
    assert _row(client, sid, c)["books_status"] == "matched"
    assert _slug(t) == RENT and _pl(client, sid)["total_expenses"] == 4000.0


def test_a_late_check_with_the_banks_number_links_when_typed(client, sid):
    acct = _account(sid)
    c = _bank(sid, acct, -200000, datetime(Y, M, 2, 9), "check_expense", desc="CHECK 1042")
    _type_check(client, sid, date(Y, M, 6), 2000, "1042")
    assert _row(client, sid, c)["books_status"] == "matched"
    assert _pl(client, sid)["total_expenses"] == 2000.0


def test_a_forgotten_old_check_leaves_later_months_and_is_listed(client, sid):
    acct = _account(sid)
    _rule(sid)
    rows = [_bank(sid, acct, -200000, datetime(Y, m, 5, 9), desc="LANDLORD LLC")
            for m in (M - 2, M - 1)]
    _run(client, sid)
    e = _type_check(client, sid, date(Y, M - 3, 20), 2000)
    assert [_slug(t) for t in rows] == [RENT, RENT]
    assert _doubles(client, sid) == [(rows[0], e)]


def test_a_row_whose_rule_is_off_keeps_its_line_and_is_listed(client, sid):
    from api.Modules.BankSync.Models import BankRule
    acct = _account(sid)
    rule = _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    with db_session():
        db.session.get(BankRule, rule).enabled = False
        db.session.commit()
    e = _type_check(client, sid, date(Y, M, 1), 2000)
    assert _slug(t) == RENT and _doubles(client, sid) == [(t, e)]


@pytest.mark.parametrize("how", ["delete", "amount", "no"])
def test_only_the_row_that_waited_goes_on(client, sid, how):
    """An August row nobody answered has nothing to do with it."""
    acct = _account(sid)
    aug = _bank(sid, acct, -200000, datetime(Y, 8, 5, 9), desc="LANDLORD LLC")
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _rule(sid)       # saved for new rows only: no run yet
    if how == "delete":
        r = client.delete(_line_url(sid, e), headers=_admin(client, sid))
    elif how == "amount":
        r = client.patch(_line_url(sid, e), json={"amount": 2100}, headers=_admin(client, sid))
    else:
        r = _post(client, sid, t, "reject", line_ids=[e])
    assert r.status_code in (200, 204)
    assert (_slug(aug), _slug(t)) == ("", RENT)
    if how != "no":
        assert _audited("bank_rule_goes_on") == [str(t)]


def test_the_rules_are_read_once_however_many_rows_wait(client, sid):
    acct = _account(sid)
    _rule(sid)
    def cost():
        return _count(lambda: _doubles(client, sid)), _count(lambda: _run(client, sid))
    def add(n, base):
        for k in range(n):
            _entry(sid, date(Y, M, 1), "check_expense", base + k)
            _bank(sid, acct, -(base + k) * 100, datetime(Y, M, 5, 9), desc="CHECK 1")
        _bank(sid, acct, -base * 100, datetime(Y, M, 6, 9), RENT)
    add(1, 100)
    few = cost()
    add(30, 1000)
    many = cost()
    assert many[0] <= few[0] + 3 and many[1] <= few[1] + 3


def test_the_row_that_replaces_a_voided_one_meets_the_typed_check(client, sid):
    from api.Modules.BankSync.Models import BankTransaction
    acct = _account(sid)
    _rule(sid)
    e = _entry(sid, date(Y, M, 1), "check_expense", 2000, "rent")
    old = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    assert _post(client, sid, old, "match", line_ids=[e]).status_code == 200
    with db_session():
        db.session.get(BankTransaction, old).status = "void"
        db.session.commit()
    t = _bank(sid, acct, -200000, datetime(Y, M, 6, 9), desc="LANDLORD LLC")
    _run(client, sid)
    assert _slug(t) == "" and _pl(client, sid)["total_expenses"] == 2000.0
    assert _post(client, sid, t, "match", line_ids=[e]).status_code == 200
    assert _pl(client, sid)["total_expenses"] == 2000.0


def test_a_row_sent_back_to_ask_is_in_the_audit_log(client, sid):
    acct = _account(sid)
    _rule(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), desc="LANDLORD LLC")
    _run(client, sid)
    _type_check(client, sid, date(Y, M, 1), 2000)
    assert _audited("bank_row_asks_again") == [str(t)]


def test_a_thousand_checks_of_one_amount(client, sid):
    """Once a RecursionError: the sync then did nothing for the store."""
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services.reconcile import TwinGuard

    guard = TwinGuard.__new__(TwinGuard)
    guard.entry_of, guard._row_of, guard._choices, guard.skip = {}, {}, {}, set()
    n = 3000
    # Row i may be entry i or i + 1; the last one has only entry 0 left
    # to push for, so every other row has to move.
    fits = {i: [i, i + 1] for i in range(n)} | {n: [0]}
    guard.fits = lambda t, slug: fits[t.id]
    assert all(guard.claim(BankTransaction(id=i), RENT) for i in range(n))
    assert guard.claim(BankTransaction(id=n), RENT)
    assert sorted(guard.entry_of.values()) == list(range(n + 1))


def _count(work):
    """How many queries `work` sends."""
    from sqlalchemy import event
    seen = []
    def hook(*_):
        seen.append(1)
    event.listen(db.engine, "before_cursor_execute", hook)
    try:
        work()
    finally:
        event.remove(db.engine, "before_cursor_execute", hook)
    return len(seen)


def test_reading_the_doubles_costs_the_same_for_one_or_forty(client, sid):
    acct, rule = _account(sid), _rule(sid)
    _old_double(sid, acct, rule, cents=-100000)
    assert len(_doubles(client, sid)) == 1
    one = _count(lambda: _doubles(client, sid))
    for k in range(39):
        _old_double(sid, acct, rule, cents=-(100100 + k))
    assert len(_doubles(client, sid)) == 40
    assert _count(lambda: _doubles(client, sid)) <= one + 2


def test_same_money_needs_the_bank_right_and_the_stores_own_rows(client, sid):
    acct = _account(sid)
    t = _bank(sid, acct, -200000, datetime(Y, M, 5, 9), RENT)
    far = _entry(sid, date(Y, M, 20), "check_expense", 2000)
    assert _post(client, sid, t, "use-entry", line_id=far).status_code == 422
    assert _post(client, sid, t, "use-entry", line_id=999999).status_code == 404
    assert _slug(t) == RENT


# More on a computer: RANDOM_STORES=250 pytest ...
SEEDS = sorted({*range(int(os.environ.get("RANDOM_STORES", 8))), 9, 13, 38})


# ── The second check: random stores against a plain hand count ──


@pytest.mark.parametrize("seed", SEEDS)
def test_random_stores_count_each_payment_once(client, sid, seed):
    """Written checks of few amounts (so they collide), some typed in
    the daily book, some on a bank row a rule knows, typed before or
    after the row came in; and refunds. Every total is worked out here
    by counting: payments the bank saw + typed checks it has not."""
    import random
    from api.Modules.BankSync.Services import reconcile
    rnd = random.Random(seed)
    acct = _account(sid)
    _rule(sid)
    typed: list[tuple[int, int]] = []       # (day, dollars)
    bank: list[tuple[int, int]] = []
    refunds = 0
    steps = ["bank"] * 7 + ["typed"] * 5 + ["refund"] * 2 + ["run"] * 4
    rnd.shuffle(steps)
    for step in steps:
        day, amount = rnd.randint(1, 28), rnd.choice((100, 200))
        if step == "bank":
            _bank(sid, acct, -amount * 100, datetime(Y, M, day, 9), desc="LANDLORD")
            bank.append((day, amount))
        elif step == "refund":
            _bank(sid, acct, 1000, datetime(Y, M, day, 9), desc="LANDLORD REFUND")
            refunds += 10
        elif step == "typed":
            _type_check(client, sid, date(Y, M, day), amount)
            typed.append((day, amount))
        else:
            _run(client, sid)
    _run(client, sid)

    # The most typed checks a bank row can stand for (typed on or
    # before its day, or up to 7 days late), worked out the slow way.
    def most(rows, checks):
        if not rows:
            return 0
        (d, a), rest = rows[0], rows[1:]
        best = most(rest, checks)
        for n, (cd, ca) in enumerate(checks):
            if ca == a and cd <= d + 7:
                best = max(best, 1 + most(rest, checks[:n] + checks[n + 1:]))
        return best

    want = (sum(a for _, a in bank) + sum(a for _, a in typed) - refunds
            - sum(a * most([r for r in bank if r[1] == a], [c for c in typed if c[1] == a])
                  for a in (100, 200)))
    r = _adds_up(client, sid)
    assert r["total_expenses"] == want, (bank, typed)
    with db_session():
        assert reconcile.possible_doubles(db.session, sid) == []


@pytest.mark.parametrize("seed", SEEDS)
def test_random_next_months_payments_never_move_a_month_end(client, sid, seed):
    """Payments and checks packed around the end of October, then only
    November's payments come in, a sync after each. (No check number
    here is one a check was typed with: that is proof, and moves it.)"""
    import random
    rnd = random.Random(seed)
    acct = _account(sid)
    _rule(sid)
    _rule(sid, "CHECK", "check_expense")
    # A "Check expense" tag counts only once it is booked or linked, so
    # the payments are counted by hand in the stores without one.
    words = ["LANDLORD", "CHECK 77"] if seed % 2 else ["LANDLORD"]
    paid = rnd.randint(1, 4)
    for _ in range(paid):
        _bank(sid, acct, -10000, datetime(Y, OCT, rnd.randint(20, 31), 9), desc=rnd.choice(words))
    for _ in range(rnd.randint(1, 4)):
        _entry(sid, date(Y, OCT, rnd.randint(20, 31)), "check_expense", 100,
               rnd.choice(["", "", "1042"]))
    _run(client, sid)
    october = _months(client, sid, OCT)
    for _ in range(3):
        _bank(sid, acct, -10000, datetime(Y, M, rnd.randint(1, 8), 9), desc=rnd.choice(words))
        _run(client, sid)
        assert _months(client, sid, OCT) == october
    if len(words) == 1:
        assert sum(_months(client, sid, OCT, M)) >= 100 * (paid + 3)


@pytest.mark.parametrize("seed", SEEDS)
def test_random_work_this_month_never_moves_an_old_one(client, sid, seed):
    """Stores main left with old doubles (some of them other money),
    rows that still wait and rows the rule tagged, then a month of
    typing, deleting, answering and syncing: every past month reads as
    it did, whatever the bank's words are."""
    import random
    rnd = random.Random(seed)
    acct, rule = _account(sid), _rule(sid)
    past = [M - 2, M - 1]
    for m in past:
        for cents in rnd.sample((-10000, -20000), rnd.randint(1, 2)):
            _old_double(sid, acct, rule, m, cents)
        for _ in range(rnd.randint(0, 2)):
            day, cents = rnd.randint(1, 28), rnd.choice((-10000, -20000))
            _bank(sid, acct, cents, datetime(Y, m, day, 9), desc=rnd.choice(["LANDLORD", "CHECK 7"]))
            if rnd.random() < .5:
                _entry(sid, date(Y, m, rnd.randint(1, day)), "check_expense", -cents / 100)
    _run(client, sid)
    before = [_pl(client, sid, m=m)["total_expenses"] for m in past]
    typed = []
    for step in rnd.choices(["bank", "typed", "delete", "run"], [6, 5, 2, 3], k=16):
        day, amount = rnd.randint(1, 28), rnd.choice((100, 200))
        if step == "bank":
            words = rnd.choice(["LANDLORD", "LANDLORD", "CHECK 1042", "WHO KNOWS"])
            _bank(sid, acct, -amount * 100, datetime(Y, M, day, 9), desc=words)
        elif step == "typed":
            typed.append(_type_check(client, sid, date(Y, M, day), amount))
        elif step == "delete" and typed:
            e = typed.pop(rnd.randrange(len(typed)))
            assert client.delete(_line_url(sid, e), headers=_admin(client, sid)).status_code == 204
        elif step == "run":
            _run(client, sid)
        assert [_pl(client, sid, m=m)["total_expenses"] for m in past] == before, step
