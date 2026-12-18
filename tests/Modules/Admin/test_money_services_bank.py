"""Store settings → Money services: the bank for money services, the
default returned check fee and each company's agent number (owner,
2026-12-14: "MSB Settings should also have the option to select the
bank name for MSB services this will define how many accounts they
should have connections for and what default rules to apply").

Pins:
- a store with no bank picked keeps exactly today's built-in rules and
  ••0210 / ••0230 tags (live stores see no change);
- picking a bank switches the built-in rules and the fixed charge tags
  to that bank's; a tag already used stays valid;
- the MSB account is picked only from the store's own connected
  accounts, only by someone who may see the bank, and it is the
  account the MSB-only rule fires on;
- grant / deny on every new field, audit names only;
- the default returned check fee reaches the Add form's defaults.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

URL = "/api/v2/admin/money-services"
DEFAULTS = "/api/v2/return-checks/defaults"
CATEGORIES = "/api/v2/bank/categories"


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _employee(store_id: int, name: str, perms: dict | None):
    client, token = make_employee_client(
        store_id, username_suffix=name, permissions=perms,
    )
    return client, _h(token)


def _set(store_id: int, **values: Any) -> None:
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, store_id)
        for k, v in values.items():
            setattr(store, k, v)
        db.session.commit()


def _get(store_id: int, key: str) -> Any:
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return getattr(db.session.get(Store, store_id), key)


_N = [0]


def _account(store_id: int, last4: str) -> int:
    from api.Modules.BankSync.Models import StripeBankAccount
    _N[0] += 1
    with db_session():
        a = StripeBankAccount(
            store_id=store_id, stripe_account_id=f"fcacc_msb_{_N[0]}_{store_id}",
            institution_name="Bank", last4=last4, enabled=True,
        )
        db.session.add(a)
        db.session.commit()
        return int(a.id)


@pytest.fixture(autouse=True)
def _reset(test_store_id):
    yield
    from api.Modules.BankSync.Models import BankRule, BankTransaction, StripeBankAccount
    _set(test_store_id, msb_bank=None, msb_bank_account_id=None,
         msb_bank_since=None, msb_bank_rules_off=None,
         return_check_fee_default=None, mt_company_settings=None)
    with db_session():
        db.session.query(BankTransaction).filter_by(store_id=test_store_id).delete()
        db.session.query(BankRule).filter_by(store_id=test_store_id).delete()
        db.session.query(StripeBankAccount).filter(
            StripeBankAccount.stripe_account_id.like("fcacc_msb_%"),
        ).delete(synchronize_session=False)
        db.session.commit()


# ── The bank list and its rules (no DB) ─────────────────────


def _txn(desc: str) -> Any:
    return SimpleNamespace(description=desc)


def _acct(last4: str, id_: int = 1) -> Any:
    return SimpleNamespace(last4=last4, id=id_)


def test_nizari_has_two_accounts_and_its_fee_rules():
    from api.Modules.BankSync.Services.msb_banks import MSB_BANKS
    nizari = MSB_BANKS["nizari"]
    assert nizari.name == "Nizari Progressive Federal Credit Union"
    assert len(nizari.accounts) == 2
    assert "REMOTE DEPOSIT FEE" in {r.substring for r in nizari.rules}
    other = MSB_BANKS["other"]
    assert len(other.accounts) == 1
    assert other.rules == ()
    assert other.charge_tags == ()


def test_no_bank_picked_keeps_todays_rules_exactly():
    from api.Modules.BankSync.Services import match_builtin_bank_rule
    store = SimpleNamespace(msb_bank=None, msb_bank_account_id=None)
    for s in (None, store):
        assert match_builtin_bank_rule(_txn("REMOTE DEPOSIT FEE"), _acct("0230"), s) == "bank_charge_230"
        assert match_builtin_bank_rule(_txn("REMOTE DEPOSIT FEE"), _acct("0210"), s) is None
        assert match_builtin_bank_rule(_txn("MSB MONTHLY FEE"), _acct("0210"), s) == "bank_charge_210"


def test_another_bank_gets_no_nizari_rules():
    from api.Modules.BankSync.Services import match_builtin_bank_rule
    store = SimpleNamespace(msb_bank="other", msb_bank_account_id=None)
    assert match_builtin_bank_rule(_txn("MSB MONTHLY FEE"), _acct("0230"), store) is None
    assert match_builtin_bank_rule(_txn("REMOTE DEPOSIT FEE"), _acct("0230"), store) is None


def test_an_unknown_saved_bank_reads_as_none_picked():
    from api.Modules.BankSync.Services import match_builtin_bank_rule
    store = SimpleNamespace(msb_bank="gone", msb_bank_account_id=None)
    assert match_builtin_bank_rule(_txn("MSB MONTHLY FEE"), _acct("0210"), store) == "bank_charge_210"


def test_the_msb_only_rule_follows_the_picked_account():
    from api.Modules.BankSync.Services import match_builtin_bank_rule
    store = SimpleNamespace(msb_bank="nizari", msb_bank_account_id=7)
    # The picked account fires, whatever its last digits.
    assert match_builtin_bank_rule(
        _txn("REMOTE DEPOSIT FEE"), _acct("4455", 7), store) == "bank_charge_4455"
    # ••0230 is no longer the MSB account once another one is picked.
    assert match_builtin_bank_rule(
        _txn("REMOTE DEPOSIT FEE"), _acct("0230", 8), store) is None
    # Rules for any account still fire on both.
    assert match_builtin_bank_rule(
        _txn("CHECK DEPOSIT FEE"), _acct("0230", 8), store) == "bank_charge_230"


def test_the_sync_applies_the_store_banks_rules(test_store_id):
    from api.Modules.BankSync.Models import BankTransaction, StripeBankAccount
    from api.Modules.BankSync.Services import apply_rules_to_uncategorized_row
    acct = _account(test_store_id, "0230")

    def run(desc: str) -> str:
        with db_session():
            t = BankTransaction(
                store_id=test_store_id, stripe_bank_account_id=acct,
                stripe_transaction_id=f"txn_msb_{desc}_{_N[0]}", amount_cents=-500,
                description=desc, category_slug="", status="posted",
            )
            _N[0] += 1
            db.session.add(t)
            db.session.flush()
            apply_rules_to_uncategorized_row(
                db.session, t, db.session.get(StripeBankAccount, acct),
                allow_auto_post=False,
            )
            slug = t.category_slug or ""
            db.session.commit()
            return slug

    assert run("MSB MONTHLY FEE") == "bank_charge_230"
    _set(test_store_id, msb_bank="other")
    assert run("MSB MONTHLY FEE") == ""


# ── Bank tags offered ───────────────────────────────────────


def _other_tags(client, store_id: int) -> set[str]:
    resp = client.get(CATEGORIES, headers=_h(login_admin(client, store_id)))
    assert resp.status_code == 200, resp.text
    groups = resp.get_json()["groups"]
    return {o["slug"] for g in groups for o in g["options"]}


def test_nizari_tags_show_with_no_bank_or_nizari_only(client, test_store_id):
    assert {"bank_charge_210", "bank_charge_230"} <= _other_tags(client, test_store_id)
    _set(test_store_id, msb_bank="nizari")
    assert {"bank_charge_210", "bank_charge_230"} <= _other_tags(client, test_store_id)
    _set(test_store_id, msb_bank="other")
    tags = _other_tags(client, test_store_id)
    assert "bank_charge_210" not in tags
    assert "bank_charge_230" not in tags


def test_another_bank_keeps_its_own_accounts_and_used_tags(client, test_store_id):
    from api.Modules.BankSync.Models import BankTransaction
    acct = _account(test_store_id, "7788")
    with db_session():
        db.session.add(BankTransaction(
            store_id=test_store_id, stripe_bank_account_id=acct,
            stripe_transaction_id="txn_msb_used", amount_cents=-100,
            description="OLD FEE", category_slug="bank_charge_210", status="posted",
        ))
        db.session.commit()
    _set(test_store_id, msb_bank="other")
    tags = _other_tags(client, test_store_id)
    assert "bank_charge_7788" in tags      # its own connected account
    assert "bank_charge_210" in tags       # already used: stays valid
    assert "bank_charge_230" not in tags


# ── GET / PUT the bank ──────────────────────────────────────


def test_read_lists_the_banks_and_no_bank_picked(client, test_store_id):
    _account(test_store_id, "0210")
    body = client.get(URL, headers=_h(login_admin(client, test_store_id))).get_json()["settings"]
    assert body["msb_bank"] is None
    assert body["msb_bank_account_id"] is None
    banks = {b["key"]: b for b in body["banks"]}
    assert banks["nizari"]["accounts"] == ["Operating account", "MSB account"]
    assert "MSB MONTHLY FEE" in banks["nizari"]["rules"]
    assert banks["other"]["rules"] == []
    assert body["bank_accounts_connected"] >= 1
    assert body["bank_accounts_visible"] is True
    assert any(a["last4"] == "0210" for a in body["bank_accounts"])
    assert body["return_check_fee_default"] == 0.0


def test_accounts_are_listed_only_to_who_may_see_the_bank(test_store_id):
    _account(test_store_id, "0210")
    emp, h = _employee(test_store_id, "msb_view", {"money_services": {"read": True}})
    body = emp.get(URL, headers=h).get_json()["settings"]
    assert body["bank_accounts_visible"] is False
    assert body["bank_accounts"] == []
    # The count is not the bank's detail; it shows how many are left.
    assert body["bank_accounts_connected"] >= 1


def test_admin_picks_a_bank_and_clears_it(client, test_store_id):
    from api.Modules.Audit.Models import OperatorAuditLog
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={"msb_bank": "nizari"})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["settings"]["msb_bank"] == "nizari"
    assert _get(test_store_id, "msb_bank") == "nizari"
    with db_session():
        row = (db.session.query(OperatorAuditLog)
               .filter_by(store_id=test_store_id, action="update_money_services")
               .order_by(OperatorAuditLog.id.desc()).first())
        assert row.summary == "changed: msb_bank"
    assert client.put(URL, headers=h, json={"msb_bank": ""}).status_code == 200
    assert _get(test_store_id, "msb_bank") is None


def test_an_unknown_bank_is_refused(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={"msb_bank": "chase"})
    assert resp.status_code == 422
    assert _get(test_store_id, "msb_bank") is None


def test_view_only_cannot_pick_a_bank(test_store_id):
    emp, h = _employee(test_store_id, "msb_view2", {"money_services": {"read": True}})
    assert emp.put(URL, headers=h, json={"msb_bank": "nizari"}).status_code == 403
    assert _get(test_store_id, "msb_bank") is None


def test_msb_account_must_be_the_stores_own(client, test_store_id):
    from api.Modules.Tenancy.Models import Store
    mine = _account(test_store_id, "0230")
    with db_session():
        other = Store(name="MSB Other", slug="msb-other-bank", is_active=True)
        db.session.add(other)
        db.session.commit()
        other_id = int(other.id)
    theirs = _account(other_id, "0999")
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, headers=h, json={"msb_bank_account_id": theirs}).status_code == 422
    assert _get(test_store_id, "msb_bank_account_id") is None
    resp = client.put(URL, headers=h, json={"msb_bank_account_id": mine})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["settings"]["msb_bank_account_id"] == mine
    assert client.put(URL, headers=h, json={"msb_bank_account_id": 0}).status_code == 200
    assert _get(test_store_id, "msb_bank_account_id") is None


def test_picking_the_msb_account_needs_bank_access(test_store_id):
    mine = _account(test_store_id, "0230")
    edit = {"money_services": {"read": True, "update": True}}
    emp, h = _employee(test_store_id, "msb_nobank", edit)
    resp = emp.put(URL, headers=h, json={"msb_bank_account_id": mine})
    assert resp.status_code == 403
    assert _get(test_store_id, "msb_bank_account_id") is None
    # The bank itself needs no bank access.
    assert emp.put(URL, headers=h, json={"msb_bank": "other"}).status_code == 200
    emp2, h2 = _employee(test_store_id, "msb_withbank",
                         {**edit, "bank_sync": {"read": True}})
    assert emp2.put(URL, headers=h2, json={"msb_bank_account_id": mine}).status_code == 200


def test_a_refused_save_changes_nothing_it_carried(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={
        "msb_bank": "nizari", "msb_bank_account_id": 999999,
    })
    assert resp.status_code == 422
    assert _get(test_store_id, "msb_bank") is None


# ── Default returned check fee ──────────────────────────────


def test_default_returned_check_fee_reaches_the_add_form(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.get(DEFAULTS, headers=h).get_json() == {"return_check_fee": 0.0}
    resp = client.put(URL, headers=h, json={"return_check_fee_default": 25})
    assert resp.status_code == 200, resp.text
    assert resp.get_json()["settings"]["return_check_fee_default"] == 25.0
    assert client.get(DEFAULTS, headers=h).get_json() == {"return_check_fee": 25.0}
    assert client.put(URL, headers=h, json={"return_check_fee_default": 0}).status_code == 200
    assert _get(test_store_id, "return_check_fee_default") is None


def test_default_fee_refuses_bad_values(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    assert client.put(URL, headers=h, json={"return_check_fee_default": -1}).status_code == 422
    assert client.put(URL, headers=h, json={"return_check_fee_default": 5000}).status_code == 422


def test_defaults_need_the_add_returned_check_box(client, test_store_id):
    assert client.get(DEFAULTS).status_code == 401
    emp, h = _employee(test_store_id, "rc_view", {"return_checks": {"read": True}})
    assert emp.get(DEFAULTS, headers=h).status_code == 403
    emp2, h2 = _employee(test_store_id, "rc_add",
                         {"return_checks": {"read": True, "create": True}})
    assert emp2.get(DEFAULTS, headers=h2).status_code == 200


# ── Agent number per company ────────────────────────────────


def test_agent_number_is_saved_kept_and_cleared(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Intermex", "agent_number": " A-1234 "}, {"name": "Maxi"}, {"name": "Barri"},
    ]})
    assert resp.status_code == 200, resp.text
    rows = {c["name"]: c for c in resp.get_json()["settings"]["mt_companies"]}
    assert rows["Intermex"]["agent_number"] == "A-1234"
    assert rows["Maxi"]["agent_number"] == ""
    # A save that does not send it keeps it.
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Intermex"}, {"name": "Maxi"}, {"name": "Barri"},
    ]})
    rows = {c["name"]: c for c in resp.get_json()["settings"]["mt_companies"]}
    assert rows["Intermex"]["agent_number"] == "A-1234"
    # "" clears it, and an all-default roster stores nothing.
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Intermex", "agent_number": ""}, {"name": "Maxi"}, {"name": "Barri"},
    ]})
    assert resp.status_code == 200
    assert _get(test_store_id, "mt_company_settings") is None


def test_agent_number_is_capped(client, test_store_id):
    h = _h(login_admin(client, test_store_id))
    resp = client.put(URL, headers=h, json={"mt_companies": [
        {"name": "Intermex", "agent_number": "9" * 31},
    ]})
    assert resp.status_code == 422
