"""StoreBook — Models.

``StoreDailyEntry`` is one store's business day. Money is integer
cents throughout (P0-3), exposed as dollars through ``DollarView``
like every other ledger in the app.

The field list mirrors what a c-store operator actually closes out
against, grouped by the three columns of the page. Adding a field
means: column here, entry in ``FIELD_GROUPS`` (which drives both
the API contract and the page layout), and a migration.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Float, ForeignKey, Integer,
    SmallInteger, String, Text, UniqueConstraint, false, true,
)
from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Money import DollarView
from api.Core.Clock import utc_now


# Every money field on the sheet, grouped the way the page renders
# them: column -> section -> fields. This is the single source of
# truth for the layout, the API payload and the totals math: the SPA
# reads it rather than hard-coding its own copy, so a new field
# appears in both places or neither.
#
# Only what the register's own day close fills, plus Opening balance
# and Closing cash (owner, 2026-12-10: "bs wahi rehne do jo built in
# gilbarco se ati ha"). Everything else a store needs (lottery, money
# orders, deposits...) is a line of its own that a person makes: by
# hand, with In or Out on the Chart of accounts
# (``Services.department_line``), or
# from the superadmin's ready-made list (``Services.starter_lines``).
#
# Per field:
# * ``always_on``: the store cannot switch it off (Opening balance,
#   Closing cash).
# * ``default_off``: off until the store switches it on (a payment
#   line: until a payment type number is on it).
# * ``in_total`` False: shown, never added into its column (refunds,
#   discounts and coupons are already taken off Taxable / Non tax).
# * ``gallons_field``: the gallons box beside fuel.
#
# The register fills a line only while it is on (``lines.off_lines``).
FIELD_GROUPS: list[dict] = [
    {
        "column": "sales",
        "label": "In",
        "sections": [
            {"key": "opening_balance", "label": "Opening balance", "fields": [
                {"key": "opening_balance", "label": "Opening balance",
                 "always_on": True},
            ]},
            {"key": "sales", "label": "Sales", "fields": [
                {"key": "taxable_sales", "label": "Taxable"},
                {"key": "non_taxable_sales", "label": "Non tax"},
                {"key": "sales_tax", "label": "Sales tax"},
            ]},
            {"key": "fuel_sales", "label": "Fuel sales", "fields": [
                {"key": "fuel_amount", "label": "Fuel sales",
                 "gallons_field": "fuel_gallons"},
            ]},
            {"key": "cash_in", "label": "Cash in", "fields": [
                {"key": "pay_ins", "label": "Pay-ins", "default_off": True},
                {"key": "safe_loan", "label": "Safe loan", "default_off": True},
            ]},
            {"key": "taken_off_sales", "label": "Taken off sales", "fields": [
                {"key": "refunds", "label": "Refunds",
                 "default_off": True, "in_total": False},
                {"key": "discounts", "label": "Discounts",
                 "default_off": True, "in_total": False},
                {"key": "store_coupons", "label": "Store coupons",
                 "default_off": True, "in_total": False},
            ]},
        ],
    },
    {
        "column": "tenders",
        "label": "Out",
        "sections": [
            {"key": "closing_cash", "label": "Closing cash", "fields": [
                {"key": "closing_cash", "label": "Closing cash",
                 "always_on": True},
            ]},
            {"key": "cards", "label": "Cards", "fields": [
                {"key": "cards", "label": "Cards"},
                {"key": "gas_pos_cards", "label": "Gas POS cards"},
                {"key": "house_account", "label": "House account",
                 "default_off": True},
                # The payment type numbers the store marks as EBT
                # (owner, 2026-12-16, P9): a line of its own, in Out
                # like Cards. On while a number is there, and every
                # store starts with one (``payment_types.READY_MADE``).
                {"key": "ebt", "label": "EBT", "default_off": True},
            ]},
            # The store's own loyalty reward paid as a tender (Cartzie's
            # ``loyaltyOffer``, owner 2026-12-16, P7): the store funds
            # it, so it is counted in Out or the day looks short by it.
            # On while a number is there, like EBT.
            {"key": "loyalty_rewards", "label": "Loyalty rewards", "fields": [
                {"key": "loyalty_rewards", "label": "Loyalty rewards",
                 "default_off": True},
            ]},
            {"key": "paid_out", "label": "Paid out", "fields": [
                {"key": "paid_out_purchases", "label": "Purchases"},
            ]},
            {"key": "cash_out", "label": "Cash out", "fields": [
                {"key": "safe_drop", "label": "Safe drop", "default_off": True},
            ]},
        ],
    },
    {
        # No built-in line: only a store's own Deposit & balance lines.
        "column": "deposit",
        "label": "Deposit & balance",
        "sections": [],
    },
]


def _fields_where(flag: str, value: bool) -> frozenset[str]:
    return frozenset(
        field["key"]
        for column in FIELD_GROUPS
        for section in column["sections"]
        for field in section["fields"]
        if field.get(flag, not value) is value
    )


# Off until the store switches it on.
DEFAULT_OFF_FIELDS: frozenset[str] = _fields_where("default_off", True)
# Never switched off.
ALWAYS_ON_FIELDS: frozenset[str] = _fields_where("always_on", True)
# Shown, never added into the column total.
NOT_IN_TOTAL_FIELDS: frozenset[str] = _fields_where("in_total", False)

# The lines the sheet had until 2026-12-10. Their columns are still in
# the table, emptied by migration e7a2c9d4b6f1 (owner: no store uses
# the retail book yet), and nothing reads them; a later migration drops
# them (BACKLOG.md).
RETIRED_FIELDS: tuple[str, ...] = (
    "cash_in", "money_from_banks", "gross_sales", "lottery_sales",
    "lotto_sales", "lotto_adjustment", "lottery_credits", "check_income",
    "check_rebate", "equity", "loan", "money_order", "money_order_fee",
    "phone_card", "check_fees", "money_transfer", "money_transfer_fee",
    "ac_received", "bill_pay", "checks", "cash_out", "lotto_paid_out",
    "customer_credit", "store_credit", "coupon_amount", "loyalty",
    "paid_out_expenses", "paid_out_advance", "pre_cash_deposit",
    "pre_check_deposit", "atm_loads", "atm_withdrawal", "atm_fees",
    "atm_rejected", "atm_balance", "check_paid_expenses",
    "check_paid_purchases", "check_paid_payroll", "cash_deposit",
    "check_deposit", "eft_deposit", "merchant_deposit",
    "income_rebate_equity", "atm_deposit", "closing_balance",
)
RETIRED_COUNT_FIELDS: tuple[str, ...] = (
    "money_order_count", "money_transfer_count", "bill_pay_count",
    "coupon_count", "atm_withdrawal_count", "atm_rejected_count",
)


def _money_field_keys() -> list[str]:
    """Every ``*_cents`` money key, in page order."""
    keys: list[str] = []
    for column in FIELD_GROUPS:
        for section in column["sections"]:
            for field in section["fields"]:
                keys.append(field["key"])
    return keys


def _count_field_keys() -> list[str]:
    """The boxes beside a money box that hold gallons — NOT money, so
    they never take part in the cents math."""
    keys: list[str] = []
    for column in FIELD_GROUPS:
        for section in column["sections"]:
            for field in section["fields"]:
                if field.get("gallons_field"):
                    keys.append(field["gallons_field"])
    return keys


MONEY_FIELDS: tuple[str, ...] = tuple(_money_field_keys())
COUNT_FIELDS: tuple[str, ...] = tuple(_count_field_keys())

# Which column each money field belongs to — drives the three
# running totals in the page header.
FIELD_COLUMN: dict[str, str] = {
    field["key"]: column["column"]
    for column in FIELD_GROUPS
    for section in column["sections"]
    for field in section["fields"]
}

# What each built-in line is called.
LINE_LABELS: dict[str, str] = {
    str(field["key"]): str(field["label"])
    for column in FIELD_GROUPS
    for section in column["sections"]
    for field in section["fields"]
}

# ── The chart of accounts (owner's spec, 2026-12-10, phase 3) ──────
# Every line is an account with a CODE a formula names it by. A
# built-in line's code is its key in capitals and never changes; a
# store's own line carries its own (``StoreBookLine.code``).
BUILTIN_CODES: dict[str, str] = {key: key.upper() for key in FIELD_COLUMN}

# What kind of money a line holds, for the Retail P&L (phase 5).
ACCOUNT_CATEGORIES: tuple[str, ...] = (
    "revenue", "liability", "asset", "expense", "cogs", "tender", "equity",
)
BUILTIN_CATEGORY: dict[str, str] = {
    "opening_balance": "asset",
    "taxable_sales": "revenue",
    "non_taxable_sales": "revenue",
    "sales_tax": "liability",
    "fuel_amount": "revenue",
    "pay_ins": "asset",
    "safe_loan": "asset",
    "house_account": "asset",
    "refunds": "revenue",
    "discounts": "revenue",
    "store_coupons": "revenue",
    "closing_cash": "asset",
    "cards": "tender",
    "gas_pos_cards": "tender",
    # What the register paid vendors from the drawer: the cost of the
    # goods sold, as Modisoft keeps its Cash Purchases.
    "paid_out_purchases": "cogs",
    "safe_drop": "asset",
    "ebt": "tender",
    # The store's own discount, paid as a tender: contra-revenue, like
    # discounts (owner's paste, 2026-12-16).
    "loyalty_rewards": "revenue",
}
# A store's own line starts with the category its column suggests.
COLUMN_CATEGORY: dict[str, str] = {
    "sales": "revenue", "tenders": "tender", "deposit": "asset",
    "hidden": "revenue",
}

# Where a store's own line gets its figure:
# * ``entry``: typed, or the departments put on it (the register);
# * ``formula``: worked out from other lines (``Services.formulas``);
# * ``carry``: another line's figure on the day before (opening check
#   = yesterday's closing check).
LINE_SOURCES: tuple[str, ...] = ("entry", "formula", "carry")
WORKED_SOURCES: frozenset[str] = frozenset({"formula", "carry"})


# The gallons box that sits beside a money box, by money key. A
# register import that fills the money fills its companion too.
GALLONS_FIELD = "fuel_gallons"
FIELD_COMPANION: dict[str, str] = {
    field["key"]: field["gallons_field"]
    for column in FIELD_GROUPS
    for section in column["sections"]
    for field in section["fields"]
    if field.get("gallons_field")
}


def _money(name: str) -> Column:
    return Column(BigInteger, nullable=False, default=0)


class StoreDailyEntry(Base):
    """One store's business day.

    Every money column is cents and defaults to 0 — a blank field
    on the page means zero, not "unknown", which is what makes the
    three column totals always computable.
    """

    __tablename__ = "retail_store_daily_entry"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    entry_date = Column(Date, nullable=False, index=True)

    # ── Sales ──────────────────────────────────────────────
    opening_balance_cents     = _money("opening_balance")
    taxable_sales_cents       = _money("taxable_sales")
    non_taxable_sales_cents   = _money("non_taxable_sales")
    sales_tax_cents           = _money("sales_tax")
    fuel_amount_cents         = _money("fuel_amount")
    # The register's day close (MSM), each off until a store switches
    # it on. Added 2026-12-10 (0 on every earlier row).
    pay_ins_cents             = _money("pay_ins")
    safe_loan_cents           = _money("safe_loan")
    refunds_cents             = _money("refunds")
    discounts_cents           = _money("discounts")
    store_coupons_cents       = _money("store_coupons")

    # ── Tenders ────────────────────────────────────────────
    closing_cash_cents        = _money("closing_cash")
    cards_cents               = _money("cards")
    gas_pos_cards_cents       = _money("gas_pos_cards")
    house_account_cents       = _money("house_account")
    # Added 2026-12-17 (P9, P7): 0 on every earlier row.
    ebt_cents                 = _money("ebt")
    loyalty_rewards_cents     = _money("loyalty_rewards")
    paid_out_purchases_cents  = _money("paid_out_purchases")
    safe_drop_cents           = _money("safe_drop")

    # ── Volume (not money) ─────────────────────────────────
    # Gallons is volume, not money: float, same rationale as the
    # fuel volumes in the POS import.
    fuel_gallons           = Column(Float, nullable=False, default=0.0)

    # The retired lines (``RETIRED_FIELDS``) are left out on purpose:
    # their columns keep the database default 0 until they are dropped.

    notes      = Column(Text, nullable=False, default="")
    updated_at = Column(DateTime, default=utc_now)
    # Lock, mirroring the MSB daily book: a locked day rejects
    # operator writes, and the register leaves it alone, until an admin
    # unlocks it.
    locked_at  = Column(DateTime, nullable=True)
    locked_by  = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    # The figures of the worked-out lines (formulas, carried figures)
    # were written down in ``line_values`` when the day was locked: a
    # changed formula, percent or tax rate never moves a locked day.
    # NULL = not (an open day, or one locked before 2026-12-23).
    worked_kept = Column(Boolean, nullable=True)
    # The boxes a person typed 0 in, comma separated: an empty box takes
    # the register's figure, a typed 0 stays (owner, 2026-12-24).
    typed_zeros = Column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("store_id", "entry_date"),
    )

    originals = relationship(
        "StoreDailyEntryOriginal", back_populates="entry",
        cascade="all, delete-orphan",
    )
    # The day's figures on the store's own lines (StoreBookLine).
    line_values = relationship(
        "StoreDailyLineValue", back_populates="entry",
        cascade="all, delete-orphan",
    )


# Dollar views for every money column, attached after the class
# body so the field list stays readable and can't drift from
# MONEY_FIELDS.
for _key in MONEY_FIELDS:
    setattr(StoreDailyEntry, _key, DollarView(f"{_key}_cents"))


class StoreDailyEntryOriginal(Base):
    """What the POS reported for one field, before any operator
    edit.

    The page shows this under the input, red when the box holds
    another figure. Keeping it separate from the entry row means correcting a
    figure never destroys what the register actually said, and a
    re-import can restore it — the auditable version of "trust the
    ledger, not the stored value".

    One row per (entry, field) only for fields an import actually
    supplied; hand-entered fields have no original and render
    without the caption.
    """

    __tablename__ = "retail_store_daily_entry_original"
    id       = Column(Integer, primary_key=True)
    entry_id = Column(
        Integer,
        ForeignKey("retail_store_daily_entry.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    store_id     = Column(Integer, nullable=False, index=True)
    field_key    = Column(String(40), nullable=False)
    amount_cents = Column(BigInteger, nullable=False, default=0)
    # Where it came from — "gilbarco" today; a second POS later.
    source       = Column(String(20), nullable=False, default="")
    imported_at  = Column(DateTime, default=utc_now)

    __table_args__ = (
        UniqueConstraint("entry_id", "field_key"),
    )

    entry = relationship("StoreDailyEntry", back_populates="originals")


class StoreBookAccount(Base):
    """Where one register department lands on the daily book, when the
    store chose something other than what the department's type says
    (the Chart of accounts page).

    No row = the department follows its type
    (``Services.accounts.default_target``), so the table holds only
    what a store changed and a store that never opened the page gets
    exactly the figures it got before the page existed.

    ``line`` is a daily book money line, or one of three words:
    ``merchandise`` (its sales stay in the register's tax report
    split, Taxable / Non tax), ``none`` (on no line; the day page
    lists it) and ``waiting`` (on no line until a person says In, Out
    or neither). ``effect`` is +1 to add the department's sales to the
    line and -1 to subtract them: a paid-out department arrives as a
    minus amount, and subtracting it leaves the positive figure a
    paid-out line holds.

    ``discount_line`` / ``refund_line`` (owner, 2026-12-16): the line
    the department's discounts (DiscountAmount + PromotionAmount) and
    its refunds go to; NULL = left in its sales. With either set and
    the department still where its type puts it, ``line`` is ``type``
    (``Services.accounts.FOLLOW_TYPE``), so it keeps following its
    type. The department's lines always add up to its net sale.
    """

    __tablename__ = "retail_store_book_account"
    id       = Column(Integer, primary_key=True)
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    department_id = Column(
        Integer, ForeignKey("retail_department.id"), nullable=False,
        index=True,
    )
    line       = Column(String(40), nullable=False)
    effect     = Column(SmallInteger, nullable=False, default=1)
    discount_line = Column(String(40), nullable=True)
    refund_line   = Column(String(40), nullable=True)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
    updated_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "store_id", "department_id",
            name="uq_retail_store_book_account_department",
        ),
    )


# Where one of the register's payment type numbers goes (the store's
# choice on the Chart of accounts page, ``Services/payment_types.py``):
# the cash drawer, the Cards line, the Gas POS cards line (paid at the
# pump; owner, 2026-12-25), nowhere, the EBT line (P9), the
# Loyalty rewards line (P7, the store's own reward paid as a tender),
# the House account line, or a line of its own in Out (a gift card, a
# coupon, a delivery app, a drive off; owner, 2026-12-24).
PAYMENT_PLACES: tuple[str, ...] = (
    "cash", "card", "pump", "none", "ebt", "loyalty", "house", "own",
)


class StorePaymentType(Base):
    """What one register payment type number is, for one store.

    Passport's day close gives a way of paying as a NUMBER only, and the
    number is the store's own setup in Passport, so the store says what
    each is (owner, 2026-12-14). No row = the ready-made answer for the
    six usual numbers (owner, 2026-12-28), not placed for any other: on
    no line, and the bell asks for it (owner, 2026-12-15). Read through
    ``payment_types.payment_places``, never by a query of its own.
    ``place`` is one of ``PAYMENT_PLACES``, or "removed" for a
    ready-made number the store deleted; ``name`` is the store's own word for it
    ("EBT"), optional. ``line`` is the store's own daily book line
    (``line:<id>``) of an ``own`` one, else null.
    """

    __tablename__ = "retail_store_payment_type"
    id       = Column(Integer, primary_key=True)
    store_id = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    code       = Column(String(10), nullable=False)
    place      = Column(String(10), nullable=False)
    line       = Column(String(40), nullable=True)
    name       = Column(String(40), nullable=False, default="", server_default="")
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)
    updated_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "store_id", "code", name="uq_retail_store_payment_type_code",
        ),
    )


class StoreBookLine(Base):
    """A store's own say over the daily book's lines.

    Two kinds of row, told apart by ``builtin_key``:

    * a line the store ADDED (``builtin_key`` null): its ``name`` and
      ``column``. On the sheet and in the API its key is ``line:<id>``
      (``LINE_KEY_PREFIX``), its figures sit in ``StoreDailyLineValue``.
    * a built-in line (``FIELD_GROUPS``) the store switched off or on
      (``builtin_key`` set). No row = the line's default: shown, or off
      for a ``default_off`` line (EBT, House account and Loyalty rewards
      while no payment type number is on them; ``lines._starts_off``).

    A hidden line still counts, and a day that holds money on it still
    shows it: hiding is about an empty box, never about hiding money.
    A hidden worked-out line holds no money of its own: it stops
    counting on every open day, and a locked day keeps it.
    """

    __tablename__ = "retail_store_book_line"
    id          = Column(Integer, primary_key=True)
    store_id    = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    builtin_key = Column(String(40), nullable=True)
    name        = Column(String(40), nullable=True)
    column      = Column(String(10), nullable=True)
    # Shown or not. For a built-in line the row exists only when the
    # store chose something other than the line's default
    # (``lines._starts_off``).
    hidden      = Column(Boolean, nullable=False, default=False, server_default=false())
    # The department type this line was made for (``Services.
    # type_lines``): every department of that type lands on it until
    # the store puts one elsewhere. Null for a line typed by hand.
    type_key    = Column(String(30), nullable=True)
    # Made by the save of a payment type (``Services.payment_types``):
    # an empty one goes when the payment type leaves it. False for a
    # line a person added.
    made_for_payment = Column(
        Boolean, nullable=False, default=False, server_default=false(),
    )
    # The chart of accounts (a store's own line; null on a built-in
    # row): the code a formula names it by (unique in the store), its
    # category, whether it counts in its column's total, and where its
    # figure comes from (``LINE_SOURCES``) with that source's formula
    # or the code it carries forward. ``column`` may also be
    # ``hidden``: on no column of the cash count, for the P&L.
    code        = Column(String(30), nullable=True)
    category    = Column(String(12), nullable=True)
    in_total    = Column(Boolean, nullable=False, default=True, server_default=true())
    source      = Column(String(12), nullable=False, default="entry", server_default="entry")
    formula     = Column(Text, nullable=True)
    carry_from  = Column(String(30), nullable=True)
    sort_order  = Column(Integer, nullable=False, default=0)
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)
    updated_by  = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)


class StarterLine(Base):
    """One ready-made Daily book line, kept by the superadmin for every
    store (System → Starting lines; owner, 2026-12-22). A store
    picks one in the Daily book's Add line and gets it as its own
    ``StoreBookLine`` row, once: changing this list changes no store (``Services.starter_lines``)."""

    __tablename__ = "retail_starter_line"
    id         = Column(Integer, primary_key=True)
    # basic | more | advanced (starter_lines.LEVELS).
    level      = Column(String(10), nullable=False)
    name       = Column(String(40), nullable=False)
    column     = Column(String(10), nullable=False)
    category   = Column(String(12), nullable=False)
    # The department type whose sales land on it; NULL = a line a
    # person types.
    type_key   = Column(String(30), nullable=True)
    # One plain sentence saying what goes on it.
    note       = Column(String(160), nullable=False, default="", server_default="")
    position   = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)


class StoreDailyLineValue(Base):
    """One day's figure on one of the store's own lines (cents)."""

    __tablename__ = "retail_store_daily_line_value"
    id       = Column(Integer, primary_key=True)
    store_id = Column(Integer, nullable=False, index=True)
    entry_id = Column(
        Integer,
        ForeignKey("retail_store_daily_entry.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    line_id  = Column(
        Integer, ForeignKey("retail_store_book_line.id"), nullable=False,
        index=True,
    )
    amount_cents = Column(BigInteger, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint(
            "entry_id", "line_id", name="uq_retail_store_daily_line_value",
        ),
    )

    entry = relationship("StoreDailyEntry", back_populates="line_values")
    line = relationship("StoreBookLine")


class DepartmentPastLine(Base):
    """Where a department was, ``since`` (None: always) to ``until``,
    both included: written when it moves to another Daily book line,
    changes its register number or is deleted; ``none`` for the time it
    was on no line. Those days keep the
    commission their line held of it (RetailPL ``commission``); nothing
    else reads it."""

    __tablename__ = "retail_department_past_line"
    id              = Column(Integer, primary_key=True)
    store_id        = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    department_id   = Column(Integer, nullable=False)
    name            = Column(String(120), nullable=False, default="")
    line            = Column(String(40), nullable=False)
    since           = Column(Date, nullable=True)
    until           = Column(Date, nullable=False)
    # Its register numbers then, comma separated.
    pos_codes       = Column(Text, nullable=False, default="")
    department_type = Column(String(30), nullable=False)
    commission_rate = Column(Float, nullable=True)
    # Whether it paid money out then; None = written down before this
    # was kept.
    is_negative_sales = Column(Boolean, nullable=True)
    effect          = Column(Integer, nullable=False, default=1)
    # The lines its discounts and refunds went to, when apart.
    discount_line   = Column(String(40), nullable=True)
    refund_line     = Column(String(40), nullable=True)
    created_at      = Column(DateTime, default=utc_now)


class StoreRegisterBookStart(Base):
    """The store day the register Daily book (flag
    ``register_day_book``) was first switched on for a store (owner,
    2026-12-16, P16 part 2): a day before it stays as it was, with no
    register figure, no red, no Use, and is never pulled.

    Written when a superadmin switches the flag on and no row exists
    yet; switching it off and on again keeps the first date. No row
    while the flag is on (a store switched on before this table, with
    no stored switch) = no limit. Migration ``f2b8d4a6c9e1`` set the
    stores already on.
    """

    __tablename__ = "retail_store_register_book_start"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False,
        unique=True, index=True,
    )
    from_date  = Column(Date, nullable=False)
    created_at = Column(DateTime, default=utc_now)
    created_by = Column(Integer, nullable=True)


# The key of a store's own line on the sheet and in the API.
LINE_KEY_PREFIX = "line:"


def line_key(line_id: int) -> str:
    return f"{LINE_KEY_PREFIX}{int(line_id)}"


def line_id_of(key: str) -> int | None:
    """The id in ``line:<id>``, None for any other key."""
    if not key.startswith(LINE_KEY_PREFIX):
        return None
    rest = key[len(LINE_KEY_PREFIX):]
    return int(rest) if rest.isdigit() else None


__all__ = [
    "ACCOUNT_CATEGORIES", "BUILTIN_CATEGORY", "BUILTIN_CODES",
    "COLUMN_CATEGORY", "LINE_SOURCES", "WORKED_SOURCES",
    "ALWAYS_ON_FIELDS", "COUNT_FIELDS", "DEFAULT_OFF_FIELDS", "FIELD_COLUMN",
    "LINE_LABELS",
    "DepartmentPastLine",
    "FIELD_COMPANION", "FIELD_GROUPS", "GALLONS_FIELD", "NOT_IN_TOTAL_FIELDS",
    "RETIRED_COUNT_FIELDS", "RETIRED_FIELDS",
    "LINE_KEY_PREFIX", "MONEY_FIELDS", "PAYMENT_PLACES", "StarterLine", "StoreBookAccount",
    "StoreBookLine", "StorePaymentType", "StoreRegisterBookStart",
    "StoreDailyEntry", "StoreDailyEntryOriginal", "StoreDailyLineValue",
    "line_id_of", "line_key",
]
