"""Everything scanned for an invoice is looked up in one question, at
"Next" (owner, 2026-12-30: "next k button per dekh leve k kon se product
ha aur kon se nahi"). Each code is told what it is alone, and never what
another one is: two UPCs are two products.
"""
from datetime import date, timedelta

import pytest

from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client
from tests.Modules.Catalog.test_verify import (  # noqa: F401 (fixtures)
    API, _add, _call, _department, _new, _new_line, day, h, vendor,
)

COLA, TISSUE = "012345678905", "036000291452"
ROLL, CAN = "070000000036", "070000000029"


def _ask(client, h, *codes, code=200, **more):
    asked = [one if isinstance(one, dict) else {"code": one} for one in codes]
    said = _call(client, h, "post", "/products/lookup", code, codes=asked, **more)
    return said["found"] if code == 200 else said


def _sold(store_id, on, code, name, *, merch="12", price=199, back=0):
    """The register sold one of it, `back` days ago."""
    from api.Modules.PosImport.Models import (
        PosItemDaySale, PosTransaction, PosTransactionLine,
    )
    when = date.fromisoformat(on) - timedelta(days=back)
    txn = PosTransaction(
        store_id=store_id, business_date=when, reporting_date=when, kind="sale",
        source_file=f"T{code}-{back}.xml",
    )
    db.session.add(txn)
    db.session.flush()
    db.session.add_all([
        PosTransactionLine(
            transaction_id=txn.id, store_id=store_id, business_date=when,
            reporting_date=when, pos_code=code, quantity=1, amount_cents=price,
            regular_price_cents=price),
        PosItemDaySale(
            store_id=store_id, business_date=when, pos_code=code, description=name,
            merchandise_code=merch, quantity=1, amount_cents=price),
    ])


def test_many_codes_say_what_each_alone_says(client, h, vendor, day, test_store_id):
    """Every kind of code at once, twice, by scanner and by hand: the
    same answers as one by one, in the order they were asked."""
    from api.Modules.Catalog.Models import Product
    from api.Modules.PosImport.Models import PosMerchandiseMap
    other = _call(client, h, "post", "/vendors", 201, name="Snacks Co")["vendor"]["id"]
    soda = _department(test_store_id)
    _add(client, h, COLA, department_id=soda, vendor_id=vendor)
    _add(client, h, "049000006346")                     # a can; short: 04963406
    single = _add(client, h, CAN)
    _add(client, h, ROLL, pack_of_item_id=single["id"], pack_units=10)
    _add(client, h, "1", item_number="7712", vendor_id=vendor)
    _add(client, h, "2", item_number="7712", vendor_id=other)
    _add(client, h, "3", item_number="55210")
    gone = _add(client, h, "4821")
    _call(client, h, "delete", f"/items/{gone['id']}")
    with db_session():
        db.session.add_all([
            Product(gtin="00036000291452", name="Tissues", source="manual"),
            PosMerchandiseMap(
                store_id=test_store_id, merchandise_code="12", department_id=soda),
        ])
        _sold(test_store_id, day(), "00000000055210", "MINTS 55210", back=3)
        _sold(test_store_id, day(), "60123", "GUM NOW", price=149, back=1)
        _sold(test_store_id, day(), "60123", "GUM THEN", price=129, back=9)
        _sold(test_store_id, day(), "60999", "LAST YEAR", back=300)
        db.session.commit()
    codes = [
        COLA, "0-12345-67890-5", "1234567890", "04963406", "049000006346", CAN, ROLL,
        TISSUE, "7712", "007712", "55210", "4821", "60123", "60999", "0000", "nobody 1",
        COLA,
    ]
    alone = lambda code, by_hand, whose: _call(  # noqa: E731
        client, h, "get", f"/products/lookup?code={code}&by_hand={by_hand}"
        + (f"&vendor_id={whose}" if whose else ""))
    for by_hand in (False, True):
        for whose in (None, vendor, other):
            said = _ask(client, h, *(
                {"code": code, "by_hand": by_hand} for code in codes), vendor_id=whose)
            assert said == [alone(code, by_hand, whose) for code in codes]
    # And what they said is right, not only alike.
    said = dict(zip(codes, _ask(client, h, *codes)))
    name = lambda code: said[code]["item"] and said[code]["item"]["name"]  # noqa: E731
    assert [name(c) for c in (COLA, "0-12345-67890-5", "1234567890", "04963406")] == [
        f"Item {COLA}"] * 3 + ["Item 049000006346"]
    assert (name(CAN), name(ROLL)) == (f"Item {CAN}", f"Item {ROLL}")
    assert (name("7712"), name("4821"), name("60123")) == (None, None, None)
    assert said[TISSUE]["product"]["name"] == "Tissues"
    assert said["60123"]["register_item"] == {
        "name": "GUM NOW", "department_id": soda, "price": 1.49}
    assert said["60999"]["register_item"] is None
    assert [c for c in codes if said[c]["kind"] == "invalid"] == ["0000"]
    # A mix: the same number scanned, and typed off the paper.
    both = _ask(client, h, "7712", {"code": "7712", "by_hand": True}, vendor_id=other)
    assert [one["item"] and one["item"]["pos_code"] for one in both] == [None, "2"]


def test_two_upcs_of_one_invoice_are_two_items(client, h, vendor, day):
    """A roll and the can in it, scanned on one paper (owner, 2026-12-27,
    again 2026-12-30: "do alag upc ha toh woo alag hi product count
    honga"). Each has its own line, cost, price and stock."""
    assert [one["item"] for one in _ask(client, h, ROLL, CAN)] == [None, None]
    bill = _new(
        client, h, vendor, day(),
        _new_line(ROLL, "Copenhagen roll", 22, quantity=2, unit_cost=20),
        _new_line(CAN, "Copenhagen can", 5, quantity=3, unit_cost=4), verify=True)
    assert len(bill["lines"]) == 2 == len({one["item_id"] for one in bill["lines"]})
    roll, can = (one["item"] for one in _ask(client, h, ROLL, CAN))
    assert (roll["name"], roll["cost"], roll["price"]) == ("Copenhagen roll", 20, 22)
    assert (can["name"], can["cost"], can["price"]) == ("Copenhagen can", 4, 5)
    assert roll["pack_of_item_id"] is can["pack_of_item_id"] is None
    # Linked by a person, they are still told apart.
    _call(client, h, "put", f"/items/{roll['id']}",
          pack_of_item_id=can["id"], pack_units=5)
    again = _ask(client, h, ROLL, CAN, ROLL)
    assert [one["item"]["id"] for one in again] == [roll["id"], can["id"], roll["id"]]


def test_a_thousand_codes_are_as_few_queries_as_ten(client, h, vendor, day, test_store_id):
    from sqlalchemy import event
    from api.Modules.Catalog.Models import PriceBookItem
    departments = [_department(test_store_id, f"D{n}") for n in range(3)]
    with db_session():
        db.session.add_all(
            PriceBookItem(
                store_id=test_store_id, pos_code=str(n), name=f"N{n}",
                department_id=departments[n % 3], vendor_id=vendor,
                item_number=f"V{n}",
            ) for n in range(20_000, 20_400))
        for n in range(30_000, 30_300):
            _sold(test_store_id, day(), str(n), f"S{n}", back=n % 5)
        db.session.commit()
    known = [str(n) for n in range(20_000, 20_400)]
    sold = [str(n) for n in range(30_000, 30_300)]
    typed = [{"code": f"V{n}", "by_hand": True} for n in range(20_000, 20_100)]
    nobody = [str(n) for n in range(40_000, 40_200)]

    def queries(*codes):
        asked: list[str] = []
        with db_session():
            engine = db.session.get_bind()
        note = lambda _c, _cur, sql, *_: asked.append(sql)  # noqa: E731
        event.listen(engine, "before_cursor_execute", note)
        try:
            said = _ask(client, h, *codes, vendor_id=vendor)
        finally:
            event.remove(engine, "before_cursor_execute", note)
        return len(asked), said

    few, _ = queries(*known[:3], *sold[:3], *typed[:2], *nobody[:2])
    many, said = queries(*known, *sold, *typed, *nobody)
    assert len(said) == 1000
    assert [one["item"]["name"] for one in said[:400]] == [f"N{n}" for n in known]
    assert said[0]["item"]["department_name"] == "D2"
    assert [one["register_item"]["name"] for one in said[400:700]] == [f"S{n}" for n in sold]
    assert [one["item"]["pos_code"] for one in said[700:800]] == known[:100]
    assert all(one["item"] is one["register_item"] is None for one in said[800:])
    # 500 codes are asked about at a time: a second round of a few.
    assert many <= few * 3, (few, many)


def test_the_question_for_many_codes_is_checked(client, h, vendor, test_store_id):
    from api.Modules.Catalog.Models import PriceBookItem
    from api.Modules.Tenancy.Models import Store
    url = f"{API}/products/lookup"
    for body in (
        {}, {"codes": []}, {"codes": [{"code": ""}]}, {"codes": [{"code": "9" * 65}]},
        {"codes": ["123"]}, {"codes": [{"code": "1"}] * 1001},
        {"codes": [{"code": "1"}], "store_id": 1},
    ):
        assert client.post(url, headers=h, json=body).status_code == 422, body
    with db_session():
        beside = Store(name="Beside", slug="beside", plan="basic", business_type="cstore")
        db.session.add(beside)
        db.session.flush()
        db.session.add(PriceBookItem(
            store_id=beside.id, pos_code="777", name="Theirs", item_number="K1"))
        db.session.commit()
        items = db.session.query(PriceBookItem).count()
    said = _ask(client, h, "777", {"code": "K1", "by_hand": True})
    assert [one["item"] for one in said] == [None, None]
    with db_session():      # it only reads
        assert db.session.query(PriceBookItem).count() == items


@pytest.mark.parametrize("boxes, status", [
    ({}, 403),
    ({"dayclose": {"read": True}}, 403),
    ({"catalog": {"read": True}}, 200),
    ({"purchases": {"read": True, "create": True}}, 200),
])
def test_who_may_ask_for_many_codes(client, test_store_id, boxes, status):
    """Whoever may look one up; and it changes nothing for the others."""
    _c, token = make_employee_client(test_store_id, permissions=boxes)
    h = {"Authorization": f"Bearer {token}"}
    one = client.get(f"{API}/products/lookup?code=1", headers=h).status_code
    many = client.post(
        f"{API}/products/lookup", headers=h, json={"codes": [{"code": "1"}]}).status_code
    assert (one, many) == (status, status)


def test_a_lapsed_store_hears_why(client, h, test_store_id):
    """It could not save the invoice either. The page keeps the list and
    shows this sentence."""
    from api.Modules.Tenancy.Models import Store
    with db_session():
        store = db.session.get(Store, test_store_id)
        store.plan = "inactive"
        db.session.commit()
    h = {"Authorization": f"Bearer {login_admin(client, test_store_id)}"}
    said = client.post(
        f"{API}/products/lookup", headers=h, json={"codes": [{"code": "1"}]})
    assert said.status_code == 402 and len(str(said.json()["detail"])) > 10
