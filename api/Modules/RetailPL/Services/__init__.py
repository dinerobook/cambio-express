"""RetailPL — Services: a store's retail profit and loss for any dates.

Worked out from the books on every read; no total is stored. The order
is the one a c-store owner knows (the back office read on 2026-12-22)::

    store sales − cost of goods                    = store profit
    fuel sales − cost of the fuel ± tank over / short = fuel profit
    + other income (lottery commission, rebates)
    = gross profit
    − expenses ± cash over / short
    = net profit

**Every figure is dated and rounded by its day**, so two halves of a
month always add up to the month, and a past day never changes because
another day did.

**Reconciling is optional** (owner, 2026-12-22): with no bank, no cash
count and no tank sticks the statement is still whole, because
everything it needs can be typed on it (``entries.py``), and nothing
uncounted ever reads as a loss. A figure that fills itself is never
locked: a person changes it and theirs counts (``figures.py``).

Where each figure comes from, and why it is never counted twice: this
module's ``CLAUDE.md``.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from api.Modules.Fuel.Services.cost import FuelCosts, fuel_costs
from api.Modules.RetailPL.Services.book import (
    add_book, commission_plan, days_with_sales, line_months, modules_on,
    pass_through_in_sales, register_days,
)
from api.Modules.RetailPL.Services.commission import (
    LOTTERY_ESTIMATE, Pair, add_estimates, named, pairs_in,
)
from api.Modules.RetailPL.Services.figures import apply_figures
from api.Modules.RetailPL.Services.fuel import add_card_fees, add_fuel
from api.Modules.RetailPL.Services.invoices import add_invoices
from api.Modules.RetailPL.Services.money import (
    LOTTERY, Month, add_money, held_elsewhere, paid_months, read_money,
    rows_without_category, whole_months,
)
from api.Modules.RetailPL.Services.shapes import RetailPL, RetailPLError
from api.Modules.StoreBook.Services.cash_purchases import cash_days

MAX_DAYS = 366


def retail_pl(db: Session, store_id: int, start: date, end: date) -> RetailPL:
    """The store's retail profit and loss: what the books say, with the
    figures a person changed over them. A pure read."""
    # The tanks are rolled from the store's first day: once a read.
    costs = _fuel_costs(db, store_id, *whole_months(start, end))
    out = automatic_pl(db, store_id, start, end, costs=costs)
    apply_figures(
        db, store_id, out, lambda a, b: automatic_pl(
            db, store_id, a, b, costs=costs, lines_only=True,
        ),
    )
    out.checks.no_goods_cost = out.sales_cents > 0 and not out.cost
    return out


def _fuel_costs(
    db: Session, store_id: int, start: date, end: date,
) -> FuelCosts:
    from api.Modules.Fuel.Services import fuel_enabled
    if not fuel_enabled(db, store_id):
        return FuelCosts()
    return fuel_costs(db, store_id, start, end)


def automatic_pl(
    db: Session, store_id: int, start: date, end: date, *,
    costs: FuelCosts | None = None, lines_only: bool = False,
) -> RetailPL:
    """The statement before anybody changed a figure on it. ``costs``
    saves working out the fuel's again; ``lines_only`` leaves out the
    over / short and the checks."""
    from api.Modules.StoreBook.Services.formulas import (
        build_chart, store_accounts,
    )
    out = RetailPL(d_from=start, d_to=end, days=(end - start).days + 1)
    chart = build_chart(store_accounts(db, store_id), strict=False)
    plan, sold_for_commission, own = commission_plan(db, store_id, chart)
    cash = cash_days(db, store_id, start, end)
    fuel_sales, held_by_day = add_book(
        db, store_id, out, plan, chart, cash, counting=not lines_only,
    )
    add_invoices(db, store_id, out, cash)
    # A store that also runs money services keeps its bank expenses on
    # the Monthly P&L, so one rent is never on two statements (owner).
    with_bank = "module_money_services" not in modules_on(db, store_id)
    money = read_money(db, store_id, start, end, with_bank=with_bank)
    # The months a Daily book line of the store's own holds a commission:
    # the lottery's (``plan.commission``) stands over typed and bank
    # money too.
    asked = {LOTTERY: plan.commission, **{key: {key} for key in own}}
    if not (
        sold_for_commission or LOTTERY in money.typed or LOTTERY in money.bank
    ):
        asked = {key: set() for key in asked}
    months = line_months(
        db, store_id, chart, asked, *whole_months(start, end),
    )
    held = held_elsewhere(db, store_id, line_months=months[LOTTERY])
    bought = add_money(out, money, held)
    real: dict[Pair, set[Month]] = {}

    def replaces(pairs: set[Pair], when: set[Month]) -> None:
        for pair in pairs if when else ():
            real[pair] = real.get(pair, set()) | when

    for line, pairs in own.items():
        replaces(pairs, months[line])
    # Money typed on the page or paid by the bank, by its name.
    for slug in {*money.typed, *money.bank}:
        cat = money.names.get(slug)
        replaces(
            pairs_in(sold_for_commission, LOTTERY_ESTIMATE) if slug == LOTTERY
            else named(cat.name, sold_for_commission)
            if cat is not None and cat.income else set(),
            paid_months(money, held, slug),
        )
    add_estimates(
        db, store_id, out, sold_for_commission, held_by_day, real,
    )
    if costs is None:
        costs = _fuel_costs(db, store_id, start, end)
    add_fuel(out, fuel_sales, bought, held.fuel_months, costs)
    add_card_fees(db, store_id, out)
    if lines_only:
        return out
    c = out.checks
    c.bank_on_monthly = not with_bank
    if with_bank:
        c.bank_rows_without_category = rows_without_category(
            db, store_id, start, end,
        )
    c.pass_through_in_sales = pass_through_in_sales(db, store_id, chart, plan)
    c.register_days_not_in_book = sorted(
        register_days(db, store_id, start, end)
        - days_with_sales(db, store_id, start, end),
    )
    # A day that is not on the Daily book yet is named once, above.
    c.fuel_days_differ = [
        d for d in c.fuel_days_differ
        if d.day not in c.register_days_not_in_book
    ]
    return out


__all__ = [
    "MAX_DAYS", "RetailPL", "RetailPLError", "automatic_pl", "retail_pl",
]
