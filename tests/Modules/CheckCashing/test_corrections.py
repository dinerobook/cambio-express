"""Check cashing: correct and delete — INVARIANTS.md ("Correct and
delete", "Rights").

The rules under test:
  * the store's Admin corrects and deletes anything; a cashier by
    default neither, and either box can be ticked and taken back;
  * a delete is permanent (pictures and bad check with it) and leaves
    an audit row;
  * only the store that cashed a check touches it;
  * the customer's CTR follows; one that is filed locks the check's
    money and customer for five years;
  * payments are removed before their bad check; a customer or company
    with checks stays;
  * the checks list, the bad checks list and the report have a box of
    their own, which every role that had them kept.
"""
from datetime import timedelta

import pytest

from tests._app import db, db_session, store_today
from tests.conftest import login_admin
from tests.Modules.CheckCashing.test_cash_a_check import (  # noqa: F401
    CASHIER_RIGHTS, CHECKS, _cash, party,
)
from tests.Modules.CheckCashing.test_check_cashing import (  # noqa: F401
    BASE, _activate, _audit_actions, _employee, _flag, _h, _link_owner,
    _mk_company, _mk_customer, _new_store, admin, cashier, on,
)
from tests.Modules.CheckCashing.test_check_pictures import _pic
from tests.Modules.CheckCashing.test_ctr import BIG, _ctrs, _ready

BAD = f"{BASE}/bad-checks"
BSA = "31000123456789"


def _body(check, **over):
    return {**{k: check[k] for k in (
        "customer_id", "company_id", "check_number", "check_date", "amount", "fee",
    )}, **over}


def _put(client, h, check, **over):
    return client.put(f"{CHECKS}/{check['id']}", headers=h, json=_body(check, **over))


def _delete(client, h, check):
    return client.delete(f"{CHECKS}/{check['id']}", headers=h)


def _report_bad(client, h, check, fee=25):
    resp = client.post(f"{CHECKS}/{check['id']}/bad-check", headers=h, json={
        "reason": "nsf", "returned_on": store_today().isoformat(), "fee": fee,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["bad_check"]


def _pay(client, h, bad, amount):
    resp = client.post(f"{BAD}/{bad['id']}/payments", headers=h, json={"amount": amount})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _count(model_name, **match):
    from api.Modules.CheckCashing import Models
    with db_session():
        return db.session.query(getattr(Models, model_name)).filter_by(**match).count()


@pytest.fixture
def check(client, admin, party):
    resp = _cash(client, admin, *party)
    assert resp.status_code == 201, resp.text
    return resp.json()["check"]


# ── Who ─────────────────────────────────────────────────────


class TestWho:
    def test_admin_holds_every_box(self, client, admin, check):
        assert check["can_edit"] and check["can_delete"]

    def test_a_cashier_reads_the_list_only(self, client, admin, party, check, cashier):
        [row] = client.get(CHECKS, headers=cashier).json()["rows"]
        assert (row["can_edit"], row["can_delete"]) == (False, False)
        bad = _report_bad(client, admin, check)
        paid = _pay(client, admin, bad, 10)["payments"][0]
        cust, comp = party
        body = {"reason": "nsf", "returned_on": store_today().isoformat(), "fee": 0}
        for method, url, json in (
            ("PUT", f"{CHECKS}/{check['id']}", _body(check)),
            ("DELETE", f"{CHECKS}/{check['id']}", None),
            ("PUT", f"{BAD}/{bad['id']}", body),
            ("DELETE", f"{BAD}/{bad['id']}", None),
            ("POST", f"{BAD}/{bad['id']}/undo-write-off", None),
            ("DELETE", f"{BAD}/{bad['id']}/payments/{paid['id']}", None),
            ("DELETE", f"{BASE}/customers/{cust['id']}", None),
            ("DELETE", f"{BASE}/companies/{comp['id']}", None),
            ("PUT", f"{BASE}/ctrs/1/filing",
             {"bsa_id": BSA, "filed_on": store_today().isoformat()}),
        ):
            call = getattr(client, method.lower())
            resp = call(url, headers=cashier, **({"json": json} if json else {}))
            assert resp.status_code == 403, (method, url, resp.text)
        assert _count("CashedCheck") == 1

    def test_each_box_is_given_and_taken_back(self, client, admin, on, check):
        from api.Core.Permissions import set_user_permissions
        h, uid = _employee(client, on, "fix@desk", {
            **CASHIER_RIGHTS, "check_cashing_checks": {"read": True, "update": True},
        })
        assert _put(client, h, check, check_number="77").status_code == 200
        assert _delete(client, h, check).status_code == 403
        set_user_permissions(on, uid, {
            **CASHIER_RIGHTS, "check_cashing_checks": {"read": True, "delete": True},
        })
        assert _put(client, h, check, check_number="78").status_code == 403
        set_user_permissions(on, uid, {
            **CASHIER_RIGHTS, "check_cashing_checks": {"read": True}})
        assert _delete(client, h, check).status_code == 403
        set_user_permissions(on, uid, {
            **CASHIER_RIGHTS, "check_cashing_checks": {"delete": True}})
        assert _delete(client, h, check).status_code == 200

    def test_without_the_list_a_cashier_still_cashes(self, client, admin, on, party, check):
        h, _ = _employee(client, on, "till@desk", {
            **CASHIER_RIGHTS, "reports": {"read": True}, "check_cashing_checks": {},
        })
        for url in (CHECKS, BAD, f"{BASE}/report"):
            assert client.get(url, headers=h).status_code == 403, url
        cust, comp = party
        assert client.get(
            f"{BASE}/customers/{cust['id']}/activity", headers=h).status_code == 200
        assert _cash(client, h, cust, comp, check_number="1002",
                     ack=["cashed_today"]).status_code == 201

    def test_module_off(self, client, admin, on, check):
        _flag(on, False)
        assert _delete(client, admin, check).status_code == 403


# ── Correct a check ─────────────────────────────────────────


class TestCorrect:
    def test_everything_typed_can_change(self, client, admin, on, check):
        other = _mk_customer(client, admin, "Right Person")
        comp = _mk_company(client, admin, name="Right Co", routing_number="",
                           account_number="")
        resp = _put(client, admin, check, customer_id=other["id"],
                    company_id=comp["id"], check_number=" 2002 ",
                    check_date="2026-01-05", amount=300, fee=3)
        assert resp.status_code == 200, resp.text
        new = resp.json()["check"]
        assert (new["customer_name"], new["company_name"], new["check_number"],
                new["check_date"], new["amount"], new["fee"], new["cash"]) == (
            "Right Person", "Right Co", "2002", "2026-01-05", 300.0, 3.0, 297.0)
        assert new["store_day"] == check["store_day"]
        assert _audit_actions(on).count("update_check") == 1

    def test_nothing_changed_writes_nothing(self, client, admin, on, check):
        assert _put(client, admin, check).status_code == 200
        assert "update_check" not in _audit_actions(on)

    @pytest.mark.parametrize("over,status", [
        ({"amount": 0}, 422), ({"amount": 5, "fee": 6}, 409),
        ({"customer_id": 9999}, 404), ({"company_id": 9999}, 404),
    ])
    def test_refused(self, client, admin, check, over, status):
        assert _put(client, admin, check, **over).status_code == status

    def test_a_refused_check_never_gets_a_fee(self, client, admin, party):
        row = _cash(client, admin, *party, decision="decline",
                    reason="No ID").json()["check"]
        new = _put(client, admin, row, amount=400, fee=9).json()["check"]
        assert (new["amount"], new["fee"], new["cash"], new["status"]) == (
            400.0, 0.0, 0.0, "declined")

    def test_the_bad_check_follows_the_amount(self, client, admin, check):
        bad = _report_bad(client, admin, check, fee=25)
        _pay(client, admin, bad, 200)
        assert _put(client, admin, check, amount=100, fee=2).status_code == 409
        assert _put(client, admin, check, amount=175, fee=2).status_code == 200
        now = client.get(f"{BAD}/{bad['id']}", headers=admin).json()["bad_check"]
        assert (now["owed"], now["balance"], now["status"]) == (200.0, 0.0, "paid")
        assert _put(client, admin, check, amount=300, fee=2).status_code == 200
        now = client.get(f"{BAD}/{bad['id']}", headers=admin).json()["bad_check"]
        assert (now["balance"], now["status"]) == (125.0, "open")


# ── Delete a check ──────────────────────────────────────────


class TestDelete:
    def test_gone_for_good_with_its_pictures(self, client, admin, on, party):
        pic = _pic(client, admin)
        check = _cash(client, admin, *party, picture_ids=[pic["id"]]).json()["check"]
        assert _delete(client, admin, check).status_code == 200
        assert (_count("CashedCheck"), _count("CheckPicture")) == (0, 0)
        assert client.get(f"{BASE}/pictures/{pic['id']}", headers=admin).status_code == 404
        assert _delete(client, admin, check).status_code == 404
        assert "delete_check" in _audit_actions(on)

    def test_an_old_check_too(self, client, admin, check):
        from api.Modules.CheckCashing.Models import CashedCheck
        with db_session():
            db.session.get(CashedCheck, check["id"]).store_day = (
                store_today() - timedelta(days=90))
            db.session.commit()
        assert _delete(client, admin, check).status_code == 200

    def test_a_bad_check_goes_with_it_unless_paid(self, client, admin, check):
        bad = _report_bad(client, admin, check)
        paid = _pay(client, admin, bad, 10)["payments"][0]
        resp = _delete(client, admin, check)
        assert resp.status_code == 409 and "payments first" in resp.json()["detail"]
        client.delete(f"{BAD}/{bad['id']}/payments/{paid['id']}", headers=admin)
        assert _delete(client, admin, check).status_code == 200
        assert _count("BadCheck") == 0

    def test_a_linked_store_looks_but_does_not_touch(self, client, admin, on, check):
        sid2 = _new_store("sib-fix")
        _link_owner(on, sid2)
        _flag(sid2, True)
        h2 = _h(login_admin(client, sid2))
        _activate(client, h2)
        [row] = client.get(CHECKS, headers=h2).json()["rows"]
        assert (row["can_edit"], row["can_delete"]) == (False, False)
        assert _put(client, h2, check, amount=1).status_code == 404
        assert _delete(client, h2, check).status_code == 404


# ── The CTR ─────────────────────────────────────────────────


class TestCtr:
    @pytest.fixture
    def big(self, client, admin, party):
        _ready(client, admin, party[0])
        resp = _cash(client, admin, *party, amount=BIG)
        assert resp.status_code == 201, resp.text
        return resp.json()["check"]

    def _file(self, client, h):
        [row] = _ctrs(client, h)["rows"]
        resp = client.post(f"{BASE}/ctrs/{row['id']}/file", headers=h, json={
            "bsa_id": BSA, "filed_on": store_today().isoformat()})
        assert resp.status_code == 200, resp.text
        return row

    def test_an_unfiled_report_follows(self, client, admin, big):
        assert _put(client, admin, big, amount=12_000, fee=0).status_code == 200
        [row] = _ctrs(client, admin)["rows"]
        assert row["cash"] == 12_000.0
        assert _delete(client, admin, big).status_code == 200
        assert _ctrs(client, admin)["rows"] == []

    def test_moving_the_check_moves_the_report(self, client, admin, big):
        other = _mk_customer(client, admin, "Second Person")
        assert _put(client, admin, big, customer_id=other["id"]).status_code == 200
        [row] = _ctrs(client, admin)["rows"]
        assert row["customer_name"] == "Second Person"

    def test_an_ein_typed_later_keeps_one_report(self, client, admin, big):
        from tests.Modules.CheckCashing.test_ctr import _store_settings
        _store_settings(client, admin)
        assert _put(client, admin, big, amount=12_000).status_code == 200
        [row] = _ctrs(client, admin)["rows"]
        assert row["check_count"] == 1
        assert _count("CtrReport") == 1

    def test_filed_locks_money_and_customer(self, client, admin, party, big):
        self._file(client, admin)
        other = _mk_customer(client, admin, "Second Person")
        for resp in (
            _delete(client, admin, big), _put(client, admin, big, amount=big["amount"] - 1),
            _put(client, admin, big, fee=1),
            _put(client, admin, big, customer_id=other["id"]),
        ):
            assert resp.status_code == 409 and "FinCEN" in resp.json()["detail"]
        assert _put(client, admin, big, check_number="9").status_code == 200

    def test_filed_lets_go_after_five_years(self, client, admin, party, big):
        from api.Modules.CheckCashing.Models import CtrReport
        self._file(client, admin)
        with db_session():
            db.session.query(CtrReport).one().filed_on = (
                store_today() - timedelta(days=5 * 366 + 5))
            db.session.commit()
        assert _delete(client, admin, big).status_code == 200
        assert client.delete(
            f"{BASE}/customers/{party[0]['id']}", headers=admin).status_code == 200
        assert _count("CtrReport") == 0

    def test_a_check_is_not_moved_onto_a_filed_day(self, client, admin, party, big):
        self._file(client, admin)
        other = _mk_customer(client, admin, "Second Person")
        small = _cash(client, admin, other, party[1], amount=50,
                      check_number="5").json()["check"]
        assert _put(client, admin, small,
                    customer_id=party[0]["id"]).status_code == 409

    def test_the_bsa_id_is_corrected_not_unfiled(self, client, admin, on, big):
        [row] = _ctrs(client, admin)["rows"]
        fix = {"bsa_id": "31000999999999", "filed_on": store_today().isoformat()}
        url = f"{BASE}/ctrs/{row['id']}/filing"
        assert client.put(url, headers=admin, json=fix).status_code == 409
        self._file(client, admin)
        resp = client.put(url, headers=admin, json=fix)
        assert resp.status_code == 200, resp.text
        assert resp.json()["ctr"]["row"]["bsa_id"] == fix["bsa_id"]
        assert resp.json()["ctr"]["row"]["status"] == "filed"
        late = (store_today() + timedelta(days=1)).isoformat()
        assert client.put(url, headers=admin,
                          json={**fix, "filed_on": late}).status_code == 409
        assert "correct_check_ctr" in _audit_actions(on)


# ── Bad checks ──────────────────────────────────────────────


class TestBadChecks:
    def test_correct(self, client, admin, on, check):
        bad = _report_bad(client, admin, check, fee=25)
        body = {"reason": "stop_payment", "fee": 30, "note": "Called",
                "returned_on": store_today().isoformat()}
        resp = client.put(f"{BAD}/{bad['id']}", headers=admin, json=body)
        assert resp.status_code == 200, resp.text
        now = resp.json()["bad_check"]
        assert (now["reason"], now["owed"], now["note"]) == ("stop_payment", 530.0, "Called")
        early = (store_today() - timedelta(days=1)).isoformat()
        assert client.put(f"{BAD}/{bad['id']}", headers=admin,
                          json={**body, "returned_on": early}).status_code == 409
        assert "update_bad_check" in _audit_actions(on)

    def test_removing_a_payment_opens_it_again(self, client, admin, on, check):
        bad = _report_bad(client, admin, check, fee=0)
        done = _pay(client, admin, bad, 500)
        assert done["bad_check"]["status"] == "paid"
        [payment] = done["payments"]
        assert payment["can_delete"]
        url = f"{BAD}/{bad['id']}/payments"
        assert client.delete(f"{url}/9999", headers=admin).status_code == 404
        resp = client.delete(f"{url}/{payment['id']}", headers=admin)
        assert resp.status_code == 200, resp.text
        now = resp.json()
        assert (now["bad_check"]["status"], now["bad_check"]["balance"],
                now["payments"]) == ("open", 500.0, [])
        assert "delete_bad_check_payment" in _audit_actions(on)

    def test_delete_keeps_the_check(self, client, admin, on, check):
        bad = _report_bad(client, admin, check)
        assert client.delete(f"{BAD}/{bad['id']}", headers=admin).status_code == 200
        [row] = client.get(CHECKS, headers=admin).json()["rows"]
        assert (row["status"], row["bad_check"], row["can_report_bad"]) == (
            "cashed", None, True)
        assert "delete_bad_check" in _audit_actions(on)

    def test_undo_a_write_off(self, client, admin, on, check):
        bad = _report_bad(client, admin, check)
        url = f"{BAD}/{bad['id']}"
        assert client.post(f"{url}/undo-write-off", headers=admin).status_code == 409
        client.post(f"{url}/write-off", headers=admin, json={"note": "Moved away"})
        resp = client.post(f"{url}/undo-write-off", headers=admin)
        assert resp.status_code == 200, resp.text
        assert resp.json()["bad_check"]["status"] == "open"
        assert "undo_bad_check_write_off" in _audit_actions(on)


# ── Customers and companies ─────────────────────────────────


class TestParties:
    def test_with_checks_they_stay(self, client, admin, party, check):
        for kind, row in zip(("customers", "companies"), party):
            resp = client.delete(f"{BASE}/{kind}/{row['id']}", headers=admin)
            assert resp.status_code == 409 and "has 1 check." in resp.json()["detail"]

    def test_deleted_with_ids_and_pictures(self, client, admin, on, party, check):
        cust, comp = party
        _pic(client, admin, "photo", customer_id=cust["id"])
        assert _delete(client, admin, check).status_code == 200
        for kind, row in zip(("customers", "companies"), party):
            url = f"{BASE}/{kind}/{row['id']}"
            assert client.delete(url, headers=admin).status_code == 200
            assert client.get(url, headers=admin).status_code == 404
        assert [_count(m) for m in (
            "CheckCustomer", "CheckCustomerId", "CheckPicture", "CheckCompany")] == [0] * 4
        assert {"delete_check_customer", "delete_check_company"} <= set(_audit_actions(on))

    def test_another_owners_customer_is_not_found(self, client, admin, on, party):
        sid2 = _new_store("stranger")
        _flag(sid2, True)
        h2 = _h(login_admin(client, sid2))
        _activate(client, h2)
        assert client.delete(f"{BASE}/customers/{party[0]['id']}",
                             headers=h2).status_code == 404


# ── The new box ─────────────────────────────────────────────


def test_every_role_keeps_the_list_and_gains_nothing_else():
    from api.Core.Permissions.split_resources import (
        LATER_WAVES, split_admin_boxes, split_rows,
    )
    (_marker, splits), = [w for w in LATER_WAVES if "check_cashing_checks" in w[1]]

    def gets(*actions):
        rows = [("check_cashing", a) for a in actions]
        return [a for r, a in split_rows(rows, splits) if r == "check_cashing_checks"]

    assert gets("read") == ["read"]
    assert gets("create", "read", "update") == ["read"]
    assert gets("create") == ["read"]
    assert gets("__none__") == ["__none__"]
    # A role that never spoke of check cashing keeps the layer below.
    assert split_rows([("transfers", "read")], splits) == [("transfers", "read")]
    # The platform closed check cashing to a store's Admin: all of it.
    off = split_admin_boxes({"check_cashing.read": False}, splits)
    assert {k for k, v in off.items() if v is False} == {
        "check_cashing.read", "check_cashing_checks.read",
        "check_cashing_checks.update", "check_cashing_checks.delete"}
