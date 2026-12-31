"""RetailPL — a year of the statement as a file, for the tax pack."""
from __future__ import annotations

import calendar
from datetime import date

from sqlalchemy.orm import Session

from api.Core.Csv import build_csv
from api.Modules.RetailPL.Services import retail_pl
from api.Modules.RetailPL.Services.expense_categories import BUILT_IN, name_key
from api.Modules.RetailPL.Services.shapes import Line, RetailPL

# What the page calls a line of its own (a test holds them to it).
OWN_WORDS = {
    "invoices": "Vendor invoices",
    "store_use": "For store use",
    "lottery_estimate": "Lottery commission",
    "commission_estimate": "Commission on other sales",
    "fuel_card_fees": "Card fees on fuel",
}


def line_word(line: Line) -> str:
    """The line's name, as the page says it in English."""
    from api.Modules.StoreBook.Models import LINE_LABELS
    if line.key in OWN_WORDS:
        return OWN_WORDS[line.key]
    if line.key in LINE_LABELS:
        return LINE_LABELS[line.key]
    if line.key in BUILT_IN:
        return BUILT_IN[line.key][1][0]
    return line.name


def _by_name(lines: list[Line]) -> dict[str, tuple[str, int]]:
    """Each name once, as on the page: "Rent" of the Daily book, of the
    Expenses tab and of the bank is one Rent."""
    out: dict[str, tuple[str, int]] = {}
    for line in lines:
        word = line_word(line)
        said, cents = out.get(name_key(word), (word, 0))
        out[name_key(word)] = (said, cents + line.amount_cents)
    return out


def year_csv(db: Session, store_id: int, year: int) -> str:
    """One row a month, by the same reading the Retail P&L page does:
    the parts it adds up, and every name of other income and expenses in
    a column of its own."""
    months = [
        retail_pl(
            db, store_id, date(year, m, 1),
            date(year, m, calendar.monthrange(year, m)[1]),
        )
        for m in range(1, 13)
    ]
    income = [_by_name(p.other_income) for p in months]
    expenses = [_by_name(p.expenses) for p in months]
    earned = {key: said for part in income for key, (said, _) in part.items()}
    spent = {key: said for part in expenses for key, (said, _) in part.items()}

    def row(n: int, p: RetailPL) -> list[object]:
        cents = [
            p.sales_cents, p.cost_cents,
            p.fuel.sales_cents if p.fuel is not None else 0,
            p.fuel_profit_cents,
            *(income[n].get(key, ("", 0))[1] for key in earned),
            p.other_income_cents, p.gross_profit_cents,
            *(expenses[n].get(key, ("", 0))[1] for key in spent),
            p.expenses_cents, p.cash_over_short_cents, p.net_profit_cents,
        ]
        return [f"{year}-{n + 1:02d}", *(f"{c / 100:.2f}" for c in cents)]

    return build_csv(
        [
            "Month", "Store sales", "Cost of goods", "Fuel sales",
            "Fuel profit", *earned.values(), "Total other income",
            "Gross profit", *spent.values(), "Total expenses",
            "Cash over / short", "Net profit",
        ],
        (row(n, p) for n, p in enumerate(months)),
    )


__all__ = ["OWN_WORDS", "line_word", "year_csv"]
