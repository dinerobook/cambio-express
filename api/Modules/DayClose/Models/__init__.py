"""DayClose — Models.

The generalized retail day-close (P1-7, HANDOFF.md §2 — the wedge).
Where the DailyBook module is the MSB cash ledger, this module
captures how a convenience store / gas station / grocery actually
closes a day: every register (or shift) prints a Z-report, and the
operator keys its totals + the department breakdown.

* ``Department``     — the store's department catalog (Grocery,
                       Tobacco, Beer, Deli…). Shared store-wide;
                       the future price book will hang items off
                       the same rows.
* ``RegisterClose``  — one register/shift Z-report for one day:
                       gross sales, sales tax, tender breakdown
                       (cash / card / other), optional counted
                       drawer cash. One row per (store, date,
                       register, shift) — re-submitting replaces.
* ``DepartmentSale`` — one department's sales line on one
                       RegisterClose: its NET for that register and
                       day, so a paid-out department (lottery cashed)
                       is a minus line. On an imported close the lines
                       add up to ``gross_sales``; never filter them to
                       the positive ones. ``store_id`` is denormalized
                       so the retention purge can sweep by store
                       like every other per-store table.

Derived, never stored (same philosophy as the daily-book O/S):
  over_short      = cash_counted − cash_total   (None until counted)
  tender_variance = (cash + card + other) − (gross + tax)

Money is integer cents from day one (P0-3 convention) — no Float
columns in this module, ever.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Float, ForeignKey,
    Integer, String, UniqueConstraint, false, true,
)
from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Money import DollarView, to_cents, to_dollars
from api.Core.Clock import utc_now


# The types every database starts with (seeded by the migration that
# made ``retail_department_type``). The list a store picks from is that
# table, which the superadmin edits (owner, 2026-12-10: "Department
# Types … no hardcoded enums"). These keys stay meaningful in code
# only where the daily book still places a type's sales by its key
# (``StoreBook/Services/accounts.TYPE_LINES``) until the chart of
# accounts takes that over.
# key, name, group, revenue mode, allow tax, track inventory by
# default, negative sales, margin, sort order. The migrations
# ``d5f1b8c3a7e9`` and ``e4b9c7a1d3f6`` spell the same rows out (a test
# keeps them equal).
DEFAULT_DEPARTMENT_TYPES: tuple[tuple[str, str, str, str, bool, bool, bool, bool, int], ...] = (
    ("merchandise", "Merchandise", "merchandise", "full_sale", True, True, False, True, 10),
    ("fuel", "Fuel", "fuel", "full_sale", True, True, False, False, 20),
    ("lottery_sell", "Lottery sales", "lottery", "commission_only", False, False, False, False, 30),
    ("lottery_cash", "Lottery cashed", "lottery_paid", "commission_only", False, False, True, False, 40),
    ("lotto_sell", "Lotto sales", "lottery", "commission_only", False, False, False, False, 50),
    ("lotto_cash", "Lotto cashed", "lottery_paid", "commission_only", False, False, True, False, 60),
    ("money_order", "Money order", "services", "pass_through", False, False, False, False, 70),
    ("money_order_fee", "Money order fee", "fees", "full_sale", False, False, False, False, 80),
    ("money_transfer", "Money transfer", "services", "pass_through", False, False, False, False, 90),
    ("money_transfer_fee", "Money transfer fee", "fees", "full_sale", False, False, False, False, 100),
    ("check_cash_fee", "Check cashing fee", "fees", "full_sale", False, False, False, False, 110),
    ("service", "Other service", "fees", "full_sale", True, False, False, False, 120),
    ("misc", "Misc", "merchandise", "full_sale", True, False, True, False, 130),
    # The three behind "In or Out, and a commission?" (owner,
    # 2026-12-23): money taken for others that is no money order or
    # transfer (bills, gift cards), and goods sold for a commission.
    ("other_money", "Bills and other money", "services", "pass_through", False, False, False, False, 140),
    ("commission_sale", "Commission sales", "merchandise", "commission_only", True, False, False, False, 150),
    # Out, and nobody's sale: cash given for a check, a transfer paid to
    # its receiver. Without it such a payout would lower the store's sales.
    ("money_paid_out", "Money paid out for others", "services", "pass_through", False, False, True, False, 160),
)
DEPARTMENT_TYPES: tuple[str, ...] = tuple(row[0] for row in DEFAULT_DEPARTMENT_TYPES)
# The type a store-sales department gets while "We keep a commission" is
# ticked on it: its sales leave the store's own sales for a line of
# their own, and only the commission is income.
COMMISSION_TYPE = "commission_sale"
OUT_MONEY_TYPE = "money_paid_out"
# What a new department of these types starts with in its commission
# box (owner, 2026-12-23: "phele se hi 5 likha aye"), a fraction.
DEFAULT_COMMISSIONS: dict[str, float] = {"lottery_sell": 0.05, "lotto_sell": 0.05}


# How a type's sales count (owner, 2026-12-10). The Retail P&L reads it.
REVENUE_MODES: tuple[str, ...] = (
    # Every dollar sold is revenue; cost comes from inventory or the
    # department's retail margin.
    "full_sale",
    # Sales pass through; only the commission % is revenue (lottery).
    "commission_only",
    # The principal is owed to someone else; only fee departments are
    # revenue (money orders, transfers).
    "pass_through",
    # A store expense, coupon or adjustment.
    "offset_expense",
)

# Where a store's Daily book line for a type sits (``DepartmentType.
# book_side``). The two cashed lottery types pay money out.
BOOK_SIDES: tuple[str, ...] = ("in", "out")
OUT_SIDE_TYPES: frozenset[str] = frozenset({
    "lottery_cash", "lotto_cash", OUT_MONEY_TYPE,
})
# The starting types whose sales already have a place on the Daily book
# (``DepartmentType.book_line``): merchandise in the tax report's
# Taxable / Non tax split, fuel on the built-in fuel line.
TAX_SPLIT_LINE = "merchandise"
DEFAULT_BOOK_LINES: dict[str, str] = {
    "merchandise": TAX_SPLIT_LINE,
    "fuel": "fuel_amount",
}

# The groups every database starts with, once the six answers to "What is
# this department?" (owner, 2026-12-23; until then Modisoft's five
# "Depart Type" values). A store never picks one; its type comes
# from the department's name (``Services/department_guess``). The list
# itself is a table. key, name, example,
# sort order. The migration ``e4b9c7a1d3f6`` spells the same rows out (a
# test keeps the two equal).
DEFAULT_TYPE_GROUPS: tuple[tuple[str, str, str, int], ...] = (
    ("merchandise", "Store sales", "Food, drinks, tobacco, car wash", 10),
    ("fuel", "Gas", "Gas and diesel", 20),
    ("lottery", "Lottery or Lotto sold", "Scratch and Lotto tickets", 30),
    ("lottery_paid", "Lottery or Lotto prizes paid", "You paid a winner", 40),
    ("services", "Money for others", "Money orders, money transfers, bills", 50),
    ("fees", "Fees we keep", "Money order fee, check fee, ATM", 60),
)


class DepartmentTypeGroup(Base):
    """A heading for the types in the pickers (no page edits it now),
    one list for every retail store, edited by the superadmin. A type
    names its group by ``key``, which never changes once made."""

    __tablename__ = "retail_department_type_group"
    id          = Column(Integer, primary_key=True)
    key         = Column(String(20), nullable=False, unique=True)
    name        = Column(String(60), nullable=False)
    # What belongs under it, in a few words, shown on its button.
    example     = Column(String(120), nullable=False, default="", server_default="")
    sort_order  = Column(Integer, nullable=False, default=0, server_default="0")
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)


class DepartmentType(Base):
    """A kind of department and its rules, one list for every retail
    store, edited by the superadmin (owner, 2026-12-10). A department
    keeps its type's ``key``, which never changes once made."""

    __tablename__ = "retail_department_type"
    id          = Column(Integer, primary_key=True)
    key         = Column(String(30), nullable=False, unique=True)
    name        = Column(String(60), nullable=False)
    group_key   = Column(String(20), nullable=False, default="misc")
    revenue_mode = Column(String(20), nullable=False, default="full_sale")
    # The commission a COMMISSION_ONLY type earns, as a fraction
    # (0.06 = 6 %); NULL = not set. What a NEW department of the type
    # starts with (``Department.commission_rate`` is the store's own and
    # never follows it), and what a COMMISSION(<type>) formula uses.
    commission_rate = Column(Float, nullable=True)
    allow_tax   = Column(Boolean, nullable=False, default=True, server_default=true())
    default_track_inventory = Column(
        Boolean, nullable=False, default=False, server_default=false(),
    )
    allow_negative_sales = Column(
        Boolean, nullable=False, default=False, server_default=false(),
    )
    enable_margin = Column(Boolean, nullable=False, default=False, server_default=false())
    # Which Daily book column a store's line for this type sits in:
    # ``in`` (Sales, money in) or ``out`` (Tenders, money paid out; the
    # register reports such a department as a minus amount, which the
    # line subtracts). BOOK_SIDES.
    book_side   = Column(String(10), nullable=False, default="in", server_default="in")
    # Where the Daily book puts the type's sales (owner, 2026-12-15: the
    # superadmin changes everything about a type). NULL: the store's own
    # line for the type (made by a person, in ``book_side``);
    # ``TAX_SPLIT_LINE``: the register's tax report, Taxable / Non tax;
    # else a built-in line's key (``fuel_amount``).
    book_line   = Column(String(30), nullable=True)
    sort_order  = Column(Integer, nullable=False, default=0)
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)


class Department(Base):
    __tablename__ = "retail_department"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name       = Column(String(80), nullable=False)
    # Setup fields (Account → Departments). The register's department
    # number is NOT a column here: it lives in retail_pos_merchandise_map
    # (one row per number), the table the register import already reads,
    # so there is one place that says which number is which department.
    department_type = Column(
        String(30), nullable=False, default="merchandise",
        server_default="merchandise",
    )
    is_taxable = Column(Boolean, nullable=False, default=True, server_default=true())
    # The department's own sales tax rate when it is taxable, as a
    # fraction (0.0825 = 8.25 %), like ``Store.sales_tax_rate``. NULL =
    # no rate set; always NULL for a non-taxable department.
    tax_rate   = Column(Float, nullable=True)
    # The share of its sales the store keeps, as a fraction (0.05 = 5 %):
    # the Retail P&L's estimate. NULL = no commission. The store's own
    # number: a change of the type's default never reaches it.
    commission_rate = Column(Float, nullable=True)
    # A person said In or Out for it. False = the
    # Departments page asks when the name leaves a doubt.
    kind_answered = Column(Boolean, nullable=False, default=False, server_default=false())
    # Minimum buyer age (18 lottery, 21 beer / tobacco). NULL = none.
    min_age    = Column(Integer, nullable=True)
    # NACS product category code (400 general, 411 cigarettes…).
    nacs_code  = Column(String(10), nullable=False, default="", server_default="")
    # Sub-departments (P2-4): one level deep only — a parent must
    # itself be top-level, enforced in the Service. Sales lines and
    # price-book items keep pointing at whichever department they
    # reference; the hierarchy is display/grouping, not a rollup
    # rewrite.
    parent_id  = Column(
        Integer, ForeignKey("retail_department.id"), nullable=True, index=True,
    )
    sort_order = Column(Integer, nullable=False, default=0)
    # The department's own settings (owner, 2026-12-10; the register
    # holds them too, DineroBook keeps them for its books and formulas).
    # Track inventory: starts from the type's default.
    track_inventory = Column(Boolean, nullable=False, default=False, server_default=false())
    # Sales arrive as a minus (a payout): shown as a plus on its line.
    # Only where the type allows negative sales.
    is_negative_sales = Column(Boolean, nullable=False, default=False, server_default=false())
    is_ebt     = Column(Boolean, nullable=False, default=False, server_default=false())
    # Default retail margin as a fraction (0.30 = 30 %), where the
    # type has margins. NULL = not set.
    retail_margin = Column(Float, nullable=True)
    # The register's smallest and largest amount one ring may be, in
    # cents. NULL = no limit.
    min_ring_cents = Column(BigInteger, nullable=True)
    max_ring_cents = Column(BigInteger, nullable=True)
    # Age limit only at certain hours (Modisoft's "21 Time Restriction").
    age_time_restricted = Column(Boolean, nullable=False, default=False, server_default=false())
    import_to_deli = Column(Boolean, nullable=False, default=False, server_default=false())
    pos_icon   = Column(String(40), nullable=False, default="", server_default="")
    # False = deleted (owner, 2026-12-10): the row stays so the days it
    # sold on keep their numbers.
    is_active  = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "name"),)

    parent = relationship("Department", remote_side=[id])


class RegisterClose(Base):
    __tablename__ = "retail_register_close"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # An imported close sits on its register day's majority date, the
    # day the books show it on (PosImport reporting_date, 2026-12-16) —
    # not Passport's BusinessDate, which can be the day before.
    report_date    = Column(Date, nullable=False)
    # Free-form labels — "Register 1", "Front", "Morning". shift_label
    # defaults to "" (not NULL) so it participates in the unique key:
    # single-shift stores just leave it blank.
    register_label = Column(String(40), nullable=False)
    shift_label    = Column(String(40), nullable=False, default="")

    gross_sales_cents = Column(BigInteger, nullable=False, default=0)
    sales_tax_cents   = Column(BigInteger, nullable=False, default=0)
    cash_total_cents  = Column(BigInteger, nullable=False, default=0)
    card_total_cents  = Column(BigInteger, nullable=False, default=0)
    other_total_cents = Column(BigInteger, nullable=False, default=0)
    gross_sales = DollarView("gross_sales_cents")
    sales_tax   = DollarView("sales_tax_cents")
    cash_total  = DollarView("cash_total_cents")
    card_total  = DollarView("card_total_cents")
    other_total = DollarView("other_total_cents")

    # Counted drawer cash. NULL = not counted yet — DollarView would
    # coerce that to $0.00, which is a real (and very different)
    # count, so this one is a hand-written None-preserving pair.
    cash_counted_cents = Column(BigInteger, nullable=True)

    notes      = Column(String(500), nullable=False, default="")
    # Provenance: "manual" (keyed by an operator) or an import
    # source like "gilbarco" (PosImport NAXML ingest). Display
    # only — imported closes stay editable like any other.
    source     = Column(String(20), nullable=False, default="manual")
    created_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint(
            "store_id", "report_date", "register_label", "shift_label",
        ),
    )

    department_sales = relationship(
        "DepartmentSale", backref="register_close",
        cascade="all, delete-orphan",
    )

    @property
    def cash_counted(self) -> float | None:
        if self.cash_counted_cents is None:
            return None
        return to_dollars(self.cash_counted_cents)

    @cash_counted.setter
    def cash_counted(self, dollars: object) -> None:
        self.cash_counted_cents = (
            None if dollars is None else to_cents(dollars)
        )

    @property
    def over_short_cents(self) -> int | None:
        """Drawer over/short: counted − expected cash tender.
        None until the drawer is actually counted."""
        if self.cash_counted_cents is None:
            return None
        return int(self.cash_counted_cents) - int(self.cash_total_cents or 0)

    @property
    def tender_variance_cents(self) -> int:
        """Tenders vs. reported sales: (cash + card + other) −
        (gross + tax). Non-zero is normal noise (paid-outs, refunds,
        rounding) — surfaced, never blocked."""
        tender = (
            int(self.cash_total_cents or 0)
            + int(self.card_total_cents or 0)
            + int(self.other_total_cents or 0)
        )
        return tender - (
            int(self.gross_sales_cents or 0) + int(self.sales_tax_cents or 0)
        )


class DepartmentSale(Base):
    __tablename__ = "retail_department_sale"
    id                = Column(Integer, primary_key=True)
    store_id          = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    register_close_id = Column(
        Integer, ForeignKey("retail_register_close.id"), nullable=False, index=True,
    )
    department_id     = Column(
        Integer, ForeignKey("retail_department.id"), nullable=False, index=True,
    )
    amount_cents      = Column(BigInteger, nullable=False, default=0)
    amount            = DollarView("amount_cents")
    __table_args__ = (
        UniqueConstraint("register_close_id", "department_id"),
    )

    department = relationship("Department")


class HourlySale(Base):
    """Store-level net sales per clock hour of one business day
    (G-3 — the dashboard's hourly-sales chart). Fed live by the
    Gilbarco agent as each journal file arrives, and rebuilt from
    the staged originals whenever the day is (re)committed, so the
    booked history is always self-consistent. ``source`` scopes
    rows the same way RegisterClose.source does — a future POS
    integration writes its own rows without colliding."""

    __tablename__ = "retail_hourly_sale"
    id           = Column(Integer, primary_key=True)
    store_id     = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # The reporting date (see RegisterClose.report_date).
    report_date  = Column(Date, nullable=False, index=True)
    hour         = Column(Integer, nullable=False)  # 0..23
    amount_cents = Column(BigInteger, nullable=False, default=0)
    amount       = DollarView("amount_cents")
    source       = Column(String(20), nullable=False, default="gilbarco")
    __table_args__ = (
        UniqueConstraint("store_id", "report_date", "hour", "source"),
    )


__all__ = [
    "BOOK_SIDES", "COMMISSION_TYPE", "DEFAULT_COMMISSIONS", "DEFAULT_DEPARTMENT_TYPES", "DEFAULT_TYPE_GROUPS", "DEPARTMENT_TYPES",
    "DEFAULT_BOOK_LINES", "OUT_SIDE_TYPES", "TAX_SPLIT_LINE", "Department", "DepartmentSale", "DepartmentType", "DepartmentTypeGroup",
    "HourlySale", "REVENUE_MODES", "RegisterClose",
]
