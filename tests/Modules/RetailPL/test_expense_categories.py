"""Retail's own names for expenses and other income (owner, 2026-12-30):
Add, Edit and Delete, and no Archive ("archive ka button q ha? remove
aur add hona chiya na").

Each test is a row of ``api/Modules/RetailPL/SCENARIOS.md``."""
from __future__ import annotations

import pytest

from api.Modules.RetailPL.Models import RetailExpenseCategory
from api.Modules.RetailPL.Services import expense_categories as names
from tests._app import db, db_session
from tests._expenses import STARTING, Page, lines, new_shop
from tests.Modules.RetailPL.test_retail_pl import _bank, _change

EXPENSES, INCOME = "Retail P&L: expenses", "Retail P&L: other income"


@pytest.fixture
def shop(client) -> Page:
    return Page(client, new_shop())


def _rule(page, target, words="LANDLORD"):
    """A bank rule as the Bank & rules page saves one."""
    return page.client.post("/api/v2/bank/rules", headers=page.headers, json={
        "enabled": True, "priority": 10, "desc_match_type": "contains",
        "desc_match_value": words, "sign_filter": "",
        "amount_min_cents": None, "amount_max_cents": None,
        "account_filter_id": None, "target_kind": target, "auto_post": False,
        "post_date_offset_days": 0, "description": "",
        "apply_to_existing": False,
    })


def _listed(page):
    return [(n["name"], n["section"]) for n in page.names()]


# ── A store starts with none ─────────────────────────────────


@pytest.mark.parametrize("business", ["cstore", "gas_station", "grocery"])
def test_a_new_store_has_no_names(client, business):
    page = Page(client, new_shop(business))
    answer = page.client.get(
        "/api/v2/expenses/categories", headers=page.headers).json()
    assert answer["rows"] == []
    kinds = {k: half for k, (half, _words) in names.BUILT_IN.items()}
    assert {b["slug"]: b["section"] for b in answer["built_in"]} == kinds
    # An expense can be one of them from the first day.
    assert {o["slug"]: o["section"] for o in page.month()["options"]} == kinds


# ── Add ──────────────────────────────────────────────────────


def test_a_new_name_is_in_every_picker(shop):
    rent = shop.name("Rent")
    atm = shop.name("ATM Commission", "income")
    options = {o["slug"]: (o["name"], o["section"]) for o in shop.month()["options"]}
    assert options[rent] == ("Rent", "expense")
    assert options[atm] == ("ATM Commission", "income")
    bank = shop.bank_names()
    assert bank[EXPENSES] == {rent: "Rent", "rec_fuel": "Fuel Bought"}
    assert bank[INCOME] == {
        atm: "ATM Commission", "rec_lottery": "Lottery Commission",
    }


@pytest.mark.parametrize("name, section", [
    ("rent", "expense"), ("  RENT ", "expense"), ("Rent", "income"),
])
def test_never_two_of_one_name(shop, name, section):
    shop.name("Rent")
    refused = shop.add_name(name, section)
    assert refused.status_code == 422
    assert refused.json()["detail"] == "“Rent” is already in Expenses."
    other = shop.name("Water")
    assert shop.rename(other, name).status_code == 422
    assert _listed(shop) == [("Rent", "expense"), ("Water", "expense")]


@pytest.mark.parametrize("name, section", [
    ("Fuel Bought", "expense"), ("fuel purchases", "expense"),
    ("Goods Bought For The Store", "expense"), ("Bank Charges", "expense"),
    ("Cargos bancarios", "expense"), ("Lottery Commission", "income"),
    ("Comisión de lotería", "income"), ("Scratch off commissions", "income"),
    # In the other half it would read as that kind all the same.
    ("Fuel Bought", "income"),
])
def test_a_built_in_kind_is_not_made_twice(shop, name, section):
    refused = shop.add_name(name, section)
    assert refused.status_code == 422
    assert "is always in the list" in refused.json()["detail"]
    other = shop.name("Something", section)
    assert shop.rename(other, name).status_code == 422
    assert _listed(shop) == [("Something", section)]


@pytest.mark.parametrize("name", ["", "   ", "\t\n", "x" * 61])
def test_a_name_must_be_a_name(shop, name):
    assert shop.add_name(name).status_code == 422
    rent = shop.name("Rent")
    assert shop.rename(rent, name).status_code == 422
    assert _listed(shop) == [("Rent", "expense")]
    assert shop.add_name("x" * 60).status_code == 201


def test_a_built_in_name_is_the_pages_own_word():
    """The words here and on the page are one: the server refuses what
    the page shows as built in, in both languages."""
    import re
    from pathlib import Path
    i18n = Path(__file__).resolve().parents[3] / "frontend/src/i18n"
    keys = {kind: f"exp.kind.{kind}" for kind in names.BUILT_IN}
    for lang, at in (("en", 0), ("es", 1)):
        words = (i18n / f"{lang}.ts").read_text(encoding="utf-8")
        for kind, key in keys.items():
            said = re.search(rf'"{re.escape(key)}": "([^"]+)"', words)
            assert said and said[1] == names.BUILT_IN[kind][1][at], (lang, kind)


# ── Edit ─────────────────────────────────────────────────────


def test_a_renamed_one_keeps_its_money(shop):
    rent = shop.name("Rent")
    shop.add(rent, 100_000)
    with db_session():
        _bank(shop.store_id, rent, -30_000)
        _change(shop.store_id, rent, 35_000)
    before = shop.pl()
    assert shop.rename(rent, "  Store   rent ").status_code == 200
    after = shop.pl()
    assert lines(after, "expenses") == {
        ("typed", "Store Rent"): 100_000, ("bank", "Store Rent"): 35_000,
    }
    assert after["net_profit_cents"] == before["net_profit_cents"]
    assert shop.rows()[0]["name"] == "Store Rent"
    assert shop.bank_names()[EXPENSES][rent] == "Store Rent"
    assert shop.names()[0]["used"] == 2


def test_another_stores_name_is_not_there(client, shop):
    theirs = Page(client, new_shop()).may_delete()
    rent = theirs.name("Rent")
    shop.may_delete()
    assert shop.rename(rent, "Mine").status_code == 404
    assert shop.delete_name(rent).status_code == 404
    assert _listed(theirs) == [("Rent", "expense")]
    assert _listed(shop) == []


def test_its_own_name_in_other_capitals(shop):
    rent = shop.name("Rent")
    assert shop.rename(rent, "RENT").status_code == 200
    assert _listed(shop) == [("RENT", "expense")]


# ── Delete ───────────────────────────────────────────────────


def test_a_deleted_name_leaves_the_pickers(shop):
    rent = shop.name("Rent")
    shop.add(rent, 100_000)
    with db_session():
        row = _bank(shop.store_id, rent, -30_000)
        plain = _bank(shop.store_id, "", -5_000)
        row_id, plain_id = row.id, plain.id
    assert shop.delete_name(rent).status_code == 403
    assert shop.may_delete().delete_name(rent).status_code == 200

    assert shop.names() == []
    assert rent not in {o["slug"] for o in shop.month()["options"]}
    assert rent not in shop.bank_names()[EXPENSES]
    # Not for a row or a new rule any more.
    assert shop.client.post(
        f"/api/v2/bank/transactions/{plain_id}/categorize",
        headers=shop.headers, json={"target_kind": rent},
    ).status_code == 422
    assert _rule(shop, rent).status_code == 422
    # What is on it keeps it, by its name.
    assert lines(shop.pl(), "expenses") == {
        ("typed", "Rent"): 100_000, ("bank", "Rent"): 30_000,
    }
    past = shop.client.get(
        "/api/v2/bank/categories", headers=shop.headers).json()["past"]
    assert past == [{"slug": rent, "label": "Rent"}]
    with db_session():
        from api.Modules.BankSync.Models import BankTransaction
        assert db.session.get(BankTransaction, row_id).category_slug == rent


def test_a_name_a_rule_uses_stays(shop):
    rent = shop.name("Rent")
    made = _rule(shop, rent)
    assert made.status_code == 201, made.text
    refused = shop.may_delete().delete_name(rent)
    assert refused.status_code == 422
    assert "Change that rule first" in refused.json()["detail"]
    rule = made.json()["rule"]["id"]
    assert shop.client.delete(
        f"/api/v2/bank/rules/{rule}", headers=shop.headers).status_code == 204
    assert shop.delete_name(rent).status_code == 200


def test_the_same_name_again_is_the_old_one(shop):
    rent = shop.name("Rent")
    shop.add(rent, 100_000)
    shop.may_delete().delete_name(rent)
    assert shop.name("RENT") == rent
    assert lines(shop.pl(), "expenses") == {("typed", "Rent"): 100_000}
    with db_session():
        assert db.session.query(RetailExpenseCategory).filter_by(
            store_id=shop.store_id).count() == 1
    # In the other list it is another name: its past stays an expense.
    shop.delete_name(rent)
    assert shop.name("Rent", "income") != rent
    assert lines(shop.pl(), "expenses") == {("typed", "Rent"): 100_000}


def test_a_rename_to_a_deleted_name(shop):
    gone, light = shop.name("Rent"), shop.name("Light")
    shop.add(gone, 100_000)
    shop.add(light, 7_000)
    shop.may_delete().delete_name(gone)
    assert shop.rename(light, "Rent").status_code == 200
    assert _listed(shop) == [("Rent", "expense")]
    assert sorted(
        (x["key"] == gone, x["amount_cents"]) for x in shop.pl()["expenses"]
    ) == [(False, 7_000), (True, 100_000)]


def test_two_people_add_one_name(shop, monkeypatch):
    """The other person's save lands while this one waits for its turn:
    the names are read after that, never before."""
    real = names.lock_store

    def other_first(session, store_id):
        monkeypatch.setattr(names, "lock_store", real)
        session.add(RetailExpenseCategory(
            store_id=store_id, name="Rent", section="expense"))
        session.flush()

    with db_session():
        monkeypatch.setattr(names, "lock_store", other_first)
        with pytest.raises(names.RetailPLError, match="already in Expenses"):
            names.add_name(
                db.session, shop.store_id, "rent", "expense", user_id=None)
        db.session.commit()
    assert _listed(shop) == [("Rent", "expense")]


# ── The superadmin's starting names ──────────────────────────


@pytest.fixture
def templates():
    from api.Modules.Monthly.Models import CategoryTemplate
    with db_session():
        db.session.query(CategoryTemplate).delete()
        db.session.add_all([
            CategoryTemplate(
                business_type=kind, section=section, name=name, parent=parent,
                position=n,
            )
            for n, (kind, section, name, parent) in enumerate([
                ("cstore", "expense", "Rent", ""),
                ("cstore", "expense", "Utilities", ""),
                ("cstore", "expense", "Electricity", "Utilities"),
                # A picked name starts with capitals, whatever this says.
                ("cstore", "expense", "water bill", "Utilities"),
                ("cstore", "expense", "Fuel Purchases", ""),
                ("cstore", "income", "Lottery Commission", ""),
                ("cstore", "income", "ATM Commission", ""),
                ("gas_station", "expense", "Pump Repairs", ""),
                ("msb", "expense", "Wire Fees", ""),
            ])
        ])
        db.session.commit()


def _starting(page):
    answer = page.client.get(STARTING, headers=page.headers)
    assert answer.status_code == 200, answer.text
    return [(r["name"], r["section"], r["have"]) for r in answer.json()["rows"]]


def _tick(page, *picked):
    return page.client.post(
        STARTING, headers=page.headers, json={"names": list(picked)})


def test_the_starting_names_are_the_shops_own(client, templates):
    shop = Page(client, new_shop())
    shop.name("rent")
    # Flat: a heading is left out, and so is what is built in.
    assert _starting(shop) == [
        ("Rent", "expense", True), ("Electricity", "expense", False),
        ("Water Bill", "expense", False), ("ATM Commission", "income", False),
    ]
    assert _starting(Page(client, new_shop("gas_station"))) == [
        ("Pump Repairs", "expense", False),
    ]
    assert _starting(Page(client, new_shop("grocery"))) == []
    # Money services with Retail beside it: a convenience store's list.
    from tests._modules import turn_on_retail
    both = new_shop("msb_hybrid")
    turn_on_retail(both)
    assert [n for n, _s, _h in _starting(Page(client, both))] == [
        "Rent", "Electricity", "Water Bill", "ATM Commission",
    ]
    assert _tick(shop, "Water Bill", "ATM Commission").json() == {"added": 2}
    assert _listed(shop) == [
        ("Rent", "expense"), ("Water Bill", "expense"),
        ("ATM Commission", "income"),
    ]
    assert _tick(shop, "Wire Fees").status_code == 422


def test_the_starting_names_twice(shop, templates):
    assert _tick(shop, "Rent", "Water Bill").json() == {"added": 2}
    assert _tick(shop, "Rent", "Water Bill").json() == {"added": 0}
    assert _tick(shop).json() == {"added": 0}
    assert len(shop.names()) == 2


def test_a_deleted_starting_name_comes_back_with_its_past(shop, templates):
    _tick(shop, "Rent")
    rent = shop.names()[0]["slug"]
    shop.add(rent, 90_000)
    shop.may_delete().delete_name(rent)
    assert _tick(shop, "Rent").json() == {"added": 1}
    assert shop.names()[0]["slug"] == rent


def test_every_change_is_in_the_audit_log(shop):
    from api.Modules.Audit.Models import OperatorAuditLog
    rent = shop.name("Rent")
    shop.rename(rent, "Rent")               # the same: nothing to say
    shop.rename(rent, "Store Rent")
    shop.may_delete().delete_name(rent)
    with db_session():
        assert [
            (a.action, a.summary) for a in db.session.query(OperatorAuditLog)
            .filter_by(store_id=shop.store_id, target_type="expense_category")
            .order_by(OperatorAuditLog.id)
        ] == [
            ("expense_category_create", "Added to Expenses: Rent"),
            ("expense_category_update", "Renamed: Rent → Store Rent"),
            ("expense_category_delete", "Deleted from Expenses: Store Rent"),
        ]
