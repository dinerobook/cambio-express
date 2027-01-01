"""One bank account, two businesses (owner, 2026-12-30): the category
picked says whose P&L a bank row is on, and a store is offered only the
names of what it does.

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from tests._app import db, db_session
from tests._expenses import NAMES, Page, lines, new_shop, why
from tests._modules import clear_store_modules, set_store_modules, turn_on_retail
from tests.Modules.BankSync.test_reconcile_engine import (
    TXNS, _account, _get, _lines, _rule, _run, _txn,
)
from tests.Modules.Monthly.test_transactions_ledger import _entry

MSB, DAY_CLOSE = "module_money_services", "module_day_close"
DAILY, MONTHLY = "Daily book", "Monthly P&L"
EXPENSES, INCOME = "Retail P&L: expenses", "Retail P&L: other income"
OTHER = "Other (no daily-book impact)"
D = date(2026, 11, 10)
MONTH = "/api/v2/monthly/2026/11"


@pytest.fixture
def shop(client) -> Page:
    """Retail alone."""
    return Page(client, new_shop())


@pytest.fixture
def msb(client) -> Page:
    """Money services alone."""
    return Page(client, new_shop("msb_hybrid"))


@pytest.fixture
def both(client) -> Page:
    store_id = new_shop("msb_hybrid")
    turn_on_retail(store_id)
    return Page(client, store_id)


def _pick(page, txn_id, slug, **extra):
    return page.client.post(
        f"{TXNS}/{txn_id}/categorize", headers=page.headers,
        json={"target_kind": slug, **extra},
    )


def _bank_rows(page):
    answer = page.client.get(TXNS, headers=page.headers)
    assert answer.status_code == 200, answer.text
    return {r["id"]: r for r in answer.json()["rows"]}


def _rule_route(page, slug, words="LANDLORD"):
    return page.client.post("/api/v2/bank/rules", headers=page.headers, json={
        "enabled": True, "priority": 10, "desc_match_type": "contains",
        "desc_match_value": words, "sign_filter": "",
        "amount_min_cents": None, "amount_max_cents": None,
        "account_filter_id": None, "target_kind": slug, "auto_post": False,
        "post_date_offset_days": 0, "description": "",
        "apply_to_existing": False,
    })


def _monthly(page):
    """The Monthly P&L's statement, with an MSB day so the month reads."""
    from api.Modules.DailyBook.Models import DailyReport
    with db_session():
        if not db.session.query(DailyReport).filter_by(
            store_id=page.store_id, report_date=D,
        ).first():
            db.session.add(DailyReport(
                store_id=page.store_id, report_date=D, taxable_sales=1.0))
            db.session.commit()
    answer = page.client.get(MONTH, headers=page.headers)
    assert answer.status_code == 200, answer.text
    return answer.json()["report"]


# ── What a store is offered ──────────────────────────────────


def test_a_shop_is_offered_its_own_names(shop):
    rent = shop.name("Rent")
    account = _account(shop.store_id)
    groups = shop.bank_names()
    assert list(groups) == [EXPENSES, INCOME, OTHER]
    assert groups[EXPENSES] == {rent: "Rent", "rec_fuel": "Fuel Bought"}
    (charge,) = [s for s in groups[OTHER] if s.startswith("bank_charge")]
    assert set(groups[OTHER]) == {
        "internal_transfer", "cash_deposited", "sales_tax_paid", "ignore", charge,
    }
    # Not picked by hand either, on a row or on a rule.
    row = _txn(shop.store_id, account, -4_000, D, desc="X")
    for slug in ("cash_expense", "check_deposit", "pl_other_taxes",
                 "mt_ach_intermex", "returned_check", "returned_check_paid",
                 "held_checks_deposited"):
        assert _pick(shop, row, slug).status_code == 422, slug
        assert _rule_route(shop, slug).status_code == 422, slug
    assert _pick(shop, row, "ignore").status_code == 200


def test_a_money_services_store_is_offered_what_it_had(msb):
    from api.Modules.BankSync.Services.categories import (
        BANK_CATEGORIES_NON_POSTING,
    )
    from api.Modules.DailyBook.Services import BOOK_ONLY_KINDS, LINE_ITEM_KINDS
    groups = msb.bank_names()
    assert list(groups) == [DAILY, MONTHLY, OTHER]
    assert set(groups[DAILY]) == set(LINE_ITEM_KINDS) - set(BOOK_ONLY_KINDS)
    assert {"pl_other_taxes", "pl_credit_card_fees"} <= set(groups[MONTHLY])
    assert set(BANK_CATEGORIES_NON_POSTING) <= set(groups[OTHER])
    raw = msb.client.get("/api/v2/bank/categories", headers=msb.headers).json()
    assert [g["posts_to_daily"] for g in raw["groups"]] == [True, False, False]
    assert raw["past"] == []
    # Retail's built-in names are not picked by hand either.
    row = _txn(msb.store_id, _account(msb.store_id), -4_000, D, desc="X")
    for slug in ("rec_fuel", "rec_lottery"):
        assert _pick(msb, row, slug).status_code == 422, slug
        assert _rule_route(msb, slug).status_code == 422, slug


def test_both_businesses_are_offered_apart(both):
    rent = both.name("Rent")
    groups = both.bank_names()
    assert list(groups) == [DAILY, MONTHLY, EXPENSES, INCOME, OTHER]
    assert rent in groups[EXPENSES]
    assert not any(slug.startswith("rec_") for slug in groups[MONTHLY])
    assert "returned_check" in groups[OTHER]


# ── Which P&L it is on ───────────────────────────────────────


def test_the_name_picked_decides_the_pl(both):
    from api.Modules.Monthly.Services.custom_categories import create_category
    rent = both.name("Rent")
    account = _account(both.store_id)
    with db_session():
        permit = create_category(
            db.session, both.store_id, "State permit", "expense").slug
        db.session.commit()
    mine = _txn(both.store_id, account, -120_000, D, desc="STORE LANDLORD")
    theirs = _txn(both.store_id, account, -30_000, D, desc="STATE")
    named = _txn(both.store_id, account, -4_500, D, desc="PERMIT")
    before = _monthly(both)["total_expenses"]
    assert _pick(both, mine, rent).status_code == 200
    assert _pick(both, theirs, "pl_other_taxes").status_code == 200
    assert _pick(both, named, permit).status_code == 200

    assert lines(both.pl(), "expenses") == {("bank", "Rent"): 120_000}
    report = _monthly(both)
    assert report["other_taxes"] == 300.0
    assert report["total_expenses"] == before + 345.0
    # The Monthly P&L's list of its money names it, and does not count it.
    rows = {
        r["txn_id"]: r for r in both.client.get(
            f"{MONTH}/transactions?per_page=200", headers=both.headers,
        ).json()["rows"] if r["txn_id"]
    }
    assert rows[mine]["counted"] is False
    assert rows[mine]["status"] == "not_in_pl"
    assert rows[theirs]["counted"] is True
    # And so does the month-end tally.
    tally = both.client.get(f"{MONTH}/tally", headers=both.headers)
    assert tally.status_code == 200, tally.text


@pytest.mark.parametrize("kind", ["shop", "both"])
def test_bank_charges_are_counted_once(kind, request):
    page = request.getfixturevalue(kind)
    account = _account(page.store_id)
    (charge,) = [
        s for s, name in page.bank_names()[OTHER].items() if "Bank ••0999" in name
        or s.endswith("999")
    ]
    row = _txn(page.store_id, account, -1_500, D, desc="MONTHLY FEE")
    assert _pick(page, row, charge).status_code == 200
    retail = lines(page.pl(), "expenses")
    if kind == "shop":
        assert retail == {("bank", "bank_charges"): 1_500}
    else:
        assert retail == {}
        assert _monthly(page)["bank_charges_total"] == 15.0


def test_bank_charges_are_not_typed_at_a_store_with_both(shop):
    """They are the shared account's, on the Monthly P&L: typed here too
    they would be on both."""
    assert shop.add("bank_charges", 3_000).status_code == 201
    assert lines(shop.pl(), "expenses") == {("typed", "bank_charges"): 3_000}

    def offered():
        built_in = shop._call("get", NAMES).json()["built_in"]
        return (
            "bank_charges" in {o["slug"] for o in shop.month()["options"]},
            "bank_charges" in {b["slug"] for b in built_in},
        )

    assert offered() == (True, True)
    set_store_modules(shop.store_id, MSB, enabled=True)
    assert offered() == (False, False)
    # What was typed before is named, not counted, and still on its tab.
    pl = shop.pl()
    assert pl["expenses"] == []
    assert why(pl) == {("bank_charges", "monthly_pl"): 3_000}
    (row,) = shop.rows()
    assert row["slug"] == "bank_charges"
    assert shop.change(row, note="November").status_code == 200
    (row,) = shop.rows()
    # Not typed again, by its kind, by its name, or in another month.
    for refused in (
        shop.add("bank_charges", 4_000),
        shop.add("", 4_000, new_name=" bank  Charges"),
        shop.change(row, day="2026-12-05"),
        shop.add_name("Bank charges"),
    ):
        assert refused.status_code == 422, refused.text
    assert "Monthly P&L" in shop.add("", 4_000, new_name="Bank charges").json()["detail"]
    assert "Monthly P&L" in shop.add_name("Cargos bancarios").json()["detail"]
    rent = shop.name("Rent")
    assert "Monthly P&L" in shop.rename(rent, "Bank charges").json()["detail"]
    assert len(shop.rows()) == 1

    set_store_modules(shop.store_id, MSB, enabled=False)
    assert offered() == (True, True)
    assert lines(shop.pl(), "expenses") == {("typed", "bank_charges"): 3_000}


def test_a_name_that_is_not_the_stores_is_named_not_counted(both):
    """The server from before the deploy, still up for a moment, saves
    an amount on one of the Monthly P&L's names."""
    from api.Modules.Monthly.Services.custom_categories import create_category
    from api.Modules.RetailPL.Models import RetailPLEntry
    with db_session():
        own = create_category(db.session, both.store_id, "Tips", "income", None)
        for slug, cents in (
            (own.slug, 700), ("pl_other_taxes", 900), ("rec_999999", 100),
        ):
            db.session.add(RetailPLEntry(
                store_id=both.store_id, day=D, slug=slug, amount_cents=cents))
        db.session.commit()
        slug = own.slug
    pl = both.pl()
    assert pl["expenses"] == [] and pl["other_income"] == []
    assert pl["net_profit_cents"] == 0
    assert {(x["key"], x["reason"], x["amount_cents"]) for x in pl["left_out"]} == {
        (slug, "no_name", 700), ("pl_other_taxes", "no_name", 900),
        ("rec_999999", "no_name", 100),
    }
    said = {x["key"]: x["name"] for x in pl["left_out"]}
    assert (said[slug], said["pl_other_taxes"]) == ("Tips", "Taxes and licenses")
    # Its row on the tab says it too, and takes a name of the store's.
    rows = {r["slug"]: r for r in both.rows()}
    assert rows[slug]["name"] == "Tips"
    assert both.change(rows[slug], slug=both.name("Tips")).status_code == 200
    assert lines(both.pl(), "expenses") == {("typed", "Tips"): 700}


def test_fuel_and_lottery_from_the_bank(shop):
    from tests.Modules.RetailPL.test_retail_pl import _day
    with db_session():
        _day(shop.store_id, D, fuel_amount=100_000)
    account = _account(shop.store_id)
    fuel = _txn(shop.store_id, account, -80_000, D, desc="JOBBER")
    paid = _txn(shop.store_id, account, 5_000, D, desc="STATE LOTTERY")
    assert _pick(shop, fuel, "rec_fuel").status_code == 200
    assert _pick(shop, paid, "rec_lottery").status_code == 200
    pl = shop.pl()
    assert pl["fuel_profit_cents"] == 20_000
    assert lines(pl, "other_income") == {("bank", "lottery"): 5_000}
    assert pl["expenses"] == []


def test_another_stores_name_is_refused(client, shop):
    other = Page(client, new_shop())
    rent = other.name("Rent")
    row = _txn(shop.store_id, _account(shop.store_id), -4_000, D)
    assert _pick(shop, row, rent).status_code == 422
    assert _rule_route(shop, rent).status_code == 422
    assert _get(row) == ("", None)


# ── Rules ────────────────────────────────────────────────────


def test_a_name_deleted_while_its_rule_is_saved(shop, monkeypatch):
    """The Delete lands while the rule waits for the store: no rule is
    left putting rows on a name nobody can pick."""
    from api.Modules.BankSync import Controllers as rules
    from api.Modules.RetailPL.Services import expense_categories as names
    real = rules.lock_store

    def deleted_first(session, store_id):
        monkeypatch.setattr(rules, "lock_store", real)
        names.delete(session, store_id, int(rent[4:]))
        session.commit()

    kept = shop.name("Water")
    rule = _rule_route(shop, kept)
    assert rule.status_code == 201, rule.text
    body = rule.json()["rule"]
    for save in (
        lambda: _rule_route(shop, rent),
        lambda: shop.client.put(
            f"/api/v2/bank/rules/{body['id']}", headers=shop.headers,
            json={key: value for key, value in body.items() if key not in (
                "id", "match_count", "last_matched_at", "target_label",
            )} | {"target_kind": rent}),
    ):
        # Back again: the name added again is that one.
        rent = shop.name("Rent")
        monkeypatch.setattr(rules, "lock_store", deleted_first)
        assert save().status_code == 422


def test_a_rule_puts_rows_on_a_retail_name(shop):
    rent = shop.name("Rent")
    assert _rule_route(shop, rent).status_code == 201
    account = _account(shop.store_id)
    row = _txn(shop.store_id, account, -120_000, D, desc="LANDLORD LLC 884")
    _run(shop.store_id, fresh=[row])
    assert _get(row) == (rent, None)
    assert _bank_rows(shop)[row]["answer"] == "pl_line"
    assert lines(shop.pl(), "expenses") == {("bank", "Rent"): 120_000}
    assert _lines(shop.store_id) == 0
    # The next one like it with no rule is asked with the last answer.
    shop.client.delete(
        "/api/v2/bank/rules/"
        + str(shop.client.get("/api/v2/bank/rules", headers=shop.headers)
              .json()["rows"][0]["id"]), headers=shop.headers)
    again = _txn(shop.store_id, account, -120_000, date(2026, 12, 10),
                 desc="LANDLORD LLC 991")
    assert _bank_rows(shop)[again]["suggested_slug"] == rent


def test_a_retail_name_asks_about_a_typed_check(both):
    """The cashier typed the check on the MSB daily book, which is on the
    Monthly P&L: on the Retail P&L too it would be twice."""
    rent = both.name("Rent")
    _entry(both.store_id, D, "check_expense", 180.0, "landlord")
    row = _txn(both.store_id, _account(both.store_id), -18_000,
               date(2026, 11, 18), desc="CHECK 2001")
    asked = _pick(both, row, rent)
    assert asked.status_code == 409
    assert asked.json()["detail"]["code"] == "maybe_in_daily_book"
    assert _get(row) == ("", None)
    # A rule does not put it there either.
    assert _rule_route(both, rent, "CHECK 2001").status_code == 201
    _run(both.store_id, fresh=[row])
    assert _get(row)[0] != rent
    # "It is different money" is an answer.
    assert _pick(both, row, rent, force=True).status_code == 200
    assert lines(both.pl(), "expenses") == {("bank", "Rent"): 18_000}


# ── Money services switched off ──────────────────────────────


def test_rows_left_on_a_money_services_name(both):
    account = _account(both.store_id)
    row = _txn(both.store_id, account, -30_000, D, slug="pl_other_taxes")
    income = _txn(both.store_id, account, 9_000, D, slug="pl_rebates_commissions")
    assert row and income
    on = _monthly(both)
    assert why(both.pl()) == {}

    set_store_modules(both.store_id, MSB, enabled=False)
    pl = both.pl()
    assert pl["expenses"] == [] and pl["other_income"] == []
    assert {(x["key"], x["reason"], x["amount_cents"]) for x in pl["left_out"]} == {
        ("pl_other_taxes", "money_services", 30_000),
        ("pl_rebates_commissions", "money_services", 9_000),
    }
    # The row still says what it is on, and no picker offers it.
    raw = both.client.get("/api/v2/bank/categories", headers=both.headers).json()
    assert {p["slug"] for p in raw["past"]} == {
        "pl_other_taxes", "pl_rebates_commissions"}
    assert all(p["label"] and not p["label"].startswith("pl_") for p in raw["past"])
    # One of the store's names puts it on the Retail P&L.
    taxes = both.name("Taxes")
    assert _pick(both, row, taxes).status_code == 200
    assert lines(both.pl(), "expenses") == {("bank", "Taxes"): 30_000}
    assert _pick(both, row, "pl_other_taxes").status_code == 422

    set_store_modules(both.store_id, MSB, enabled=True)
    assert _pick(both, row, "pl_other_taxes").status_code == 200
    assert why(both.pl()) == {}
    again = _monthly(both)
    for key in ("total_income", "total_expenses", "net_profit", "other_taxes"):
        assert again[key] == on[key], key


@pytest.mark.parametrize("desc", [
    "RETURNED ITEM CHARGEBACK", "DEPOSITED ITEM RETURNED",
])
def test_no_returned_check_question(shop, desc):
    account = _account(shop.store_id)
    row = _txn(shop.store_id, account, -12_000, D, desc=desc)
    _run(shop.store_id, fresh=[row])
    said = _bank_rows(shop)[row]
    assert (said["answer"], said["review_reason"]) == ("to_review", "no_rule")
    bad = shop.name("Bad Checks")
    assert _pick(shop, row, bad).status_code == 200
    assert lines(shop.pl(), "expenses") == {("bank", "Bad Checks"): 12_000}
    # At a store with money services the same row is asked about.
    set_store_modules(shop.store_id, MSB, enabled=True)
    other = _txn(shop.store_id, account, -13_000, D, desc=desc)
    assert _bank_rows(shop)[other]["review_reason"] == "returned_check"


@pytest.mark.parametrize("target, booked", [
    ("cash_expense", True), ("pl_other_taxes", False), ("mt_ach_maxi", False),
])
def test_money_services_rules_wait(both, target, booked):
    _rule(both.store_id, "OFFICE", target, auto_post=booked)
    account = _account(both.store_id)
    set_store_modules(both.store_id, MSB, enabled=False)
    row = _txn(both.store_id, account, -4_000, D, desc="OFFICE SUPPLY")
    _run(both.store_id, fresh=[row])
    assert _get(row) == ("", None) and _lines(both.store_id) == 0
    # Asked for on the rules page, it waits as well.
    rule = both.client.get(
        "/api/v2/bank/rules", headers=both.headers).json()["rows"][0]
    applied = both.client.post(
        f"/api/v2/bank/rules/{rule['id']}/apply", headers=both.headers)
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"]["tagged"] == 0
    assert _get(row) == ("", None)
    # It is still there, by its name.
    assert rule["target_kind"] == target

    set_store_modules(both.store_id, MSB, enabled=True)
    _run(both.store_id, fresh=[row])
    slug, line = _get(row)
    assert slug == target and (line is not None) == booked


def test_a_retail_rule_waits_for_the_daily_book(both):
    rent = both.name("Rent")
    _rule(both.store_id, "LANDLORD", rent)
    set_store_modules(both.store_id, DAY_CLOSE, enabled=False)
    row = _txn(both.store_id, _account(both.store_id), -4_000, D, desc="LANDLORD")
    _run(both.store_id, fresh=[row])
    assert _get(row) == ("", None)
    set_store_modules(both.store_id, DAY_CLOSE, enabled=True)
    _run(both.store_id, fresh=[row])
    assert _get(row) == (rent, None)


def test_the_closed_msb_book_is_not_asked(both):
    """A check typed while money services were on; then they are off."""
    rent = both.name("Rent")
    _entry(both.store_id, D, "check_expense", 180.0, "landlord")
    set_store_modules(both.store_id, MSB, enabled=False)
    row = _txn(both.store_id, _account(both.store_id), -18_000,
               date(2026, 11, 12), desc="CHECK 2001")
    _run(both.store_id, fresh=[row])
    said = _bank_rows(both)[row]
    assert (said["answer"], said["review_reason"]) == ("to_review", "no_rule")
    assert _pick(both, row, rent).status_code == 200
    assert lines(both.pl(), "expenses") == {("bank", "Rent"): 18_000}
    # On again, the check is the row's: it is found, never booked twice.
    set_store_modules(both.store_id, MSB, enabled=True)
    assert _lines(both.store_id) == 1


# ── Off, on, off ─────────────────────────────────────────────


def _everything(page):
    """What a person sees of both businesses."""
    pages = {}
    for name, url in {
        "monthly": MONTH,
        "msb day": f"/api/v2/daily/{page.store_id}/2026-11-10",
        "categories": "/api/v2/monthly/categories/custom",
        "pl": "/api/v2/retail-pl?from=2026-11-01&to=2026-11-30",
        "tab": "/api/v2/expenses?month=2026-11",
        "names": "/api/v2/expenses/categories",
        "picker": "/api/v2/bank/categories",
        "day": "/api/v2/storebook/2026-11-10",
    }.items():
        answer = page.client.get(url, headers=page.headers)
        pages[name] = (answer.status_code, answer.json())
    return pages


def test_off_on_off_loses_nothing(both):
    rent = both.name("Rent")
    both.add(rent, 90_000)
    account = _account(both.store_id)
    _txn(both.store_id, account, -30_000, D, slug="pl_other_taxes")
    _txn(both.store_id, account, -7_000, D, slug=rent)
    _entry(both.store_id, D, "check_expense", 180.0, "landlord")
    _monthly(both)
    before = _everything(both)
    assert all(code == 200 for code, _said in before.values()), {
        k: v[0] for k, v in before.items()}
    for _ in range(2):
        for module in (MSB, DAY_CLOSE):
            set_store_modules(both.store_id, module, enabled=False)
            assert _everything(both) != before
            set_store_modules(both.store_id, module, enabled=True)
            assert _everything(both) == before


def test_the_retail_module_off_closes_expenses(both):
    from tests.conftest import make_employee_client
    rent = both.name("Rent")
    both.may_delete().add(rent)
    (row,) = both.rows()
    boxes = {
        "expenses": dict.fromkeys(("create", "read", "update", "delete"), True),
        "expense_categories": dict.fromkeys(("read", "update", "delete"), True),
        "retail_pl": dict.fromkeys(("read", "update"), True),
        "bank_sync": dict.fromkeys(("read", "update"), True),
    }
    c, token = make_employee_client(both.store_id, permissions=boxes)
    person = Page(c, both.store_id, token)
    set_store_modules(both.store_id, DAY_CLOSE, enabled=False)
    for page in (both, person):
        for method, url, body in (
            ("get", "/api/v2/expenses?month=2026-11", None),
            ("post", "/api/v2/expenses", {
                "section": "expense", "day": "2026-11-05", "slug": rent,
                "amount_cents": 100, "paid_by": "check"}),
            ("put", f"/api/v2/expenses/{row['id']}", {
                "section": "expense", "day": "2026-11-05", "slug": rent,
                "amount_cents": 100, "paid_by": "check", "version": row["version"]}),
            ("delete", f"/api/v2/expenses/{row['id']}", None),
            ("get", "/api/v2/expenses/categories", None),
            ("post", "/api/v2/expenses/categories",
             {"name": "Water", "section": "expense"}),
            ("put", f"/api/v2/expenses/categories/{rent[4:]}", {"name": "Water"}),
            ("delete", f"/api/v2/expenses/categories/{rent[4:]}", None),
            ("get", "/api/v2/expenses/starting-categories", None),
            ("post", "/api/v2/expenses/starting-categories", {"names": []}),
            ("get", "/api/v2/retail-pl?from=2026-11-01&to=2026-11-30", None),
        ):
            kw = {"json": body} if body is not None else {}
            answer = getattr(page.client, method)(url, headers=page.headers, **kw)
            assert answer.status_code in (403, 404), (method, url, answer.text)
        assert EXPENSES not in page.bank_names()
    set_store_modules(both.store_id, DAY_CLOSE, enabled=True)
    assert both.rows() == [row]
    assert both.bank_names()[EXPENSES][rent] == "Rent"
    assert person.rows() == [row]


# ── The old "Check cashing & returned checks" switch ─────────


def _flag(store_id, key):
    from api.Modules.Billing.Services.feature_flags import store_feature_enabled
    from api.Modules.Tenancy.Models import Store
    with db_session():
        return store_feature_enabled(
            db.session, db.session.get(Store, store_id), key)


@pytest.mark.parametrize("stored", [None, True, False])
def test_returned_checks_follow_money_services(client, stored):
    from api.Modules.Notifications.Services.bell.sources import return_checks
    assert "module_check_cashing" not in open(
        return_checks.__file__, encoding="utf-8").read()
    for business, on in (("cstore", False), ("msb_hybrid", True)):
        page = Page(client, new_shop(business))
        if stored is not None:
            set_store_modules(page.store_id, "module_check_cashing", enabled=stored)
        assert ("returned_check" in page.bank_names()[OTHER]) is on
        assert _flag(page.store_id, MSB) is on
        clear_store_modules(page.store_id)


def test_an_open_page_still_gets_the_old_switch(client):
    """A page loaded before the deploy asks for the old key; it would
    hide Returned checks at a money services store without it."""
    for business, on in (("msb_hybrid", True), ("cstore", False)):
        page = Page(client, new_shop(business))
        said = page.client.get(
            "/api/v2/auth/session-status", headers=page.headers).json()
        assert ("module_check_cashing" in said["features"]) is on, business


# ── A report that names what is on the bank ──────────────────


def test_the_bank_reports_say_the_name(shop):
    from api.Modules.Reports.Services.bank_rule_audit import bank_rule_audit
    from api.Modules.Reports.Services.bank_txn_breakdown import (
        bank_txn_breakdown,
    )
    rent = shop.name("Rent")
    assert _rule_route(shop, rent).status_code == 201
    row = _txn(shop.store_id, _account(shop.store_id), -4_000, D, desc="LANDLORD")
    _run(shop.store_id, fresh=[row])
    with db_session():
        rows, _totals = bank_txn_breakdown(
            db.session, [shop.store_id], datetime(2026, 11, 1), datetime(2026, 11, 30))
        assert [r["label"] for r in rows] == ["Rent"]
        rows, _totals = bank_rule_audit(
            db.session, [shop.store_id], datetime(2026, 11, 1), datetime(2026, 11, 30))
        assert [r["target"] for r in rows] == ["Rent"]
