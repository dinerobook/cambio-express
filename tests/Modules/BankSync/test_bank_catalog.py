"""Bank & rules (owner, 2026-12-18, Q25-Q28) — BankSync INVARIANTS
"The bank and its rules".

* the superadmin keeps the banks (System → Banks): add a bank with its
  accounts, transfer words and rules; edit a built-in one (a row
  replaces it) and reset it; delete an added bank only while no store
  picked it; audited; staff need ``sa_banks`` (grant / deny); a store
  login cannot touch it;
* a store sees its bank's rules and turns each one on or off
  (``bank_sync.update``; read with ``bank_sync.read``), audited; a rule
  that is off tags nothing new, a row it tagged before keeps its tag;
* a store picks an added bank in Money services like Nizari, and that
  bank's rules and transfer words are the ones that run;
* changing the bank: its rules apply from the day picked (today unless
  one is sent) and all start on; older rows are never matched by them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, login_superadmin, make_employee_client
from tests.Modules.Staff.test_staff import _login, _role, _staff

BANKS = "/api/v2/superadmin/banks"
RULES = "/api/v2/bank/builtin-rules"
MONEY = "/api/v2/admin/money-services"
MON = date(2026, 11, 9)


def _h(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sa(client):
    return _h(login_superadmin(client))


@pytest.fixture
def admin(client, test_store_id):
    return _h(login_admin(client, test_store_id))


def _set(store_id, **values):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, store_id)
        for k, v in values.items():
            setattr(store, k, v)
        db.session.commit()


def _store(store_id, key):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return getattr(db.session.get(Store, store_id), key)


@pytest.fixture(autouse=True)
def _clean(test_store_id):
    yield
    from api.Modules.BankSync.Models import BankCatalog, BankTransaction, StripeBankAccount
    _set(test_store_id, msb_bank=None, msb_bank_account_id=None,
         msb_bank_since=None, msb_bank_rules_off=None)
    with db_session():
        db.session.query(BankCatalog).delete()
        db.session.query(BankTransaction).filter_by(store_id=test_store_id).delete()
        db.session.query(StripeBankAccount).filter_by(store_id=test_store_id).delete()
        db.session.commit()


_N = [0]


def _account(store_id, last4):
    from api.Modules.BankSync.Models import StripeBankAccount
    _N[0] += 1
    with db_session():
        a = StripeBankAccount(store_id=store_id, stripe_account_id=f"fca_cat_{_N[0]}",
                              institution_name="Bank", last4=last4, enabled=True)
        db.session.add(a)
        db.session.commit()
        return a.id


def _txn(store_id, acct, desc, day=MON, cents=-1500):
    from api.Modules.BankSync.Models import BankTransaction
    _N[0] += 1
    with db_session():
        t = BankTransaction(
            store_id=store_id, stripe_bank_account_id=acct,
            stripe_transaction_id=f"txn_cat_{_N[0]}", amount_cents=cents,
            description=desc, category_slug="", status="posted",
            posted_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=10),
        )
        db.session.add(t)
        db.session.commit()
        return t.id


def _tag(store_id, tid):
    """The tag the store's bank rules give the row now."""
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    from api.Modules.BankSync.Services.msb_banks import match_bank_rule
    from api.Modules.Tenancy.Models import Store
    with db_session():
        t = db.session.get(BankTransaction, tid)
        return match_bank_rule(
            t, db.session.get(StripeBankAccount, t.stripe_bank_account_id),
            db.session.get(Store, store_id),
        )


LONE_STAR = {
    "name": "Lone Star Credit Union",
    "accounts": ["MSB account"],
    "transfer_words": ["ls xfer"],
    "rules": [{"words": "analysis charge", "msb_only": False},
              {"words": "MSB SERVICE FEE", "msb_only": True}],
}


# ── The superadmin's list ──────────────────────────────────


def test_the_built_in_banks_are_listed(client, sa):
    rows = {r["key"]: r for r in client.get(BANKS, headers=sa).json()["rows"]}
    assert rows["nizari"]["built_in"] and not rows["nizari"]["edited"]
    assert "MSB W/D FEE" in [r["words"] for r in rows["nizari"]["rules"]]
    assert rows["nizari"]["transfer_words"] == ["PC CU TRANSFER"]
    assert rows["other"]["rules"] == []


def test_the_superadmin_adds_edits_and_deletes_a_bank(client, sa):
    from api.Modules.Audit.Models import SuperadminAuditLog
    resp = client.post(BANKS, headers=sa, json=LONE_STAR)
    assert resp.status_code == 201, resp.text
    bank = resp.json()["bank"]
    assert bank["key"] == "lone_star_credit_union"
    assert [r["words"] for r in bank["rules"]] == ["ANALYSIS CHARGE", "MSB SERVICE FEE"]
    assert bank["rules"][1]["msb_only"] is True
    assert bank["transfer_words"] == ["LS XFER"]
    assert not bank["built_in"] and bank["edited"]
    # A key is taken once; a name is needed; a rule once.
    assert client.post(BANKS, headers=sa, json=LONE_STAR).status_code == 422
    assert client.post(BANKS, headers=sa, json={**LONE_STAR, "key": "nizari"}).status_code == 422
    assert client.post(BANKS, headers=sa, json={**LONE_STAR, "key": "x2", "rules": [
        {"words": "fee"}, {"words": "FEE"}]}).status_code == 422
    assert client.post(BANKS, headers=sa, json={**LONE_STAR, "key": "x3", "accounts": [" "]}).status_code == 422
    resp = client.put(f"{BANKS}/{bank['key']}", headers=sa, json={**LONE_STAR, "rules": []})
    assert resp.status_code == 200 and resp.json()["bank"]["rules"] == []
    assert client.put(f"{BANKS}/nope", headers=sa, json=LONE_STAR).status_code == 404
    assert client.delete(f"{BANKS}/{bank['key']}", headers=sa).status_code == 200
    assert client.delete(f"{BANKS}/{bank['key']}", headers=sa).status_code == 404
    with db_session():
        actions = {a.action for a in db.session.query(SuperadminAuditLog)}
    assert {"create_bank", "update_bank", "delete_bank"} <= actions


def test_editing_nizari_replaces_it_and_reset_brings_it_back(client, sa, test_store_id):
    acct = _account(test_store_id, "0210")
    tid = _txn(test_store_id, acct, "MSB W/D FEE")
    assert _tag(test_store_id, tid) == "bank_charge_210"
    resp = client.put(f"{BANKS}/nizari", headers=sa, json={
        "name": "Nizari Progressive FCU", "accounts": ["Operating account", "MSB account"],
        "transfer_words": ["PC CU TRANSFER"], "rules": [{"words": "MONTHLY SERVICE FEE"}]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["bank"]["edited"] and resp.json()["bank"]["built_in"]
    # A store that never picked a bank runs Nizari as the superadmin keeps it.
    assert _tag(test_store_id, tid) is None
    # A built-in bank is reset, never deleted.
    assert client.delete(f"{BANKS}/nizari", headers=sa).status_code == 200
    assert client.delete(f"{BANKS}/nizari", headers=sa).status_code == 404
    assert _tag(test_store_id, tid) == "bank_charge_210"
    rows = {r["key"]: r for r in client.get(BANKS, headers=sa).json()["rows"]}
    assert rows["nizari"]["name"] == "Nizari Progressive Federal Credit Union"


def test_a_bank_a_store_picked_is_not_deleted(client, sa, admin, test_store_id):
    key = client.post(BANKS, headers=sa, json=LONE_STAR).json()["bank"]["key"]
    assert client.put(MONEY, headers=admin, json={"msb_bank": key}).status_code == 200
    rows = {r["key"]: r for r in client.get(BANKS, headers=sa).json()["rows"]}
    assert rows[key]["stores"] == 1
    assert client.delete(f"{BANKS}/{key}", headers=sa).status_code == 409


def test_staff_need_the_banks_box(client, sa):
    none = _role(client, sa, "No banks", [])
    view = _role(client, sa, "Banks view", ["sa_banks.read"])
    full = _role(client, sa, "Banks full", [
        "sa_banks.read", "sa_banks.create", "sa_banks.update", "sa_banks.delete"])
    _staff(client, sa, "nobank", none)
    _staff(client, sa, "viewbank", view)
    _staff(client, sa, "fullbank", full)
    h_none, h_view, h_full = (_login(client, n) for n in ("nobank", "viewbank", "fullbank"))
    assert client.get(BANKS, headers=h_none).status_code == 403
    assert client.get(BANKS, headers=h_view).status_code == 200
    assert client.post(BANKS, headers=h_view, json=LONE_STAR).status_code == 403
    assert client.post(BANKS, headers=h_full, json=LONE_STAR).status_code == 201
    assert client.put(f"{BANKS}/lone_star_credit_union", headers=h_view, json=LONE_STAR).status_code == 403
    assert client.delete(f"{BANKS}/lone_star_credit_union", headers=h_view).status_code == 403
    assert client.delete(f"{BANKS}/lone_star_credit_union", headers=h_full).status_code == 200


def test_a_store_login_cannot_touch_the_banks(client, admin):
    assert client.get(BANKS, headers=admin).status_code == 403
    assert client.post(BANKS, headers=admin, json=LONE_STAR).status_code == 403


# ── The store's rules ──────────────────────────────────────


def test_a_store_sees_its_banks_rules(client, admin):
    body = client.get(RULES, headers=admin).json()
    assert body["bank_key"] == "nizari" and body["picked"] is False
    assert body["since"] == ""
    assert all(r["on"] for r in body["rules"])
    assert {"words": "REMOTE DEPOSIT FEE", "msb_only": True, "on": True} in body["rules"]


def test_a_store_turns_a_rule_off_and_on(client, admin, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    acct = _account(test_store_id, "0230")
    tid = _txn(test_store_id, acct, "MSB W/D FEE 11/09")
    resp = client.put(RULES, headers=admin, json={"words": "msb w/d fee", "on": False})
    assert resp.status_code == 200, resp.text
    off = {r["words"]: r["on"] for r in resp.json()["rules"]}
    assert off["MSB W/D FEE"] is False and off["CHECK DEPOSIT FEE"] is True
    assert _tag(test_store_id, tid) is None
    assert client.put(RULES, headers=admin, json={"words": "MSB W/D FEE", "on": True}).status_code == 200
    assert _tag(test_store_id, tid) == "bank_charge_230"
    assert client.put(RULES, headers=admin, json={"words": "NOT A RULE", "on": False}).status_code == 422
    with db_session():
        n = db.session.query(OperatorAuditLog).filter(
            OperatorAuditLog.target_type == "bank_rule",
            OperatorAuditLog.summary.like("builtin on=%")).count()
    assert n >= 2


def test_a_row_a_rule_tagged_keeps_its_tag_when_the_rule_goes_off(client, admin, test_store_id):
    from api.Modules.BankSync.Models import BankTransaction
    from api.Modules.BankSync.Services import engine
    acct = _account(test_store_id, "0210")
    tid = _txn(test_store_id, acct, "BELOW AVG BAL FEE")
    with db_session():
        engine.run(db.session, test_store_id)
        db.session.commit()
    client.put(RULES, headers=admin, json={"words": "BELOW AVG BAL FEE", "on": False})
    later = _txn(test_store_id, acct, "BELOW AVG BAL FEE", day=MON + timedelta(days=1))
    with db_session():
        engine.run(db.session, test_store_id)
        db.session.commit()
        assert db.session.get(BankTransaction, tid).category_slug == "bank_charge_210"
        assert not db.session.get(BankTransaction, later).category_slug


def test_the_rules_need_the_bank_box(client, test_store_id):
    _c, none = make_employee_client(test_store_id, username_suffix="bkrnone", permissions={
        "bank_sync": {"read": False}})
    _c, read = make_employee_client(test_store_id, username_suffix="bkrread", permissions={
        "bank_sync": {"read": True, "update": False}})
    _c, full = make_employee_client(test_store_id, username_suffix="bkrfull", permissions={
        "bank_sync": {"read": True, "update": True}})
    body = {"words": "MSB W/D FEE", "on": False}
    assert client.get(RULES, headers=_h(none)).status_code == 403
    assert client.get(RULES, headers=_h(read)).status_code == 200
    assert client.put(RULES, headers=_h(read), json=body).status_code == 403
    assert client.put(RULES, headers=_h(full), json=body).status_code == 200


# ── Picking and changing the bank ──────────────────────────


def test_a_store_picks_an_added_bank_and_its_rules_run(client, sa, admin, test_store_id):
    key = client.post(BANKS, headers=sa, json=LONE_STAR).json()["bank"]["key"]
    banks = client.get(MONEY, headers=admin).json()["settings"]["banks"]
    assert key in [b["key"] for b in banks]
    resp = client.put(MONEY, headers=admin, json={"msb_bank": key, "msb_bank_since": MON.isoformat()})
    assert resp.status_code == 200, resp.text
    assert resp.json()["settings"]["msb_bank_since"] == MON.isoformat()
    acct = _account(test_store_id, "4455")
    assert _tag(test_store_id, _txn(test_store_id, acct, "ANALYSIS CHARGE OCT")) == "bank_charge_4455"
    assert _tag(test_store_id, _txn(test_store_id, acct, "MSB W/D FEE")) is None
    body = client.get(RULES, headers=admin).json()
    assert body["bank_key"] == key and body["picked"] and body["transfer_words"] == ["LS XFER"]
    from api.Modules.BankSync.Services.transfers import transfer_words
    from api.Modules.Tenancy.Models import Store
    with db_session():
        assert transfer_words(db.session.get(Store, test_store_id)) == ("LS XFER",)


def test_a_new_bank_runs_from_the_day_picked_and_all_its_rules_start_on(client, admin, test_store_id):
    client.put(RULES, headers=admin, json={"words": "MSB W/D FEE", "on": False})
    assert _store(test_store_id, "msb_bank_rules_off")
    # Picking Nizari when Nizari already ran changes nothing.
    client.put(MONEY, headers=admin, json={"msb_bank": "nizari"})
    assert _store(test_store_id, "msb_bank_since") is None
    assert _store(test_store_id, "msb_bank_rules_off")
    acct = _account(test_store_id, "0210")
    before = _txn(test_store_id, acct, "MONTHLY SERVICE FEE", day=MON)
    after = _txn(test_store_id, acct, "MONTHLY SERVICE FEE", day=MON + timedelta(days=3))
    client.put(MONEY, headers=admin, json={"msb_bank": "other"})
    client.put(MONEY, headers=admin, json={
        "msb_bank": "nizari", "msb_bank_since": (MON + timedelta(days=2)).isoformat()})
    assert _store(test_store_id, "msb_bank_since") == MON + timedelta(days=2)
    assert _store(test_store_id, "msb_bank_rules_off") is None
    assert _tag(test_store_id, before) is None
    assert _tag(test_store_id, after) == "bank_charge_210"


def test_a_bank_change_without_a_day_starts_today(client, admin, test_store_id):
    from api.Core.Clock import store_local_today
    client.put(MONEY, headers=admin, json={"msb_bank": "other"})
    with db_session():
        today = store_local_today(db.session, test_store_id)
    assert _store(test_store_id, "msb_bank_since") == today
