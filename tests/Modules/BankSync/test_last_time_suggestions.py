"""Reconcile's "Last time: X" and "Use it" (owner 2026-11-27: one
click; moved from the Monthly P&L to Reconcile 2026-12-23, the one
place a bank row is answered) — Monthly `suggestions.py`, INVARIANTS
"Suggestions".

* the store's newest tag for the same words, same direction;
* a platform rule template no longer suggests anything (removed,
  owner 2026-12-04), even a row left in its table;
* nothing suggested for a category the store cannot pick, nor on a row
  already answered;
* Use it (one row / the ones shown) tags through the normal write path,
  leaves locked days and possible doubles to a person, writes one
  audit row;
* `bank_sync.update` gates it; store scope.
"""
from datetime import date, datetime

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Monthly.test_transactions_ledger import (
    M, Y, _account, _bank, _entry, _flags, _h, _msb_day,
)

URL = "/api/v2/bank/transactions"
ACCEPT = "/api/v2/bank/suggestions/accept"


def _admin(client, sid):
    return _h(login_admin(client, sid))


def _rows(client, sid, **params):
    body = client.get(
        URL, query_string={"per_page": 200, **params},
        headers=_admin(client, sid),
    ).get_json()
    return body, {r["description"]: r for r in body["rows"]}


def _tagged_before(sid, acct, desc, target):
    """The store tagged a row with these words before (September):
    the history a suggestion comes from."""
    return _bank(sid, acct, -1000, datetime(Y, 9, 7), target, desc=desc)


def _slug(txn_id):
    from api.Modules.BankSync.Models import BankTransaction
    with db_session():
        return db.session.get(BankTransaction, txn_id).category_slug


def test_description_words_drop_what_changes_every_time():
    from api.Modules.Monthly.Services.suggestions import description_words
    assert description_words("SQUARE INC 8834412 04/29") == "SQUARE INC"
    assert description_words("Remote deposit fee 2026-05-06") == "REMOTE DEPOSIT FEE"
    assert description_words("123456") == "123456"


def test_history_suggests_the_stores_newest_tag_for_the_same_words(
    client, test_store_id,
):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    _bank(sid, acct, -4000, datetime(Y, 9, 7), "pl_accounting_charges", desc="SQUARE INC 111")
    _bank(sid, acct, -4100, datetime(Y, 10, 7), "pl_credit_card_fees", desc="SQUARE INC 222")
    _bank(sid, acct, -4200, datetime(Y, M, 7), desc="SQUARE INC 333")
    # Same words, money the other way: no suggestion.
    _bank(sid, acct, 900, datetime(Y, M, 8), desc="SQUARE INC 444")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)
    _, rows = _rows(client, sid)
    assert rows["SQUARE INC 333"]["suggested_slug"] == "pl_credit_card_fees"
    assert rows["SQUARE INC 444"]["suggested_slug"] == ""


def test_a_left_over_platform_template_suggests_nothing(client, test_store_id):
    from api.Modules.BankSync.Models import BankRuleTemplate
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    with db_session():
        db.session.add(BankRuleTemplate(
            name="QUICKBOOKS", enabled=True, desc_match_type="contains",
            desc_match_value="QUICKBOOKS", sign_filter="debit",
            target_kind="pl_accounting_charges",
        ))
        db.session.commit()
    _bank(sid, acct, -3000, datetime(Y, M, 7), desc="INTUIT QUICKBOOKS 99")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)
    _, rows = _rows(client, sid)
    r = rows["INTUIT QUICKBOOKS 99"]
    assert r["suggested_slug"] == ""


def test_no_suggestion_for_a_category_the_store_cannot_pick(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    # Tagged before to a bank charge line of an account the store
    # does not have: no longer a category it can pick.
    _tagged_before(sid, acct, "MYSTERY CO", "bank_charge_9999")
    _bank(sid, acct, -3000, datetime(Y, M, 7), desc="MYSTERY CO")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)
    _, rows = _rows(client, sid)
    assert rows["MYSTERY CO"]["suggested_slug"] == ""


def test_tagged_rows_carry_no_suggestion(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    _tagged_before(sid, acct, "QUICKBOOKS", "pl_accounting_charges")
    _bank(sid, acct, -3000, datetime(Y, M, 7), "internal_transfer", desc="QUICKBOOKS")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)
    _, rows = _rows(client, sid)
    assert rows["QUICKBOOKS"]["suggested_slug"] == ""


# ── Accept ──────────────────────────────────────────────────


def test_accept_all_tags_every_suggestion(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    _tagged_before(sid, acct, "QUICKBOOKS", "pl_accounting_charges")
    _tagged_before(sid, acct, "SQUARE", "pl_credit_card_fees")
    a = _bank(sid, acct, -3000, datetime(Y, M, 7), desc="QUICKBOOKS 1")
    b = _bank(sid, acct, -4500, datetime(Y, M, 8), desc="SQUARE 2")
    c = _bank(sid, acct, -999, datetime(Y, M, 9), desc="ZELLE")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)

    resp = client.post(ACCEPT, json={"txn_ids": [a, b, c]}, headers=_admin(client, sid))
    assert resp.status_code == 200, resp.text
    assert resp.get_json() == {"accepted": 2, "locked": 0, "maybe_in_daily_book": 0}
    assert (_slug(a), _slug(b), _slug(c)) == (
        "pl_accounting_charges", "pl_credit_card_fees", "",
    )
    report = client.get(
        f"/api/v2/monthly/{Y}/{M}", headers=_admin(client, sid),
    ).get_json()["report"]
    assert report["accounting_charges"] == 30.0
    assert report["credit_card_fees"] == 45.0
    with db_session():
        audit = db.session.query(OperatorAuditLog).filter_by(
            action="accept_bank_suggestions",
        ).all()
    assert len(audit) == 1 and "accepted=2" in audit[0].summary


def test_accept_one_row(client, test_store_id):
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    _tagged_before(sid, acct, "QUICKBOOKS", "pl_accounting_charges")
    a = _bank(sid, acct, -3000, datetime(Y, M, 7), desc="QUICKBOOKS 1")
    b = _bank(sid, acct, -3100, datetime(Y, M, 8), desc="QUICKBOOKS 2")
    _msb_day(sid, date(Y, M, 1), taxable_sales=1.0)
    resp = client.post(ACCEPT, json={"txn_ids": [a]}, headers=_admin(client, sid))
    assert resp.get_json()["accepted"] == 1
    assert (_slug(a), _slug(b)) == ("pl_accounting_charges", "")


def test_accept_leaves_possible_doubles_and_locked_days_to_review(
    client, test_store_id,
):
    from api.Modules.DailyBook.Models import DailyReport
    sid = test_store_id
    _flags(sid)
    acct = _account(sid)
    _tagged_before(sid, acct, "CHECK", "pl_accounting_charges")
    _tagged_before(sid, acct, "HOME DEPOT", "cash_expense")
    _entry(sid, date(Y, M, 3), "check_expense", 180.0)
    twin = _bank(sid, acct, -18000, datetime(Y, M, 20), desc="CHECK 2001")
    shut = _bank(sid, acct, -6000, datetime(Y, M, 21), desc="HOME DEPOT 5")
    with db_session():
        db.session.add(DailyReport(
            store_id=sid, report_date=date(Y, M, 21), locked_at=datetime(Y, M, 22),
        ))
        db.session.commit()
    resp = client.post(ACCEPT, json={"txn_ids": [twin, shut]}, headers=_admin(client, sid))
    assert resp.get_json() == {"accepted": 0, "locked": 1, "maybe_in_daily_book": 0}
    # The twin has its own question (which entry is it?), no "last time".
    _, rows = _rows(client, sid)
    assert rows["CHECK 2001"]["review_reason"] == "entries_fit"
    assert rows["CHECK 2001"]["suggested_slug"] == ""
    assert (_slug(twin), _slug(shut)) == ("", "")


def test_accept_needs_bank_update(client, test_store_id):
    sid = test_store_id
    acct = _account(sid)
    _tagged_before(sid, acct, "QUICKBOOKS", "pl_accounting_charges")
    a = _bank(sid, acct, -3000, datetime(Y, M, 7), desc="QUICKBOOKS 1")
    assert client.post(ACCEPT, json={"txn_ids": [a]}).status_code == 401
    # No ids is not "every row": the page says which ones it showed.
    assert client.post(
        ACCEPT, json={"txn_ids": []}, headers=_admin(client, sid)).status_code == 422
    c, jwt = make_employee_client(sid, username_suffix="viewer", permissions={
        "monthly": {"read": True, "update": True},
        "bank_sync": {"read": True, "update": False},
    })
    assert c.post(ACCEPT, json={"txn_ids": [a]}, headers=_h(jwt)).status_code == 403
    assert _slug(a) == ""
    c, jwt = make_employee_client(sid, username_suffix="tagger", permissions={
        "bank_sync": {"read": True, "update": True},
    })
    assert c.post(ACCEPT, json={"txn_ids": [a]}, headers=_h(jwt)).get_json()["accepted"] == 1
    assert _slug(a) == "pl_accounting_charges"


def test_accept_touches_only_this_stores_rows(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        other = Store(name="Other sugg", slug="other-sugg", plan="trial")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    _flags(test_store_id)
    _flags(other_id)
    acct = _account(other_id, acct="fcacc_other_sugg")
    _tagged_before(other_id, acct, "QUICKBOOKS", "pl_accounting_charges")
    theirs = _bank(other_id, acct, -3000, datetime(Y, M, 7), desc="QUICKBOOKS")
    resp = client.post(
        ACCEPT, json={"txn_ids": [theirs]}, headers=_admin(client, test_store_id),
    )
    assert resp.get_json()["accepted"] == 0
    assert _slug(theirs) == ""
