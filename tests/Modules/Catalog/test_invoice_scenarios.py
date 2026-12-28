"""What really happens to a store's paper invoices, one scenario a test.

The list of every scenario, with what is right and the test that holds
it, is ``api/Modules/Catalog/SCENARIOS.md``. These are the ones the
rules of the other files did not ask for by themselves: how a paper
prints a code, the barcode on the box, the same paper twice, a wrong
year, a paper that comes to nothing, an item deleted while its goods
wait, credits, deposits and fees.
"""
import random
import time
from datetime import datetime, timedelta
from urllib.parse import quote

import pytest

from api.Core.Clock import utc_now
from api.Modules.Catalog.Services.barcodes import (
    check_digit, clean_code, inside_box, normalize_scan_code,
)
from tests._modules import give_admin_boxes
from tests.Modules.Catalog.test_stock import _sell
from tests.Modules.Catalog.test_verify import (  # noqa: F401
    _add, _as_sent, _call, _count, _department, _item, _line, _new, _new_line,
    _on_hand, _put, day, h, vendor,
)

UPC = "028400724685"        # printed "0 28400 72468 5", or "28400-72468"
PRINTED = (
    "28400-72468", "28400 72468", "0 28400 72468 5", "0-28400-72468-5",
    "028400-724685", "28400\u201372468", "00028400724685", "2840072468", UPC,
)
BOX = "10028400724682"      # a box of them


def _look(client, h, code):
    return _call(client, h, "get", f"/products/lookup?code={quote(code)}")


def _save(client, h, vendor, on, number, code=201, **fields):
    """A paper with its own number; the question is not answered."""
    saved = _call(client, h, "post", "/invoices", code, **{
        "vendor_id": vendor, "invoice_number": number, "invoice_date": on,
        "lines": [], "paper_total": 50, **fields,
    })
    return saved["invoice"] if code == 201 else saved


def _owed(client, h):
    return _call(client, h, "get", "/invoices/owed")


def _tab(client, h, tab):
    found = _call(client, h, "get", f"/invoices?tab={tab}")
    assert found["total"] == found["counts"][tab or "all"]
    return [row["invoice_number"] for row in found["rows"]]


# ── The code as the paper prints it ────────────────────────


@pytest.mark.parametrize("printed", PRINTED)
def test_a_code_typed_as_the_paper_prints_it_is_that_item(
    client, h, vendor, day, printed,
):
    item = _add(client, h, UPC, name="Chips")
    assert _look(client, h, printed)["item"]["id"] == item["id"]
    bill = _new(client, h, vendor, day(), _new_line(printed, "Chips", 2), verify=True)
    assert [line["item_id"] for line in bill["lines"]] == [item["id"]]
    assert "already exists" in _call(
        client, h, "post", "/items", 409, pos_code=printed, name="Chips")


@pytest.mark.parametrize("printed", PRINTED)
def test_an_item_made_from_a_printed_code_is_what_the_register_sells(
    client, h, vendor, day, test_store_id, printed,
):
    line = _new_line(printed, "Chips", 2, quantity=9)
    bill = _new(client, h, vendor, day(1), line, verify=True)
    item = {"id": bill["lines"][0]["item_id"]}
    assert _item(client, h, item)["pos_code"].isdigit()
    _count(client, h, item, 20)
    _sell(test_store_id, UPC, utc_now() + timedelta(minutes=1), 3)
    assert _on_hand(client, h, item) == 17


@pytest.mark.parametrize("made", ["1-2", "12-34", "AB-1234567", "HOT DOG", "123-456"])
def test_a_code_the_store_made_keeps_its_dash(client, h, made):
    assert clean_code(f" {made} ") == made
    assert _add(client, h, made)["pos_code"] == made
    assert _look(client, h, made)["item"]["pos_code"] == made


def test_the_price_book_and_the_stock_find_a_code_however_it_is_typed(client, h):
    chips, can = _add(client, h, UPC, name="Chips"), _add(client, h, "042100005264")
    for item in (chips, can):
        _count(client, h, item, 1)
    for typed, ids in (
        *((printed, [chips["id"]]) for printed in PRINTED),
        # Halfway, as it is typed off the paper or the box.
        *((half, [chips["id"]]) for half in (
            "28400", "0 28400", "0 28400 7", "28400-7246", "0-28400-72468")),
        ("8400", []), ("2 8", []),          # from the first digit on
        ("02840", [chips["id"]]), ("0 28400 724", [chips["id"]]),
        ("04252614", [can["id"]]),          # the short one on the can
        ("chi", [chips["id"]]), ("  ", [chips["id"], can["id"]]),
    ):
        for path in ("/items", "/stock"):
            rows = _call(client, h, "get", f"{path}?q={quote(typed)}")["rows"]
            assert [r.get("id", r.get("item_id")) for r in rows] == ids, (path, typed)


def test_the_longest_code_there_is_room_for(client, h):
    from api.Modules.Catalog.Models import CODE_LENGTH
    assert _add(client, h, "A" * CODE_LENGTH)["pos_code"] == "A" * CODE_LENGTH
    _call(client, h, "post", "/items", 422, pos_code="A" * (CODE_LENGTH + 1), name="x", price=1)


@pytest.mark.parametrize("sold, typed, found", [
    *((UPC, printed, True) for printed in PRINTED), (UPC, "28400-724", True),
    ("02840072468", UPC, True), ("00028400724685", UPC, True),
    ("77", "0077", True), ("77", "78", False), (UPC, "%", False), ("77", "_", False)])
def test_a_sale_is_found_however_its_code_is_typed(
    client, h, day, test_store_id, sold, typed, found,
):
    """In Transactions and in Item movement, as in the price book."""
    _sell(test_store_id, sold, datetime.fromisoformat(day()))
    for page in ("transaction-lines", "item-movement"):
        rows = client.get(
            f"/api/v2/posimport/{page}?start={day()}&end={day()}&q={quote(typed)}",
            headers=h).json()["rows"]
        assert [row["pos_code"] for row in rows] == [sold] * found, page


def test_a_store_code_with_a_dash_is_not_the_one_without(client, h):
    dash, bare = _add(client, h, "1-2"), _add(client, h, "12")
    find = lambda q: [  # noqa: E731
        r["id"] for r in _call(client, h, "get", f"/items?q={quote(q)}")["rows"]]
    assert (find("1-2"), find("12")) == ([dash["id"]], [bare["id"]])
    assert find("0") == []


@pytest.mark.parametrize("typed", ["%", "_", "100%", "a_b"])
def test_a_percent_sign_in_a_search_is_a_percent_sign(client, h, vendor, day, typed):
    juice, plain = _add(client, h, "1", name="100% a_b juice"), _add(client, h, "2")
    for item in (juice, plain):
        _count(client, h, item, 1)
    for path in ("/items", "/stock"):
        rows = _call(client, h, "get", f"{path}?q={quote(typed)}")["rows"]
        assert [row.get("id", row.get("item_id")) for row in rows] == [juice["id"]]
    _save(client, h, vendor, day(), "41")
    _save(client, h, vendor, day(1), "a_b 100%")
    found = _call(client, h, "get", f"/invoices?q={quote(typed)}")["rows"]
    assert [row["invoice_number"] for row in found] == ["a_b 100%"]


# ── The barcode on the box ─────────────────────────────────


def test_a_box_says_what_is_in_it():
    """Digits 2 to 13 are the item's own without its check digit; the
    first one is only a number for the box (GS1 General Specifications)."""
    assert inside_box(BOX) == UPC
    assert inside_box("1 00 28400 72468 2") == UPC
    dice = random.Random(1)
    for _ in range(500):
        body = "".join(dice.choice("0123456789") for _ in range(11))
        item = body + str(check_digit(body))
        for first in "12345678":
            box = f"{first}0{body}"
            box += str(check_digit(box))
            assert normalize_scan_code(inside_box(box)).key == item.zfill(14)
    # By weight, no box, a wrong check digit, an item's own barcode.
    for other in ("90028400724688", "00028400724685", "10028400724683", UPC, "1", ""):
        assert inside_box(other) is None


def test_scanning_a_box_finds_what_is_in_it(client, h):
    assert _look(client, h, BOX)["box_of"] == {
        **_look(client, h, UPC), "code": UPC, "item": None}
    chips = _add(client, h, UPC, name="Chips", case_size=8)
    found = _look(client, h, BOX)
    assert (found["item"], found["box_of"]["item"]["id"]) == (None, chips["id"])
    # The item's own barcode is no box.
    assert _look(client, h, UPC)["box_of"] is None


def test_a_box_sold_under_its_own_barcode_is_that_item(client, h, test_store_id):
    _add(client, h, UPC, name="Chips")
    box = _add(client, h, BOX, name="Box of chips")
    found = _look(client, h, BOX)
    assert (found["item"]["id"], found["box_of"]) == (box["id"], None)
    # Not in the price book, but the register sells it as it is.
    _call(client, h, "delete", f"/items/{box['id']}")
    _sell(test_store_id, BOX, utc_now())
    found = _look(client, h, BOX)
    assert found["register_item"] is not None and found["box_of"] is None


# ── The same paper twice ───────────────────────────────────


@pytest.mark.parametrize("again", [
    "INV 0012", "inv12", "INV-12", "INV/12", "Inv. 0012", "INV_12",
    "12", "0012", "#12", "Invoice 12", "Invoice No. 12", "no 12", "Bill 12",
    "N\u00b0 12", "N\u00ba12"])
def test_a_number_typed_another_way_is_asked_about(client, h, vendor, day, again):
    first = _save(client, h, vendor, day(5), "INV-0012")
    question = _save(client, h, vendor, day(), again, 409, paper_total=7)
    assert question == {
        "code": "same_invoice", "invoice_id": first["id"], "number": "INV-0012",
        "date": day(5), "total": 50, "message": question["message"],
    }
    # Asked, nothing is saved; answered, it is.
    assert _tab(client, h, "") == ["INV-0012"]
    _save(client, h, vendor, day(), again, paper_total=7, another_paper=True)
    assert len(_tab(client, h, "")) == 2


@pytest.mark.parametrize("one, again", [
    ("INV-A100", "A100"), ("Invoice: A-100", "a100"), ("Inv # A-0100", "A100"),
    ("NOVA-7", "nova 7"), ("N-55", "55"), ("\u2116 55", "55")])
def test_a_number_with_letters_typed_another_way_is_asked_about(
    client, h, vendor, day, one, again,
):
    _save(client, h, vendor, day(5), one)
    assert _save(client, h, vendor, day(), again, 409, paper_total=7)["number"] == one


@pytest.mark.parametrize("one, other", [
    ("NOVA-7", "VA-7"), ("BILLY-3", "Y-3"), ("N55", "55"), ("NO", "INV")])
def test_the_letters_of_a_number_are_its_own(client, h, vendor, day, one, other):
    _save(client, h, vendor, day(5), one)
    _save(client, h, vendor, day(), other, paper_total=7)


@pytest.mark.parametrize("other", ["INV-13", "120", "1-2-3", "CR-12", "12A", "INV"])
def test_another_number_is_another_paper(client, h, vendor, day, other):
    _save(client, h, vendor, day(5), "INV-0012")
    _save(client, h, vendor, day(), other, paper_total=7)


def test_the_very_same_number_is_refused_whatever_is_answered(client, h, vendor, day):
    _save(client, h, vendor, day(5), "A-12")
    for again in ("A-12", "a-12", " A-12 "):
        assert "already exists" in _save(
            client, h, vendor, day(), again, 409, another_paper=True)


def test_the_same_day_and_total_under_another_number_is_asked_about(
    client, h, vendor, day,
):
    _save(client, h, vendor, day(5), "4471")
    assert _save(client, h, vendor, day(5), "4417", 409)["number"] == "4471"
    for number, on, total in (
        ("1", day(4), 50), ("2", day(5), 50.01), ("3", day(5), -50),
        ("4", day(5), 0), ("5", day(5), 0),     # nothing is no amount
    ):
        _save(client, h, vendor, on, number, paper_total=total)
    other = _call(client, h, "post", "/vendors", 201, name="Pepsi")["vendor"]["id"]
    _save(client, h, other, day(5), "4471")


def test_a_correction_is_asked_only_about_what_it_changes(client, h, vendor, day):
    item = _add(client, h, "1")
    _save(client, h, vendor, day(5), "4471")
    twin = _save(client, h, vendor, day(5), "0-4471", another_paper=True)
    # Two papers, somebody said so: never asked again about the same.
    for change in (
        {"notes": "x"}, {"status": "paid", "paid_how": "cash"},
        {"lines": [_line(item)]}, {"verify": True},
        _as_sent(twin, tax=1, paper_total=50),
    ):
        twin = _put(client, h, twin, **change)
    # Another day: only the day and the total are looked at.
    twin = _put(client, h, twin, invoice_date=day(3))
    question = _put(client, h, twin, 409, invoice_date=day(5))
    assert (question["code"], question["number"]) == ("same_invoice", "4471")
    assert _put(client, h, twin, 409, invoice_number="4471 -")["code"] == "same_invoice"
    twin = _put(client, h, twin, invoice_date=day(5), another_paper=True)
    assert twin["invoice_date"] == day(5)


def test_the_question_verifies_and_makes_nothing(client, h, vendor, day):
    _save(client, h, vendor, day(5), "4471")
    lines = [_new_line("777", "Gum", 1, quantity=5, unit_cost=10)]
    body = {"lines": lines, "paper_total": None, "verify": True}
    assert _save(client, h, vendor, day(5), "9", 409, **body)["code"] == "same_invoice"
    assert _call(client, h, "get", "/items")["rows"] == []
    assert _save(client, h, vendor, day(5), "9", another_paper=True, **body)["verified_at"]
    assert len(_call(client, h, "get", "/items")["rows"]) == 1


# ── The date ───────────────────────────────────────────────


@pytest.mark.parametrize("wrong", ["0026-12-01", "1999-12-31", "2062-12-26", "9999-12-31"])
@pytest.mark.parametrize("box", ["invoice_date", "due_date", "paid_on"])
def test_a_year_that_cannot_be_is_refused(client, h, vendor, day, box, wrong):
    fields = {"status": "paid", "paid_how": "cash", "paid_on": day(), box: wrong}
    refusal = _call(client, h, "post", "/invoices", 422, **{
        "vendor_id": vendor, "invoice_number": "1", "invoice_date": day(),
        "paper_total": 5, **fields})
    assert refusal == {
        "field": box, "message": "This date cannot be right. Check the year."}
    bill = _save(client, h, vendor, day(), "1")
    _put(client, h, bill, 422, **fields)
    if box == "paid_on":
        _call(client, h, "post", "/invoices/pay", 422, invoice_ids=[bill["id"]],
              paid_how="cash", paid_on=wrong)


def test_an_old_paper_and_one_dated_ahead_are_saved(client, h, vendor, day):
    """Asked about on the page, never refused: a store may catch up."""
    for number, on in (("1", day(700)), ("2", day(-60)), ("3", day(-1))):
        assert _save(client, h, vendor, on, number, verify=True)["verified_at"]


# ── Nothing to pay ─────────────────────────────────────────


def test_a_paper_that_comes_to_nothing_is_owed_by_nobody(client, h, vendor, day):
    item = _add(client, h, "1")
    free = _new(client, h, vendor, day(), _line(item, 5, 0), verify=True,
                invoice_number="free")
    swap = _new(client, h, vendor, day(), _line(item, 1, 2),
                _line(item, 1, 2, is_return=True), verify=True, invoice_number="swap")
    assert (free["total"], swap["total"], free["status"]) == (0, 0, "open")
    assert _owed(client, h) == {"rows": [], "total": 0}
    assert _tab(client, h, "not_paid") == []
    assert len(_tab(client, h, "")) == 2
    # A credit is: the vendor owes the store.
    _save(client, h, vendor, day(1), "back", paper_total=-3)
    assert _tab(client, h, "not_paid") == ["back"]
    assert _owed(client, h)["total"] == -3


# ── An item deleted while its goods wait ───────────────────


def _deleted(client, h, item):
    _call(client, h, "delete", f"/items/{item['id']}")


def _reopened(client, h, bill):
    return _call(client, h, "get", f"/invoices/{bill['id']}")["invoice"]


def test_goods_of_an_item_deleted_before_verify_are_not_lost(
    client, h, vendor, day, test_store_id,
):
    soda = _department(test_store_id)
    item = _add(client, h, UPC, name="Chips", price=2.5, department_id=soda, case_size=8)
    bill = _new(client, h, vendor, day(1), _line(item, 2, 8, buy_unit="case"))
    _deleted(client, h, item)
    waits = _reopened(client, h, bill)
    [line] = waits["lines"]
    assert {k: line[k] for k in (
        "item_id", "new_code", "description", "new_price", "new_department_id",
        "units_per_case", "quantity", "line_total",
    )} == {
        "item_id": None, "new_code": UPC, "description": "Chips", "new_price": 2.5,
        "new_department_id": soda, "units_per_case": 8, "quantity": 2, "line_total": 16,
    }
    assert waits["new_items"] == 0          # nothing left to type
    done = _put(client, h, bill, verify=True)
    assert done["lines"][0]["item_id"] == item["id"]
    now = _item(client, h, item)
    assert (now["name"], now["price"], now["cost"]) == ("Chips", 2.5, 1)
    _count(client, h, item, 3)
    assert _on_hand(client, h, item) == 3


def test_an_invoice_open_on_the_page_while_its_item_is_deleted(client, h, vendor, day):
    """The page sends the item it knew."""
    item = _add(client, h, "1", name="Chips")
    bill = _new(client, h, vendor, day(1), _line(item, 5, 2))
    _deleted(client, h, item)
    done = _put(client, h, bill, **{
        k: v for k, v in _as_sent(bill, verify=True).items() if k != "status"},
        seen_at=bill["updated_at"])
    assert done["lines"][0]["item_id"] == item["id"]
    assert _item(client, h, item)["cost"] == 2


def test_the_page_that_still_shows_a_deleted_item_says_what_to_do(
    client, h, vendor, day, test_store_id,
):
    """It has no department, so it cannot be made again by itself, and
    the page shows an ordinary line without a box to finish."""
    soda, item = _department(test_store_id), _add(client, h, "1", name="Chips")
    _deleted(client, h, item)
    lines = [_line(item, 5, 2)]
    want = '"Chips" was deleted from the price book. Press Remove on its line'
    assert _new(client, h, vendor, day(), *lines, verify=True, code=409).startswith(want)
    # On a verified one too, where the page has no Save.
    other = _add(client, h, "2")
    counts = _new(client, h, vendor, day(), _line(other), verify=True)
    assert _put(client, h, counts, 409, verify=True, lines=[
        _line(other), *lines]).startswith(want)
    bill = _new(client, h, vendor, day(), *lines)
    assert (bill["new_items"], bill["lines"][0]["new_code"]) == (1, "1")
    assert _put(client, h, bill, 409, verify=True) == "Finish 1 new item first."
    [line] = _as_sent(bill)["lines"]
    done = _put(client, h, bill, verify=True, lines=[{**line, "new_department_id": soda}])
    assert done["lines"][0]["item_id"] == item["id"]


def test_deleting_an_item_reads_its_own_lines_only(client, h, vendor, day):
    """A paper of hundreds of other items makes it no slower."""
    from sqlalchemy import event
    from tests._app import db
    alone, waits = _add(client, h, "1"), _add(client, h, "2")
    others = [_add(client, h, str(n)) for n in range(3, 43)]
    for _ in range(2):
        _new(client, h, vendor, day(), *map(_line, (waits, *others)))
    asked = []
    note = lambda *args: asked.append(args[2])  # noqa: E731
    counts = []
    engine = db.engine
    for item in (alone, waits):
        asked.clear()
        event.listen(engine, "before_cursor_execute", note)
        _deleted(client, h, item)
        event.remove(engine, "before_cursor_execute", note)
        counts.append(len(asked))
    assert 0 < counts[1] <= counts[0] + 8, counts


def test_what_only_went_back_brings_no_deleted_item_back(client, h, vendor, day):
    item = _add(client, h, "1", name="Chips")
    back = _new(client, h, vendor, day(1), _line(item, 5, 2, is_return=True))
    _deleted(client, h, item)
    done = _put(client, h, back, verify=True)
    assert (done["lines"][0]["item_id"], done["total"]) == (item["id"], -10)
    assert _call(client, h, "get", "/items")["rows"] == []


@pytest.mark.parametrize("at_once", [True, False])
@pytest.mark.parametrize("after", [True, False])
def test_a_deleted_cartons_goods_are_asked_about_on_another_date(
    client, h, vendor, day, at_once, after,
):
    """Its goods stay on the single's shelf, but the single was counted
    on the new date: did they come before that count or after it?"""
    single = _add(client, h, "1", name="Pack")
    carton = _add(client, h, "2", pack_of_item_id=single["id"], pack_units=10)
    bill = _new(client, h, vendor, day(3), _line(carton, 2, 20), verify=True)
    _count(client, h, single, 5)
    _deleted(client, h, carton)
    if not at_once:         # twice, and the whole form, as the page sends it
        for tax in (0, 1):
            bill = _put(client, h, bill, **{
                **_as_sent(bill), "invoice_date": day(), "tax": tax, "verify": None})
        assert _on_hand(client, h, single) == 5
    asked = _put(client, h, bill, 409, invoice_date=day(), verify=True)
    assert (asked["code"], asked["item"]) == ("counted_same_day", "Pack")
    bill = _put(client, h, bill, invoice_date=day(), verify=True, came_after_count=after)
    assert _on_hand(client, h, single) == (25 if after else 5)
    # Said once, it holds until the date moves again.
    bill = _put(client, h, bill, tax=2, verify=True)
    assert _on_hand(client, h, single) == (25 if after else 5)


@pytest.mark.parametrize("at_once", [True, False])
@pytest.mark.parametrize("how", ["taken off", "linked later", "linked to another"])
def test_a_date_corrected_moves_no_goods_to_another_shelf(
    client, h, vendor, day, how, at_once,
):
    """In one save with Verify, or saved by one person and verified by
    another: 20 singles came in cartons, or 2 of what is a carton now.
    They came after the count of the day the invoice is really of."""
    single, other = _add(client, h, "1"), _add(client, h, "3")
    packed = {"pack_of_item_id": single["id"], "pack_units": 10}
    carton = _add(client, h, "2", **({} if how == "linked later" else packed))
    bill = _new(client, h, vendor, day(3), _line(carton, 2, 20), verify=True)
    for one in (single, other):
        _count(client, h, one, 5)
    _call(client, h, "put", f"/items/{carton['id']}", **{
        "taken off": {"pack_of_item_id": None}, "linked later": packed,
        "linked to another": {"pack_of_item_id": other["id"], "pack_units": 10},
    }[how])
    if not at_once:
        bill = _put(client, h, bill, invoice_date=day())
    bill = _put(client, h, bill, **_as_sent(
        bill, invoice_date=day(), verify=True, came_after_count=True))
    assert (_on_hand(client, h, single), _on_hand(client, h, other)) == (
        5 if how == "linked later" else 25, 5)


def test_an_item_deleted_after_verify_stays_deleted(client, h, vendor, day):
    """Its goods were on the shelf; a correction does not sell it again."""
    item, other = _add(client, h, "1", name="Chips"), _add(client, h, "2")
    bill = _new(client, h, vendor, day(3), _line(item, 5, 2), _line(other), verify=True)
    _deleted(client, h, item)
    for change in ({"tax": 1}, {"invoice_date": day(2)}, {"tax": 2, "verify": True}):
        bill = _put(client, h, bill, **change)
        assert bill["lines"][0]["item_id"] == item["id"]
    bill = _put(client, h, bill, lines=_as_sent(bill)["lines"], tax=3, verify=True)
    assert bill["lines"][0]["item_name"] == "Chips"
    assert [row["id"] for row in _call(client, h, "get", "/items")["rows"]] == [other["id"]]


def test_verify_undone_after_its_item_was_deleted(client, h, vendor, day):
    """As if it never was verified: its goods wait again."""
    item = _add(client, h, "1", name="Chips")
    bill = _new(client, h, vendor, day(1), _line(item, 5, 2), verify=True)
    _deleted(client, h, item)
    bill = _put(client, h, bill, verify=False)
    assert (bill["lines"][0]["item_id"], bill["lines"][0]["new_code"]) == (None, "1")
    assert _put(client, h, bill, verify=True)["lines"][0]["item_id"] == item["id"]
    assert _item(client, h, item)["cost"] == 2


def test_a_deleted_item_without_a_department_is_finished_first(
    client, h, vendor, day, test_store_id,
):
    item = _add(client, h, "1", name="Chips")
    bill = _new(client, h, vendor, day(1), _line(item, 5, 2))
    soda = _department(test_store_id)
    _deleted(client, h, item)
    assert _put(client, h, bill, 409, verify=True) == "Finish 1 new item first."
    lines = _as_sent(_reopened(client, h, bill))["lines"]
    lines[0]["new_department_id"] = soda
    assert _put(client, h, bill, lines=lines, verify=True)["verified_at"]


# ── A long paper ───────────────────────────────────────────


def test_the_page_and_the_server_know_the_same_most_lines():
    """The page says it in its own words before the server refuses."""
    from pathlib import Path

    from api.Modules.Catalog.Requests import MAX_INVOICE_LINES
    page = Path("frontend/src/lib/invoiceLines.ts").read_text(encoding="utf-8")
    assert f"export const MOST_LINES = {MAX_INVOICE_LINES};" in page


def test_a_thousand_lines_are_one_invoice(client, h, vendor, day):
    lines = [_new_line(f"C{n:05}", f"Item {n}", 2) for n in range(1000)]
    start = time.monotonic()
    bill = _new(client, h, vendor, day(1), *lines)
    assert bill["line_count"] == 1000 and bill["new_items"] == 0
    assert _put(client, h, bill, verify=True)["total"] == 1000
    assert time.monotonic() - start < 60        # some 15 s; never a time-out
    _call(client, h, "post", "/invoices", 422, vendor_id=vendor, invoice_number="x",
          invoice_date=day(), lines=[_line({"id": 1})] * 1001)


# ── Credits, deposits, fees ────────────────────────────────


def test_a_deposit_charged_and_given_back_is_in_no_cost(client, h, vendor, day):
    item = _add(client, h, "1", cost=1)
    _count(client, h, item, 0)
    bill = _new(
        client, h, vendor, day(), _line(item, 2, 24, buy_unit="case", units_per_case=24),
        {"description": "Deposit", "quantity": 2, "unit_cost": 15},
        {"description": "Deposit", "quantity": 1, "unit_cost": 15, "is_return": True},
        {"description": "Split case fee", "unit_cost": 1.25},
        tax=3.1, verify=True, came_after_count=True,
    )
    assert bill["total"] == 48 + 30 - 15 + 1.25 + 3.1
    assert (_item(client, h, item)["cost"], _on_hand(client, h, item)) == (1, 48)


def test_a_credit_without_goods_moves_nothing(client, h, vendor, day):
    """Money back for a promotion (a bill-back): no item went anywhere."""
    item = _add(client, h, "1", cost=1)
    _new(client, h, vendor, day(1), _line(item, 5, 2), verify=True)
    _count(client, h, item, 5)
    credit = _new(client, h, vendor, day(), {
        "description": "Promotion", "unit_cost": 4, "is_return": True}, verify=True)
    assert credit["total"] == -4
    assert (_item(client, h, item)["cost"], _on_hand(client, h, item)) == (2, 5)
    assert _owed(client, h)["total"] == 6


def test_one_delivery_on_two_papers_adds_up(client, h, vendor, day):
    item = _add(client, h, "1")
    _count(client, h, item, 1)
    for cost in (2, 2.5):
        _new(client, h, vendor, day(), _line(item, 6, cost), verify=True,
             came_after_count=True)
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (13, 2.5)


def test_another_size_of_case_next_time(client, h, vendor, day):
    item = _add(client, h, "1", cost=0)
    _count(client, h, item, 0)
    for back, size, cost in ((1, 12, 12), (0, 24, 30)):
        _new(client, h, vendor, day(back), _line(
            item, 1, cost, buy_unit="case", units_per_case=size),
            verify=True, came_after_count=True)
    now = _item(client, h, item)
    assert (now["case_size"], now["case_cost"], now["cost"]) == (24, 30, 1.25)
    # The older one came before the count, whatever it held.
    assert _on_hand(client, h, item) == 24


def test_sold_before_the_invoice_is_verified(client, h, vendor, day, test_store_id):
    """The driver left, the goods are on the shelf, the paper waits."""
    item = _add(client, h, "1")
    _count(client, h, item, 2)
    bill = _new(client, h, vendor, day(), _line(item, 24, 1))
    _sell(test_store_id, "1", utc_now() + timedelta(minutes=1), 5)
    assert _on_hand(client, h, item) == -3
    _put(client, h, bill, verify=True, came_after_count=True)
    assert _on_hand(client, h, item) == 21


def test_brought_back_by_a_customer_after_the_cost_went_up(
    client, h, vendor, day, test_store_id,
):
    item = _add(client, h, "1", cost=1)
    _count(client, h, item, 10)
    _new(client, h, vendor, day(), _line(item, 5, 3), verify=True, came_after_count=True)
    _sell(test_store_id, "1", utc_now() + timedelta(minutes=1), 1, amount=-200)
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (16, 3)


# ── Half a case, and what changes while a paper waits ──────


def test_half_a_case(client, h, vendor, day):
    """Papers of cash-and-carry stores sell half a box."""
    item = _add(client, h, UPC)
    _count(client, h, item, 10)
    line = _line(item, 0.5, 24, buy_unit="case", units_per_case=24)
    bill = _new(client, h, vendor, day(), line, verify=True, came_after_count=True)
    assert (bill["total"], bill["lines"][0]["quantity"]) == (12, 0.5)
    assert (_on_hand(client, h, item), _item(client, h, item)["cost"]) == (22, 1)
    # Sent back the same way, it all goes.
    _new(client, h, vendor, day(), {**line, "is_return": True}, verify=True,
         came_after_count=True)
    assert _on_hand(client, h, item) == 10


def test_a_line_remembers_that_its_box_was_scanned(client, h, vendor, day):
    """Read again it says so; by the piece there is no box."""
    item = _add(client, h, UPC)
    line = _line(item, 1, 24, buy_unit="case", units_per_case=24)
    bill = _new(client, h, vendor, day(), {**line, "boxed": True}, line,
                {**_line(item, 1, 2), "boxed": True})
    assert [row["boxed"] for row in bill["lines"]] == [True, False, False]
    # Nothing Verify vouches for: it stays verified without it.
    done = _put(client, h, bill, verify=True)
    again = [{**row, "boxed": False} for row in _as_sent(done)["lines"]]
    assert _put(client, h, done, lines=again)["verified_at"] is not None


def test_an_item_is_renamed_recoded_and_repriced_while_its_paper_waits(
    client, h, vendor, day,
):
    item = _add(client, h, UPC)
    _count(client, h, item, 10)
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.9))
    _call(client, h, "put", f"/items/{item['id']}", name="Cola Zero", price=9,
          pos_code="049000006346")
    saved = _put(client, h, bill, **_as_sent(bill), verify=True, came_after_count=True)
    assert (saved["lines"][0]["item_id"], saved["new_items"]) == (item["id"], 0)
    now = _item(client, h, item)
    assert (now["name"], now["price"], now["cost"]) == ("Cola Zero", 9, 1.9)
    assert _on_hand(client, h, item) == 15


def test_a_vendor_deleted_while_its_paper_waits(client, h, vendor, day, test_store_id):
    give_admin_boxes(test_store_id, "catalog.delete")
    bill = _new(client, h, vendor, day(), _new_line(UPC, "Cola", 2.29, quantity=5))
    _call(client, h, "delete", f"/vendors/{vendor}")
    # Its goods came and its money is owed, whoever sells next.
    assert _owed(client, h)["total"] == 5
    saved = _put(client, h, bill, **_as_sent(bill), verify=True)
    made = _item(client, h, {"id": saved["lines"][0]["item_id"]})
    assert (saved["verified_at"] is not None, made["cost"]) == (True, 1)
    assert made["vendor_id"] is None, "an item of a vendor nobody sees"
    _call(client, h, "post", "/invoices/pay", invoice_ids=[bill["id"]], paid_on=day(),
          paid_how="check", check_number="88", total=5)
    assert _owed(client, h)["total"] == 0


@pytest.mark.parametrize("at_once", [True, False])
def test_the_price_typed_on_the_paper_is_decided_whatever_it_cost_before(
    client, h, vendor, day, test_store_id, at_once,
):
    """A deleted item comes back dearer: its price was typed beside the
    new cost, so nobody is asked to look at it again."""
    item = _add(client, h, UPC, price=1.49)
    _new(client, h, vendor, day(9), _line(item, 5, 1), verify=True)
    _deleted(client, h, item)
    soda = _department(test_store_id)
    line = _new_line(UPC, "Cola", 2.49, soda, unit_cost=1.8)
    bill = _new(client, h, vendor, day(), line, verify=at_once)
    if not at_once:
        _put(client, h, bill, verify=True)
    now = _item(client, h, item)
    assert (now["price"], now["cost"], now["price_to_check"]) == (2.49, 1.8, False)
    assert _call(client, h, "get", "/price-checks")["costs_up"] == []
    # The next rise is worth a look, as ever.
    _new(client, h, vendor, day(), _line(item, 5, 2.2), verify=True)
    assert _item(client, h, item)["price_to_check"] is True


def test_a_number_is_free_again_once_its_paper_is_deleted(client, h, vendor, day):
    first = _save(client, h, vendor, day(), "A-1")
    _call(client, h, "delete", f"/invoices/{first['id']}")
    again = _save(client, h, vendor, day(), "A-1")
    assert _owed(client, h)["total"] == again["total"] == 50


def test_how_it_was_paid_is_no_part_of_verify(client, h, vendor, day):
    item = _add(client, h, UPC)
    bill = _new(client, h, vendor, day(), _line(item, 5, 1.9), status="paid",
                paid_how="check", check_number="77", paid_on=day())
    for verify in (True, False, True):
        bill = _put(client, h, bill, verify=verify)
        assert (bill["status"], bill["check_number"]) == ("paid", "77")
    # Not paid after all, it stays verified and is owed again.
    bill = _put(client, h, bill, status="open")
    assert (bill["verified_at"] is not None, bill["check_number"]) == (True, "")
    assert _owed(client, h)["total"] == 9.5
