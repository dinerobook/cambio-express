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
# made ``retail_department_type``). No page edits that table
# (owner, 2026-12-23): a change is a migration. These keys stay meaningful in code
# only where the daily book still places a type's sales by its key
# (``StoreBook/Services/accounts.TYPE_LINES``) until the chart of
# accounts takes that over.
# key, name, group, revenue mode, allow tax, track inventory by
# default, negative sales, margin, sort order. The migrations
# ``d5f1b8c3a7e9``, ``e4b9c7a1d3f6`` and ``b6e3a9d1c7f4`` spell the same
# rows out (a test keeps them equal).
DEFAULT_DEPARTMENT_TYPES: tuple[tuple[str, str, str, str, bool, bool, bool, bool, int], ...] = (
    ("merchandise", "Merchandise", "merchandise", "full_sale", True, True, True, True, 10),
    ("fuel", "Fuel", "fuel", "full_sale", True, True, True, False, 20),
    ("lottery_sell", "Lottery Sales", "lottery", "commission_only", False, False, False, False, 30),
    ("lottery_cash", "Lottery Paid Out", "lottery", "commission_only", False, False, True, False, 40),
    ("lotto_sell", "Lotto Sales", "lottery", "commission_only", False, False, False, False, 50),
    ("lotto_cash", "Lotto Paid Out", "lottery", "commission_only", False, False, True, False, 60),
    ("money_order", "Money order", "services", "pass_through", False, False, False, False, 70),
    ("money_order_fee", "Money order fee", "services", "full_sale", False, False, False, False, 80),
    ("money_transfer", "Money transfer", "services", "pass_through", False, False, False, False, 90),
    ("money_transfer_fee", "Money transfer fee", "services", "full_sale", False, False, False, False, 100),
    ("check_cash_fee", "Check cashing fee", "services", "full_sale", False, False, False, False, 110),
    ("service", "Other service", "services", "full_sale", True, False, False, False, 120),
    ("misc", "Misc", "misc", "full_sale", True, False, True, False, 130),
    # Three a person never sees named: money taken for others that is no
    # money order or transfer (bills, gift cards), and a service sold
    # for a commission.
    ("other_money", "Bills and other money", "services", "pass_through", False, False, False, False, 140),
    ("commission_sale", "Commission sales", "services", "commission_only", True, False, False, False, 150),
    # Out, and nobody's sale: cash given for a check, a transfer paid to
    # its receiver. Without it such a payout would lower the store's sales.
    ("money_paid_out", "Money paid out for others", "services", "pass_through", False, False, True, False, 160),
)
DEPARTMENT_TYPES: tuple[str, ...] = tuple(row[0] for row in DEFAULT_DEPARTMENT_TYPES)
# The type a service gets when the store keeps only a percent of it and
# its name says no other: the whole sale goes on the Daily book, only
# the commission is income.
COMMISSION_TYPE = "commission_sale"
OUT_MONEY_TYPE = "money_paid_out"
# What a new department of these types starts with in its commission
# box (owner, 2026-12-23: "phele se hi 5 likha aye"), a fraction.
DEFAULT_COMMISSIONS: dict[str, float] = {"lottery_sell": 0.05, "lotto_sell": 0.05}


# The types that pay money out: their Daily book line sits in Out
# (``DepartmentType.book_side``).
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

# The department types a person picks from (owner, 2026-12-23: "yeh 5
# type"). Each is a group of the rows above: which row a department
# gets inside it follows from its name, the "Negative department" tick
# and its commission (``Services/department_guess.kind_for``) and is
# never asked or shown. The list itself is a table. key, name, example,
# sort order. The migration ``b6e3a9d1c7f4`` spells the same rows out (a
# test keeps the two equal).
DEFAULT_TYPE_GROUPS: tuple[tuple[str, str, str, int], ...] = (
    ("merchandise", "Merchandise", "Beer, cigarettes, snacks, car wash", 10),
    ("lottery", "Lottery", "Scratch-offs and Lotto, sold or paid out", 20),
    ("services", "Service", "Money orders, money transfers, check cashing and their fees", 30),
    ("fuel", "Fuel", "Gas and diesel", 40),
    ("misc", "Misc (Other Income)", "Coupons, bottle deposits, store supplies, donations", 50),
)


class DepartmentTypeGroup(Base):
    """A department type as a person picks it: Merchandise, Lottery,
    Service, Fuel, Misc. One list for every retail store. The rules live
    on the ``DepartmentType`` rows in it, which name it by ``key``
    (never changed once made)."""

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
    """The rules behind a department, inside one of the types a person
    picks (``group_key``): how its sales count, its side, its tax. One
    list for every retail store. A department keeps its ``key``, which
    never changes once made."""

    __tablename__ = "retail_department_type"
    id          = Column(Integer, primary_key=True)
    key         = Column(String(30), nullable=False, unique=True)
    name        = Column(String(60), nullable=False)
    group_key   = Column(String(20), nullable=False, default="misc")
    # How its sales count, for the Retail P&L. ``full_sale``: every
    # dollar is revenue. ``commission_only``: only the percent is
    # (lottery). ``pass_through``: the money is owed to someone else
    # (money orders, transfers). ``offset_expense``: a store expense.
    revenue_mode = Column(String(20), nullable=False, default="full_sale")
    # The commission a COMMISSION_ONLY type earns, as a fraction
    # (0.06 = 6 %); NULL = not set. What a NEW department of the type
    # starts with (``Department.commission_rate`` is the store's own and
    # never follows it, and a COMMISSION(<type>) formula reads that one).
    commission_rate = Column(Float, nullable=True)
    allow_tax   = Column(Boolean, nullable=False, default=True, server_default=true())
    # This and ``enable_margin``: read by nothing since 2026-12-23.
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
    # line subtracts).
    book_side   = Column(String(10), nullable=False, default="in", server_default="in")
    # Where the Daily book puts the type's sales. NULL: the store's own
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
    # The sales tax a taxable department charges, a fraction (0.0825 =
    # 8.25 %), like ``Store.sales_tax_rate``. NULL = not said. The one
    # field here Gilbarco keeps elsewhere (on its tax group); the owner
    # wants it beside Taxable (2026-12-23).
    tax_rate   = Column(Float, nullable=True)
    # The share of its sales the store keeps, as a fraction (0.05 = 5 %):
    # the Retail P&L's estimate. NULL = no commission. The store's own
    # number: a change of the type's default never reaches it. This is
    # today's; the days before a change keep theirs
    # (``DepartmentCommission``).
    commission_rate = Column(Float, nullable=True)
    # A person picked its type. False = the
    # Departments page asks when the name leaves a doubt.
    kind_answered = Column(Boolean, nullable=False, default=False, server_default=false())
    # Minimum buyer age (18 lottery, 21 beer / tobacco). NULL = none.
    min_age    = Column(Integer, nullable=True)
    # NACS product category code (400 general, 411 cigarettes…).
    nacs_code  = Column(String(10), nullable=False, default="", server_default="")
    # The rest of the register's own Department Maintenance screen
    # (Passport manual, p. 14-25), and nothing it does not have (owner,
    # 2026-12-23: "sirf gilbarco wali field rakho"). Off until a person
    # ticks them, as on the register.
    # The register's "Negative Department": sales arrive as a minus (a
    # payout). Always on a type on the Out side, never where the type
    # allows no negative sales.
    is_negative_sales = Column(Boolean, nullable=False, default=False, server_default=false())
    is_ebt     = Column(Boolean, nullable=False, default=False, server_default=false())
    is_discountable = Column(Boolean, nullable=False, default=False, server_default=false())
    # May appear as a department key / as a POS coupon key.
    is_department_key = Column(Boolean, nullable=False, default=False, server_default=false())
    is_coupon_key = Column(Boolean, nullable=False, default=False, server_default=false())
    # Its totals print on the Till Close report.
    on_till_report = Column(Boolean, nullable=False, default=False, server_default=false())
    # False = deleted (owner, 2026-12-10): the row stays so the days it
    # sold on keep their numbers.
    is_active  = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    # Left the form with every field Gilbarco does not have (owner,
    # 2026-12-23). Nothing sets or reads them; a later migration drops
    # them (`BACKLOG.md`).
    parent_id  = Column(
        Integer, ForeignKey("retail_department.id"), nullable=True, index=True,
    )
    sort_order = Column(Integer, nullable=False, default=0)
    track_inventory = Column(Boolean, nullable=False, default=False, server_default=false())
    retail_margin = Column(Float, nullable=True)
    min_ring_cents = Column(BigInteger, nullable=True)
    max_ring_cents = Column(BigInteger, nullable=True)
    age_time_restricted = Column(Boolean, nullable=False, default=False, server_default=false())
    import_to_deli = Column(Boolean, nullable=False, default=False, server_default=false())
    pos_icon   = Column(String(40), nullable=False, default="", server_default="")
    __table_args__ = (UniqueConstraint("store_id", "name"),)


class DepartmentCommission(Base):
    """A department's commission from a day on (owner, 2026-12-23: a
    percent goes up and down, and the months before it must not move).

    No row = ``Department.commission_rate`` counts for all its days,
    which is how nearly every department stays. The first change writes
    two: the percent until then (``since`` NULL: from the start) and the
    new one. The last row is always ``Department.commission_rate``.
    Written only by ``Services/commission_dates.py``."""

    __tablename__ = "retail_department_commission"
    id            = Column(Integer, primary_key=True)
    store_id      = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    department_id = Column(
        Integer, ForeignKey("retail_department.id"), nullable=False, index=True,
    )
    since         = Column(Date, nullable=True)
    # A fraction (0.05 = 5 %); 0 = nothing kept.
    rate          = Column(Float, nullable=False)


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
    "COMMISSION_TYPE", "DEFAULT_COMMISSIONS", "DEFAULT_DEPARTMENT_TYPES", "DEFAULT_TYPE_GROUPS", "DEPARTMENT_TYPES",
    "DEFAULT_BOOK_LINES", "OUT_SIDE_TYPES", "TAX_SPLIT_LINE", "Department", "DepartmentCommission", "DepartmentSale", "DepartmentType", "DepartmentTypeGroup",
    "HourlySale", "RegisterClose",
]
