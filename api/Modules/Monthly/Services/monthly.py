"""Monthly P&L service.

Computes total_income, total_expenses, and net_profit for a
MonthlyFinancial row so the SPA controller doesn't have to
duplicate the math (and the same totals power the legacy
template).
"""
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from api.Modules.Monthly.Models import MonthlyFinancial
from api.Modules.Monthly.Repositories import find_monthly_for
from api.Modules.Monthly.Services.daily_feed import (
    DAILY_EXTRA_INCOME,
    DailyFeed,
    daily_feed_for_month,
)


# Field categorisation. Same buckets as the legacy template's
# Total Income / Total Expenses headers — single source.
INCOME_FIELDS: tuple[str, ...] = (
    "taxable_sales", "non_taxable",
    "bill_payment_charge", "phone_recargas", "boost_mobile",
    "check_cashing_fees", "return_check_hold_fees",
    "rebates_commissions", "mt_commission_in_bank",
    "other_income_1", "other_income_2", "other_income_3",
    # The drawer's over/short: an over is the store's money, a short
    # (negative) takes it back. Fed from the daily book.
    "over_short",
    # ACH pulls a little off the daily book, accepted in Reconcile:
    # + when the bank took less, − when more. No stored column; read
    # live from the bank feed (Batches `ach_auto.pl_differences`).
    "ach_differences",
    # Daily-book income with no stored column (daily_feed.py).
    *DAILY_EXTRA_INCOME,
)
EXPENSE_FIELDS: tuple[str, ...] = (
    "cash_purchases", "check_purchases",
    "cash_expenses", "check_expenses", "cash_payroll",
    "check_payroll",
    "bank_charges_total", "credit_card_fees",
    "money_order_rent", "emaginenet_tech",
    "irs_payroll_tax", "texas_workforce", "other_taxes",
    "accounting_charges", "return_check_gl",
    "other_expense_1", "other_expense_2", "other_expense_3",
    "other_expense_4", "other_expense_5",
)
# Money taken out of the profit, not spent to make it: below net profit
# (owner, 2026-12-23), so taking the profit out never lowers it.
BELOW_NET_FIELDS: tuple[str, ...] = (
    "borrowed_money_return", "profit_distributed",
)

# The purchase lines inside EXPENSE_FIELDS, for roll-ups that show
# purchases as their own column (owner P&L roll-up).
PURCHASE_FIELDS: tuple[str, ...] = ("cash_purchases", "check_purchases")


@dataclass(frozen=True)
class AutoFigure:
    """What a line fills itself with this month, and from where:
    ``bank``, ``daily`` or ``returns``."""
    line: str
    amount: float
    source: str


@dataclass
class MonthlySummary:
    """Service-layer DTO. The Controller converts this into the
    Pydantic response model.

    Every figure is LIVE ("trust the ledger, never the stored
    value"): a day entered or a transaction tagged after the last
    save shows without a re-save, and the totals include it. In
    order of precedence, a line reads:

    1. ``own`` — the figure a person saved for it (``own_figures.py``);
    2. ``bank_fed`` — the bank feed's sum, for every line the bank
       is speaking for this month;
    3. ``daily.fed`` / ``daily.derived`` / ``daily.extra`` — the
       daily books (see ``daily_feed.py``);
    4. ``return_check_gl`` — the return-check workflow, when given;
    5. the stored value on ``row``.

    ``saved`` is False when no row exists yet and ``row`` is an
    unsaved placeholder that only carries zeros."""
    row: MonthlyFinancial
    total_income: float
    total_expenses: float
    bank_fed: dict[str, float] = field(default_factory=dict)
    daily: DailyFeed = field(default_factory=DailyFeed)
    return_check_gl: float | None = None
    saved: bool = True
    # The store's own categories with a figure this month
    # (`custom_categories.CustomLine`; only with `pl_transactions`).
    # Counted in their half of the P&L on top of the fixed lines.
    custom: list[Any] = field(default_factory=list)
    # Daily entries counted on another line this month (entry id →
    # that line; `entry_categories.py`). Already moved in the figures.
    entry_targets: dict[int, str] = field(default_factory=dict)
    # Line (or ``plc_<id>``) → the figure a person saved for it.
    own: dict[str, float] = field(default_factory=dict)
    # The figures of a closed month (`closing.py`): they win over all of
    # the above, and a line not in them is $0. None = an open month.
    frozen: dict[str, float] | None = None

    @property
    def net_profit(self) -> float:
        return round(self.total_income - self.total_expenses, 2)

    @property
    def total_purchases(self) -> float:
        """The purchase lines of the EXPENSE bucket (already inside
        ``total_expenses``) — for views that show them on their own."""
        return _sum_fields(self, PURCHASE_FIELDS)

    @property
    def uncounted_days(self) -> list[date]:
        """Days that add nothing to the over / short because nobody
        counted the cash. Closed days are left out, and it is empty for
        a store that counts none: it is not told so every month."""
        cash = self.daily.cash
        if "over_short" in self.own or not any(cash.figures.values()):
            return []
        return [d for d in cash.uncounted if d not in cash.idle]

    @property
    def bank_lines(self) -> list[str]:
        """Every line whose figure comes from the bank this month."""
        return sorted(set(self.bank_fed) - set(self.own))

    @property
    def daily_fed(self) -> list[str]:
        """Every line whose figure comes from the daily books this
        month (not the bank, not a person's own figure)."""
        d = self.daily
        return sorted(
            (set(d.fed) | set(d.derived) | set(d.extra))
            - set(self.bank_fed) - set(self.own)
        )

    @property
    def money_orders(self) -> tuple[int, float]:
        """How many were sold and what the companies charge for them,
        when that is what the money order fees line is made of."""
        if "money_order_fees" in self.own:
            return 0, 0.0
        return self.daily.money_order_count, self.daily.money_order_charges

    @property
    def auto_figures(self) -> list[AutoFigure]:
        """What fills a line by itself this month, whether or not a
        person's own figure counts instead. A line it comes to $0 on
        is left out: every day of the daily book says 0 for all the
        lines it has nothing for."""
        d = self.daily
        out = [AutoFigure(k, float(v), "bank") for k, v in self.bank_fed.items()]
        out += [
            AutoFigure(k, float(v), "daily")
            for source in (d.fed, d.derived, d.extra) for k, v in source.items()
            if k not in self.bank_fed
        ]
        if self.return_check_gl:
            out.append(AutoFigure(
                "return_check_gl", float(self.return_check_gl), "returns",
            ))
        out += [
            AutoFigure(c.slug, float(c.auto), "bank")
            for c in self.custom if c.auto is not None
        ]
        return [f for f in out if f.amount]

    @property
    def taken_out(self) -> float:
        """What was taken out of the profit (``BELOW_NET_FIELDS``)."""
        return _sum_fields(self, BELOW_NET_FIELDS)

    def value(self, name: str) -> float:
        """The value of a line (precedence in the class doc)."""
        if self.frozen is not None:
            return self.frozen.get(name, 0.0)
        if name in self.own:
            return float(self.own[name])
        if name in self.bank_fed:
            return float(self.bank_fed[name])
        for source in (self.daily.fed, self.daily.derived, self.daily.extra):
            if name in source:
                return float(source[name])
        if name == "return_check_gl" and self.return_check_gl is not None:
            return float(self.return_check_gl)
        # The saved column is a copy of the daily book's fees, which the
        # commission already holds (daily_feed `IN_COMMISSION_FIELDS`).
        if name in self.daily.in_commission:
            return 0.0
        return float(getattr(self.row, name, 0) or 0)


def _sum_fields(summary: MonthlySummary, fields: tuple[str, ...]) -> float:
    return round(sum(summary.value(f) for f in fields), 2)


def summarize_monthly(
    db: Session, store_id: int, year: int, month: int,
) -> MonthlySummary | None:
    """The month as every page shows it: live, or, once somebody closed
    it, the figures it was closed with (INVARIANTS "Closing a month")."""
    from api.Modules.Monthly.Services.closing import as_closed, find_close

    live = live_summary(db, store_id, year, month)
    close = find_close(db, store_id, year, month)
    return live if close is None else as_closed(close, live)


def live_summary(
    db: Session, store_id: int, year: int, month: int,
) -> MonthlySummary | None:
    """Return a live MonthlySummary for the (store, year, month).

    A month nobody has saved still has a P&L as soon as anything
    feeds it — a day in either daily book, a tagged bank row or
    return-check activity. Only a month with none of that and no
    saved row returns None. Pure read: the placeholder row for an
    unsaved month is never added to the session."""
    from api.Modules.Monthly.Services.custom_categories import (
        custom_lines_for_month,
    )
    from api.Modules.Monthly.Services.entry_categories import (
        apply_moves, entry_moves,
    )
    from api.Modules.Monthly.Services.own_figures import own_figures, with_own
    from api.Modules.Monthly.Services.write import (
        _auto_return_check_gl, bank_fed_fields,
    )

    row = find_monthly_for(db, store_id, year, month)
    daily = daily_feed_for_month(db, store_id, year, month)
    bank = bank_fed_fields(db, store_id, year, month)
    rc_gl = _auto_return_check_gl(db, store_id, year, month)
    custom = custom_lines_for_month(db, store_id, year, month)
    if row is None and daily.days == 0 and not bank and rc_gl == 0 and not custom:
        return None
    moves = entry_moves(db, store_id, year, month)
    if moves:
        custom = _with_entries(
            db, store_id, custom, apply_moves(moves, daily.derived, daily.fed, bank),
        )
    own = own_figures(db, store_id, year, month)
    custom = with_own(db, store_id, custom, own)
    summary = MonthlySummary(
        row=row if row is not None else MonthlyFinancial(
            store_id=store_id, year=year, month=month,
        ),
        total_income=0.0, total_expenses=0.0,
        bank_fed=bank, daily=daily,
        # Always the workflow's live figure, never the stored one:
        # rows saved under the old rule (paybacks counted as a gain)
        # hold a wrong value, and the column is not operator-typed.
        return_check_gl=rc_gl,
        saved=row is not None,
        custom=custom,
        entry_targets=moves.targets,
        own=own,
    )
    return add_up(summary)


def add_up(summary: MonthlySummary) -> MonthlySummary:
    """Both totals from the lines."""
    custom = summary.custom
    summary.total_income = round(
        _sum_fields(summary, INCOME_FIELDS)
        + sum(c.amount for c in custom if c.section == "income"), 2,
    )
    summary.total_expenses = round(
        _sum_fields(summary, EXPENSE_FIELDS)
        + sum(c.amount for c in custom if c.section == "expense"), 2,
    )
    return summary


def _with_entries(
    db: Session, store_id: int, custom: list[Any], extra: dict[str, float],
) -> list[Any]:
    """The month's store-category lines with the daily entries moved
    onto them added (a category with only entries gets its line)."""
    from api.Modules.Monthly.Services.custom_categories import (
        CustomLine, store_categories,
    )

    if not extra:
        return custom
    by_slug = {c.slug: c for c in custom}
    for cat in store_categories(db, store_id):
        amount = extra.get(cat.slug)
        if not amount:
            continue
        line = by_slug.get(cat.slug)
        if line is None:
            by_slug[cat.slug] = CustomLine(
                id=int(cat.id), slug=cat.slug, name=str(cat.name),
                section=str(cat.section), amount=round(amount, 2),
            )
        else:
            line.amount = round(line.amount + amount, 2)
    order = {c.slug: n for n, c in enumerate(store_categories(db, store_id))}
    return sorted(by_slug.values(), key=lambda c: order.get(c.slug, 0))
