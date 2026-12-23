"""Monthly P&L write Service.

Mirrors the legacy `/monthly/<year>/<month>` POST handler.

**What a person saves counts** (`own_figures.py`, owner 2026-12-22):
the page sends the lines the person changed in `figures`, any line of
the P&L, and that figure stands whatever fills the line by itself.

**A column a person can type holds only what a person typed**
(owner, 2026-12-22). The page reads the bank and the daily books live
(`summarize_monthly`), so their figures are never written over a typed
one: a value sent for a line they speak for this month is left out,
and what was typed before is still there when they go silent.

The daily books' own lines and the return check line are stored as
their source reads at the save.

Stored from the feeds:
  cash_purchases, check_purchases, cash_expenses, check_expenses,
  cash_payroll, check_payroll, check_cashing_fees → sums from both
  daily books over the month (`daily_feed.py` owns the map).
  return_check_gl → net P&L from the ReturnCheck workflow.

Lines the feeds may speak for instead of the person (read live,
never stored):
  sales, service fees, hold fees and rebates, when the daily books
  have a figure for them.
  bank-fed lines → `bank_charges_total` (every bank_charge slug)
  plus any column a `pl_*` bank category feeds (credit-card
  fees, money-order rent, other income…), for a month where the
  bank has tagged rows for it. `bank_pl_sums_for_month` is the
  single source of that set.

Typed fields: `EDITABLE_MONTHLY_FIELDS` and `bank_charges_total`.
"""
from sqlalchemy.orm import Session

from api.Modules.Monthly.Models import MonthlyFinancial
from api.Modules.Monthly.Services.daily_feed import daily_feed_for_month
from api.Modules.Monthly.Services.own_figures import own_figures, save_figures
from api.Core.Clock import utc_now


# Fields the operator can write directly. Auto-derived fields
# below are filtered out before setattr so a tampered POST
# can't override the truth.
EDITABLE_MONTHLY_FIELDS: tuple[str, ...] = (
    "taxable_sales", "non_taxable",
    "bill_payment_charge", "phone_recargas", "boost_mobile",
    "return_check_hold_fees", "rebates_commissions",
    "mt_commission_in_bank",
    "other_income_1", "other_income_2", "other_income_3",
    "credit_card_fees",
    "money_order_rent", "emaginenet_tech",
    "irs_payroll_tax", "texas_workforce", "other_taxes",
    "accounting_charges",
    "other_expense_1", "other_expense_2", "other_expense_3",
    "other_expense_4", "other_expense_5",
    "over_short", "borrowed_money_return", "profit_distributed",
    "cash_carry_forward",
)


# Every column that holds what a person typed.
TYPED_COLUMNS: tuple[str, ...] = (*EDITABLE_MONTHLY_FIELDS, "bank_charges_total")


def _auto_return_check_gl(
    db: Session, store_id: int, year: int, month: int,
) -> float:
    """Net Return Check (G/L) value for the monthly P&L."""
    from api.Modules.ReturnChecks.Services.rollups import monthly_pl
    return float(monthly_pl(db, store_id, year, month) or 0)


def bank_fed_fields(
    db: Session, store_id: int, year: int, month: int,
) -> dict[str, float]:
    """MonthlyFinancial column → the bank feed's sum for the month,
    for every column the bank has tagged rows for. Absent columns
    are the operator's to type. Shared by the write path (which
    leaves a typed column alone while the bank speaks for it) and the
    read path (which reports them as `bank_locked`).

    With `pl_transactions` on, a row counts in the month of its
    booking day, not the bank's posting date (INVARIANTS.md
    "Month-end")."""
    from api.Modules.BankSync.Services import bank_pl_sums_for_month
    from api.Modules.Monthly.Services.ledger import pl_transactions_enabled
    return bank_pl_sums_for_month(
        db, store_id, year, month,
        by_booking_day=pl_transactions_enabled(db, store_id),
    )


def update_monthly(
    db: Session, *,
    store_id: int, year: int, month: int,
    fields: dict[str, float], notes: str = "",
    figures: dict[str, float | None] | None = None,
    user_id: int | None = None,
) -> MonthlyFinancial:
    """Save the lines a person changed (`figures`, see
    `own_figures.save_figures`) and the plain typed fields: every one
    the bank feed and the daily books are silent on this month. The
    daily books' own lines and the return-check line are stored from
    their source.

    Auto-creates the MonthlyFinancial row when missing (matches
    the legacy POST behavior). Caller commits.
    """
    row = (
        db.query(MonthlyFinancial)
          .filter_by(store_id=store_id, year=year, month=month)
          .first()
    )
    if row is None:
        row = MonthlyFinancial(
            store_id=store_id, year=year, month=month,
        )
        db.add(row)
        db.flush()

    # 1) What speaks for each line this month, exactly as the page
    #    reads it (`summarize_monthly`): the bank, the daily books,
    #    and entries put on another line.
    from api.Modules.Monthly.Services.entry_categories import (
        apply_moves, entry_moves,
    )
    feed = daily_feed_for_month(db, store_id, year, month)
    fed = bank_fed_fields(db, store_id, year, month)
    apply_moves(entry_moves(db, store_id, year, month), feed.derived, feed.fed, fed)
    spoken = {*fed, *feed.fed, *feed.derived}
    own = own_figures(db, store_id, year, month)
    changed = dict(figures or {})

    # 2) The typed fields. One something else speaks for keeps what
    #    was typed on it: the value a page sends back is the feed's
    #    figure, and storing it lost the typed one (and counted the
    #    money twice once the bank row moved to another line).
    for field in TYPED_COLUMNS:
        value = fields.get(field)
        if value is None:
            continue
        if field in own:
            # The line shows the person's own figure, so that is what
            # this value is about.
            changed.setdefault(field, float(value))
        elif field not in spoken:
            setattr(row, field, float(value))
    save_figures(
        db, store_id, year, month, changed, row=row, user_id=user_id,
    )

    # 3) The lines stored from their source: the daily books' sums, once the
    #    month has a day in either book (a month that predates the
    #    daily book keeps what was saved on it), and the return-check
    #    workflow.
    for field, value in feed.derived.items():
        setattr(row, field, float(value))
    setattr(row, "return_check_gl", _auto_return_check_gl(
        db, store_id, year, month,
    ))

    setattr(row, "notes", notes or "")
    setattr(row, "updated_at", utc_now())
    db.flush()
    return row
