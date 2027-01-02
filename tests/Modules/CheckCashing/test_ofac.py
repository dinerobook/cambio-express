"""Check cashing module: the OFAC name check —
api/Modules/CheckCashing/INVARIANTS.md ("OFAC").

The rules under test:
  * off until an Admin turns it on; off changes nothing at all;
  * our copy of the list is taken whole or not at all, a failed refresh
    keeps the one we have, one refresh at a time, and a missing or old
    list is said, never taken for a clean answer;
  * a name that fits blocks cashing for everyone until a manager has
    compared the two; "not accepted" is still saved;
  * the answer is the manager's (``check_cashing_manage.update``), with
    a note, audited, and asked again when the name, the date of birth
    or the list entry changes; "the same" holds until taken back;
  * each cashed check keeps how fresh the list was;
  * one owner's stores share the answers, other stores see nothing, and
    a purge moves them with their customer.

Every name on the list here is invented.
"""
import json
from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin
from tests.Modules.CheckCashing.test_cash_a_check import (  # noqa: F401
    CHECKS, _cash, _levels, _review, _settings,
)
from tests.Modules.CheckCashing.test_check_cashing import (  # noqa: F401
    BASE, THIS_PC, _activate, _audit_actions, _flag, _h, _link_owner,
    _mk_company, _mk_customer, _new_store, admin, cashier, on,
)

from api.Modules.CheckCashing.Services import ofac, ofac_list

OFAC = f"{BASE}/ofac"
DECIDE = f"{OFAC}/decisions"


def _line(uid, name, kind="individual", program="SDNTK", remarks="-0-"):
    empty = ",-0- " * 7
    return f'{uid},"{name}","{kind}","{program}"{empty},"{remarks}"\r\n'


SDN = "".join((
    _line(101, "QUINTERO ZAMBRANO, Ramiro", remarks="DOB 10 Dec 1970; POB Testville; nationality Nowhere."),
    _line(102, "MUNOZ PARDO, Jose Luis", remarks="DOB circa 1951; alt. DOB 1953."),
    _line(103, "AL-TESTI, Abd al-Rahman"),
    _line(104, "XU, Bin"),
    _line(105, "O, Yongtest Ho"),
    _line(106, "REPETIDO, Repetido"),
    _line(201, "COMERCIAL FICTICIA DEL NORTE, S.A. DE C.V.", "-0- "),
    _line(202, "ZYXCO", "-0- "),
    _line(301, "SEA TESTER", "vessel"),
)).encode() + b"\x1a"
ALT = (
    '101,1,"aka","QUINTERO, El Ramiro","-0- "\r\n'
    '201,2,"fka","IMPORTADORA IMAGINARIA LLC","-0- "\r\n'
).encode()
NOTES = b'101,"Passport X123."\r\n'
FILES = (SDN, ALT, NOTES)


@pytest.fixture(autouse=True)
def small_list(monkeypatch):
    """No test reaches the Treasury; a list of eight is enough here."""
    monkeypatch.setattr(ofac_list, "MIN_ENTRIES", 1)
    monkeypatch.setattr(ofac_list, "download", lambda: FILES)
    monkeypatch.setattr(ofac, "_held", None)


def _load(files=FILES):
    with db_session():
        ofac_list.store_list(db.session, *files)
        db.session.commit()


def _held(**changes):
    from api.Modules.CheckCashing.Models import OfacList
    with db_session():
        row = db.session.get(OfacList, 1)
        for key, value in changes.items():
            setattr(row, key, value)
        db.session.commit()
        return None if row is None else (
            row.entry_count, row.checked_at, row.last_error)


@pytest.fixture
def checked(client, admin):
    """A store with the check on and the list in."""
    _load()
    _settings(client, admin, ofac_enabled=True)
    return admin


def _item(review, code):
    return next((i for i in review["items"] if i["code"] == code), None)


def _look(client, h, cust=None, comp=None):
    return _review(client, h, customer_id=cust and cust["id"],
                   company_id=comp and comp["id"])


def _decide(client, h, cust, decision="not_same", uid=101, party="customer",
            note="Other date of birth and face"):
    return client.post(DECIDE, headers=h, json={
        "party": party, "party_id": cust["id"], "entry_uid": uid,
        "decision": decision, "note": note})


# ── Names ──────────────────────────────────────────────────


def _index():
    return ofac.Index([
        (e["uid"], e["kind"], e["name"], e["aliases"])
        for e in ofac_list.parse(*FILES)
    ])


def _person(name, dob=None):
    remarks = {e["uid"]: e["remarks"] for e in ofac_list.parse(*FILES)}
    return {
        uid: fit.same_name for uid, fit in ofac.person_fits(
            _index(), name, dob, lambda uid: ofac.births(remarks[uid]),
        ).items()
    }


class TestNames:
    @pytest.mark.parametrize("name, hits", [
        ("Ramiro Quintero Zambrano", {101: True}),
        ("QUINTERO ZAMBRANO RAMIRO", {101: True}),
        ("Ramiro Quintero", {101: True}),          # the alias, whole
        ("Ramiro Quintero Zambrana", {101: True}),  # one letter wrong
        ("Ramiro A. Quintero Zambrano", {101: True}),
        ("José Luis Muñoz Pardo", {102: True}),
        ("Jose Muñoz", {102: False}),
        ("Abdulrahman Testi", {}),                  # "abd" + "rahman"
        ("Abdrahman Testi", {103: True}),
        ("Repetido Repetido", {106: True}),         # the same word twice
        ("Repetido Lopez", {}),
        ("Bin Xu", {104: True}),                    # a small word as a name
        ("Yongtest Ho", {105: True}),               # a one-letter family name
        ("Ramiro Lopez", {}),                       # a given name only
        ("Quintero Zambrano", {}),                  # family names only
        ("Ana Lopez", {}),
        ("Ramiro", {}),
        ("", {}),
    ])
    def test_people(self, name, hits):
        assert _person(name) == hits

    def test_date_of_birth(self):
        # Clearly another person's: a part of the name lets go...
        assert _person("Jose Muñoz", date(1990, 1, 1)) == {}
        # ...the whole name still asks.
        assert _person("Jose Luis Muñoz Pardo", date(1990, 1, 1)) == {102: True}
        # "circa" and years around it cannot rule anyone out.
        assert _person("Jose Muñoz", date(1947, 1, 1)) == {102: False}
        # Another surname, the same day: the date speaks.
        assert _person("Ramiro Zambrano Ochoa") == {}
        assert _person("Ramiro Zambrano Ochoa", date(1970, 12, 10)) == {101: False}

    def test_births(self):
        b = ofac.births("DOB 10 Dec 1948; alt. DOB circa 1951; DOB 1960 to 1962.")
        assert [(x.first, x.last, x.circa) for x in b] == [
            (1948, 1948, False), (1951, 1951, True), (1960, 1962, False)]
        assert b[0].day == date(1948, 12, 10)
        assert ofac.births("POB Testville") is None
        assert ofac.births("DOB unknown") is None
        assert ofac.same_birth(date(1961, 5, 5), b) is True
        assert ofac.same_birth(date(1949, 5, 5), b) is None
        assert ofac.same_birth(date(1985, 5, 5), b) is False
        assert ofac.same_birth(None, b) is None

    @pytest.mark.parametrize("name, hits", [
        ("Comercial Ficticia del Norte SA de CV", {201}),
        ("Comercial Ficticia del Norte Dallas LLC", {201}),
        ("Importadora Imaginaria, Inc.", {201}),
        ("Importadora", set()),
        ("Zyxco LLC", {202}),
        ("Zyxca", {202}),
        ("Zyxco Cleaning Services", set()),
        ("Ramiro Quintero Zambrano", {101}),        # a personal check
        ("Jose Munoz", set()),
        ("PD Electric LLC", set()),
    ])
    def test_companies(self, name, hits):
        assert set(ofac.company_fits(_index(), name)) == hits

    @pytest.mark.parametrize("a, b, same", [
        ("LOPEZ", "LOPEZ", True), ("LOPEZ", "LOPES", True),
        ("LOPEZ", "LOPE", False), ("GOMEZ", "GMOEZ", True),
        ("MARTINEZ", "MARTNEZ", True), ("MARTINEZ", "MARTINESS", False),
        ("JOSE", "JOSS", False), ("GARCIA", "GRACAI", False),
    ])
    def test_near(self, a, b, same):
        assert ofac.near(a, b) is same
        assert ofac.near(b, a) is same


# ── Our copy of the list ───────────────────────────────────


class TestList:
    def test_parse(self):
        rows = {e["uid"]: e for e in ofac_list.parse(*FILES)}
        assert set(rows) == {101, 102, 103, 104, 105, 106, 201, 202}  # no ship
        assert rows[101]["aliases"] == "QUINTERO, El Ramiro"
        assert rows[101]["remarks"].endswith("Nowhere.Passport X123.")
        assert (rows[201]["kind"], rows[202]["remarks"]) == ("entity", "")

    def test_same_files_only_move_the_date(self, client):
        _load()
        old = _held(checked_at=_held()[1] - timedelta(days=1))[1]
        _load()
        assert _held()[:2] > (8, old)

    def test_a_broken_list_is_refused_whole(self, client, monkeypatch):
        _load()
        monkeypatch.setattr(ofac_list, "download", lambda: (b"<html>", b"", b""))
        assert ofac_list.refresh() is False
        count, _at, error = _held()
        assert count == 8
        assert "only 0 names" in error
        # Half the names gone, or every alias: also a broken download.
        for files in ((SDN.split(b"\r\n")[0] + b"\r\n", ALT, NOTES), (SDN, b"", NOTES)):
            with db_session(), pytest.raises(ofac_list.OfacListError):
                ofac_list.store_list(db.session, *files)
        monkeypatch.setattr(ofac_list, "download", lambda: FILES)
        assert ofac_list.refresh() is True
        assert _held()[2] == ""

    def test_one_refresh_at_a_time_and_only_when_due(self, client):
        with db_session():
            assert ofac_list.claim(db.session) is True
            assert ofac_list.claim(db.session) is False    # just started
        _held(started_at=None)
        _load()
        with db_session():
            assert ofac_list.claim(db.session) is False    # fresh
        _held(checked_at=_held()[1] - timedelta(hours=7))
        with db_session():
            assert ofac_list.claim(db.session) is True

    def test_download_reads_the_three_files(self, monkeypatch):
        import httpx
        monkeypatch.undo()
        asked = []

        def answer(request):
            asked.append(request.url.path.rsplit("/", 1)[1])
            return httpx.Response(200, content=asked[-1].encode())
        real = httpx.Client
        monkeypatch.setattr(ofac_list.httpx, "Client", lambda **kw: real(
            transport=httpx.MockTransport(answer), **kw))
        assert ofac_list.download() == (b"SDN.CSV", b"ALT.CSV", b"SDN_COMMENTS.CSV")
        monkeypatch.setattr(ofac_list.httpx, "Client", lambda **kw: real(
            transport=httpx.MockTransport(lambda r: httpx.Response(503)), **kw))
        with pytest.raises(httpx.HTTPStatusError):
            ofac_list.download()


# ── The switch ─────────────────────────────────────────────


class TestSwitch:
    def test_off_changes_nothing(self, client, admin, monkeypatch):
        monkeypatch.setattr(ofac_list, "download",
                            lambda: pytest.fail("the list was fetched"))
        _load()
        _settings(client, admin)
        cust = _mk_customer(client, admin, "Ramiro Quintero Zambrano")
        comp = _mk_company(client, admin)
        assert _levels(_look(client, admin, cust, comp)) == {"first_check": "info"}
        resp = _cash(client, admin, cust, comp)
        assert resp.status_code == 201, resp.text
        assert resp.json()["check"]["ofac_list_at"] == ""

    def test_turning_it_on_brings_the_list(self, client, admin, on):
        out = client.get(f"{BASE}/settings", headers=admin).json()
        assert out["ofac_enabled"] is False
        _settings(client, admin, ofac_enabled=True)
        assert _held()[0] == 8
        status = client.get(OFAC, headers=admin).json()["status"]
        assert status["checked_at"]
        del status["checked_at"]
        assert status == {
            "enabled": True, "ready": True, "stale": False, "entry_count": 8}
        # A page from before the switch keeps it.
        _settings(client, admin)
        assert client.get(f"{BASE}/settings", headers=admin).json()["ofac_enabled"]
        _settings(client, admin, ofac_enabled=False)
        assert not client.get(f"{BASE}/settings", headers=admin).json()["ofac_enabled"]

    def test_no_list_or_an_old_one_is_said(self, client, admin, monkeypatch):
        def down():
            raise OSError("no network")
        monkeypatch.setattr(ofac_list, "download", down)
        _settings(client, admin, ofac_enabled=True)
        cust = _mk_customer(client, admin)
        comp = _mk_company(client, admin)
        assert _levels(_look(client, admin, cust, comp))["ofac_unchecked"] == "warn"
        assert _levels(_look(client, admin)) == {}
        assert _cash(client, admin, cust, comp).status_code == 409
        resp = _cash(client, admin, cust, comp, ack=["ofac_unchecked"])
        assert resp.status_code == 201, resp.text
        assert resp.json()["check"]["ofac_list_at"] == ""
        _load()
        when = _held()[1] - timedelta(days=4)
        _held(checked_at=when)
        item = _item(_look(client, admin, cust, comp), "ofac_old_list")
        assert (item["level"], item["day"]) == ("warn", when.date().isoformat())

    def test_work_keeps_the_list_fresh(self, client, checked):
        old = _held()[1] - timedelta(hours=7)
        cust = _mk_customer(client, checked)
        _held(checked_at=old, started_at=None)
        _look(client, checked, cust)
        assert _held()[1] > old
        _held(checked_at=old, started_at=None)
        resp = client.post(f"{BASE}/device/prove", headers=checked,
                           json=THIS_PC.proof(client, checked))
        assert resp.json()["state"] == "this", resp.text
        assert _held()[1] > old


# ── At the counter ─────────────────────────────────────────


class TestCounter:
    def test_a_name_on_the_list_blocks_everyone(self, client, checked, cashier, on):
        cust = _mk_customer(client, checked, "Ramiro Quintero Zambrano")
        comp = _mk_company(client, checked)
        item = _item(_look(client, cashier, cust, comp), "customer_ofac_review")
        assert (item["level"], item["count"]) == ("block", 1)
        [hit] = item["hits"]
        assert hit == {
            "uid": 101, "kind": "individual", "name": "QUINTERO ZAMBRANO, Ramiro",
            "aliases": ["QUINTERO, El Ramiro"], "programs": "SDNTK",
            "remarks": "DOB 10 Dec 1970; POB Testville; nationality Nowhere."
                       "Passport X123.",
            "same_name": True}
        for h in (cashier, checked):
            assert _cash(client, h, cust, comp, ack=["customer_ofac_review", "customer_ofac_match"]).status_code == 409
        # A refusal is still saved, with the list it was checked against.
        resp = _cash(client, cashier, cust, comp, decision="decline",
                     reason="Name on the OFAC list")
        assert resp.status_code == 201, resp.text
        assert resp.json()["check"]["ofac_list_at"]

    def test_company_and_personal_checks(self, client, checked):
        cust = _mk_customer(client, checked)
        comp = _mk_company(client, checked, "Importadora Imaginaria Inc")
        review = _look(client, checked, cust, comp)
        assert _item(review, "company_ofac_review")["hits"][0]["uid"] == 201
        assert _item(review, "customer_ofac_review") is None

    def test_a_clean_check_keeps_the_list_date(self, client, checked, cashier, on):
        cust, comp = _mk_customer(client, checked), _mk_company(client, checked)
        resp = _cash(client, cashier, cust, comp)
        assert resp.status_code == 201, resp.text
        assert resp.json()["check"]["ofac_list_at"]
        from api.Modules.Audit.Models import OperatorAuditLog
        with db_session():
            last = db.session.query(OperatorAuditLog).filter_by(
                store_id=on).order_by(OperatorAuditLog.id.desc()).first()
            assert "OFAC list of" in json.dumps([last.summary])

    def test_correcting_the_names_drops_the_list_date(self, client, checked):
        cust, comp = _mk_customer(client, checked), _mk_company(client, checked)
        other = _mk_customer(client, checked, "Otra Persona")
        check = _cash(client, checked, cust, comp).json()["check"]
        body = {"customer_id": cust["id"], "company_id": comp["id"],
                "check_number": "1002", "check_date": None, "amount": 500, "fee": 10}
        url = f"{CHECKS}/{check['id']}"
        resp = client.put(url, headers=checked, json=body)
        assert resp.status_code == 200, resp.text
        assert resp.json()["check"]["ofac_list_at"]
        resp = client.put(url, headers=checked, json={**body, "customer_id": other["id"]})
        assert resp.json()["check"]["ofac_list_at"] == ""


# ── The manager's answer ───────────────────────────────────


@pytest.fixture
def named(client, checked):
    return (_mk_customer(client, checked, "Ramiro Quintero Zambrano"),
            _mk_company(client, checked))


class TestDecision:
    def test_not_the_same_lets_them_cash(self, client, checked, cashier, on, named):
        cust, comp = named
        resp = _decide(client, checked, cust)
        assert resp.status_code == 201, resp.text
        row = resp.json()["row"]
        assert (row["party"], row["party_name"], row["entry_name"], row["decision"],
                row["counts"]) == (
            "customer", "Ramiro Quintero Zambrano", "QUINTERO ZAMBRANO, Ramiro",
            "not_same", True)
        assert row["decided_by"]
        assert _audit_actions(on)[-1] == "decide_check_ofac"
        assert "customer_ofac_review" not in _levels(_look(client, cashier, cust, comp))
        assert _cash(client, cashier, cust, comp).status_code == 201

    def test_asked_again_when_something_changes(self, client, checked, named):
        cust, _comp = named
        assert _decide(client, checked, cust).status_code == 201
        body = {"full_name": cust["full_name"], "dob": "1985-04-12"}
        resp = client.put(f"{BASE}/customers/{cust['id']}", headers=checked, json=body)
        assert resp.status_code == 200, resp.text
        assert "customer_ofac_review" in _levels(_look(client, checked, cust))
        assert _decide(client, checked, cust).status_code == 201
        assert "customer_ofac_review" not in _levels(_look(client, checked, cust))
        _load((SDN.replace(b"POB Testville", b"POB Elsewhere"), ALT, NOTES))
        assert "customer_ofac_review" in _levels(_look(client, checked, cust))

    def test_the_same_blocks_until_taken_back(self, client, checked, named):
        cust, comp = named
        assert _decide(client, checked, cust, "same").status_code == 201
        item = _item(_look(client, checked, cust, comp), "customer_ofac_match")
        assert (item["level"], item["hits"][0]["uid"]) == ("block", 101)
        assert _cash(client, checked, cust, comp, ack=["customer_ofac_review", "customer_ofac_match"]).status_code == 409
        # A new name on the card does not get around it.
        client.put(f"{BASE}/customers/{cust['id']}", headers=checked,
                   json={"full_name": "Ana Lopez"})
        assert "customer_ofac_match" in _levels(_look(client, checked, cust))
        # The record the law asks for cannot be deleted away.
        resp = client.delete(f"{BASE}/customers/{cust['id']}", headers=checked)
        assert resp.status_code == 409, resp.text
        assert _decide(client, checked, cust, "not_same").status_code == 201
        assert _levels(_look(client, checked, cust)).keys().isdisjoint(
            {"customer_ofac_match", "customer_ofac_review"})
        assert client.delete(f"{BASE}/customers/{cust['id']}",
                             headers=checked).status_code == 200

    def test_company_answer(self, client, checked):
        comp = _mk_company(client, checked, "Zyxco LLC")
        assert _decide(client, checked, comp, uid=202, party="company").status_code == 201
        assert "company_ofac_review" not in _levels(_look(client, checked, None, comp))
        assert client.delete(f"{BASE}/companies/{comp['id']}",
                             headers=checked).status_code == 200

    def test_only_a_manager(self, client, checked, cashier, named):
        cust, _comp = named
        assert _decide(client, cashier, cust).status_code == 403
        assert client.get(OFAC, headers=cashier).status_code == 403
        assert "customer_ofac_review" in _levels(_look(client, checked, cust))

    def test_refused_bodies(self, client, checked, named):
        cust, _comp = named
        assert _decide(client, checked, cust, note="").status_code == 422
        assert _decide(client, checked, cust, note="   ").status_code == 409
        assert _decide(client, checked, cust, "maybe").status_code == 422
        assert _decide(client, checked, cust, uid=102).status_code == 404
        assert _decide(client, checked, {"id": 999999}).status_code == 404

    def test_the_list_of_answers(self, client, checked, named):
        cust, _comp = named
        _decide(client, checked, cust)
        _decide(client, checked, cust, "same", note="Passport matches")
        out = client.get(OFAC, headers=checked).json()
        assert out["total"] == 2
        assert [(r["decision"], r["counts"]) for r in out["rows"]] == [
            ("same", True), ("not_same", False)]
        assert client.get(f"{OFAC}?q=ramiro", headers=checked).json()["total"] == 2
        assert client.get(f"{OFAC}?q=nobody", headers=checked).json()["total"] == 0
        assert client.get(f"{OFAC}?per_page=1", headers=checked).json()["total_pages"] == 2


class TestStores:
    def _other(self, client, slug):
        sid = _new_store(slug)
        _flag(sid, True)
        h = _h(login_admin(client, sid))
        _activate(client, h)
        _settings(client, h, ofac_enabled=True)
        return sid, h

    def test_shared_by_the_owner_only(self, client, checked, on, named):
        cust, _comp = named
        _decide(client, checked, cust)
        sid, h = self._other(client, "cc-ofac-other")
        assert client.get(OFAC, headers=h).json()["total"] == 0
        assert _decide(client, h, cust).status_code == 404
        _link_owner(on, sid)
        assert client.get(OFAC, headers=h).json()["total"] == 1
        assert "customer_ofac_review" not in _levels(_look(client, h, cust))

    def test_purge_moves_or_deletes_the_answers(self, client, checked, on, named):
        from api.Core.Clock import utc_now
        from api.Modules.Billing.Services.retention import purge_expired_stores
        from api.Modules.CheckCashing.Models import OfacDecision
        from api.Modules.Tenancy.Models import Store
        cust, comp = named
        sid, h = self._other(client, "cc-ofac-sib")
        _link_owner(on, sid)
        gone = _mk_company(client, checked, "Zyxco LLC", account_number="99887766")
        _decide(client, checked, cust)
        _decide(client, checked, gone, uid=202, party="company")
        # The sibling cashes for this customer, so the customer stays.
        assert _cash(client, h, cust, comp).status_code == 201
        with db_session():
            store = db.session.get(Store, on)
            store.plan = "inactive"
            store.data_retention_until = utc_now() - timedelta(days=1)
            db.session.commit()
            assert purge_expired_stores(db.session) == 1
            db.session.commit()
            [row] = db.session.query(OfacDecision).all()
            assert (row.store_id, row.customer_id, row.decided_by) == (
                sid, cust["id"], None)
