"""BankSync — Models.

Three classes that back the Stripe Financial Connections integration:

* ``StripeBankAccount`` — one row per connected bank account
                          (institution, last4, last-known balance).
* ``BankDailyBalance``  — that account's balance, one row a day.
* ``BankTransaction``   — cached transactions pulled from Stripe;
                          idempotent on ``stripe_transaction_id``.
* ``BankRule``          — operator-managed auto-categorization rule.
* ``BankRuleTemplate``  — the table of the removed platform rule
                          templates (kept, read by nothing).
* ``BankDailyMatch``    — "this bank transaction IS that daily book
                          entry" (or, rejected: "is not"), so a late
                          bank row never books the money twice.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint,
)

from api.Core.Database import Base
from api.Core.Clock import utc_now


class StripeBankAccount(Base):
    """A bank account connected via Stripe Financial Connections.

    One row per connected account (a store may link several). We
    cache just enough metadata to render the UI — the institution
    name, last4, account type, and the last-known balance +
    timestamp. Balances refresh on demand (user clicks Refresh, or
    we pull in Account.refresh on page load when stale). Credentials
    are never held here — Stripe is the custodian.
    """

    __tablename__ = "bank_stripe_account"
    id                   = Column(Integer, primary_key=True)
    store_id             = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    stripe_account_id    = Column(String(60), unique=True, nullable=False)
    institution_name     = Column(String(120), default="")
    display_name         = Column(String(120), default="")
    last4                = Column(String(8), default="")
    category             = Column(String(30), default="")   # checking / savings / credit / other
    subcategory          = Column(String(30), default="")
    currency             = Column(String(8), default="usd")
    last_balance_cents   = Column(BigInteger, default=0)
    last_balance_as_of   = Column(DateTime, nullable=True)
    connected_at         = Column(DateTime, default=utc_now)
    disconnected_at      = Column(DateTime, nullable=True)
    enabled              = Column(Boolean, default=True)
    # Operator-set nickname. When non-empty the transactions list +
    # P&L breakdown show this instead of "••<last4>".
    nickname             = Column(String(60), default="")

    @property
    def label(self) -> str:
        """Display label: nickname when set, else ••last4, else 'Account'."""
        if self.nickname:
            return str(self.nickname)
        if self.last4:
            return f"••{self.last4}"
        return "Account"

    @property
    def last_balance(self) -> float:
        return float((self.last_balance_cents or 0) / 100.0)


class BankDailyBalance(Base):
    """What the bank said an account held on one day (the store's
    day): the last balance it gave that day. Written only by
    ``Services/balances.py``; a day the bank gave none has no row,
    never a zero. BankSync INVARIANTS.md "Daily balances".
    """

    __tablename__ = "bank_daily_balance"
    id                     = Column(Integer, primary_key=True)
    store_id               = Column(Integer, ForeignKey("tenancy_store.id"),
                                    nullable=False, index=True)
    stripe_bank_account_id = Column(Integer, ForeignKey("bank_stripe_account.id"),
                                    nullable=False)
    balance_date           = Column(Date, nullable=False)
    balance_cents          = Column(BigInteger, nullable=False)  # signed: - owed to the bank
    # When the bank worked the balance out (naive UTC), not when we read it.
    as_of                  = Column(DateTime, nullable=False)
    created_at             = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint("stripe_bank_account_id", "balance_date",
                         name="uq_bank_daily_balance_account_day"),
    )


class BankTransaction(Base):
    """A transaction pulled from Stripe Financial Connections.

    Cached locally so we can render the daily list without re-hitting
    Stripe (each Transaction.list call is billed). Idempotent on
    ``stripe_transaction_id`` — re-syncing the same window safely
    no-ops rows we've already seen.

    The status field tracks Stripe's transaction lifecycle:
      pending  — visible but not yet posted to the bank ledger
      posted   — settled
      void     — reversed before posting

    ``category_slug`` is the daily-book line-item kind (one of
    ``_LINE_ITEM_KINDS``) OR a non-posting tag from
    ``BANK_CATEGORIES_NON_POSTING``. ``matched_rule_id`` is the
    BankRule that auto-categorized this row (null when set manually).
    When the category is a daily-book kind, ``daily_line_item_id``
    links to the DailyLineItem we created — un-reconcile deletes it.

    ``report_date_override`` is the operator's answer to "the bank
    posted this on Monday but the money moved on Saturday": the day
    the daily-book line lands on, overriding ``posted_at``.
    """

    __tablename__ = "bank_transaction"
    id                       = Column(Integer, primary_key=True)
    store_id                 = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False)
    stripe_bank_account_id   = Column(Integer, ForeignKey("bank_stripe_account.id"), nullable=False)
    stripe_transaction_id    = Column(String(80), unique=True, nullable=False)
    amount_cents             = Column(BigInteger, nullable=False)  # signed: + credit, - debit
    currency                 = Column(String(8), default="usd")
    description              = Column(String(500), default="")
    posted_at                = Column(DateTime, nullable=True)
    status                   = Column(String(20), default="posted")
    category_slug            = Column(String(60), default="")
    matched_rule_id          = Column(Integer, nullable=True)
    daily_line_item_id       = Column(Integer,
                                       ForeignKey("msb_daily_line_item.id"),
                                       nullable=True)
    # The day this row books on when it is not the bank's own
    # posting date. NULL means "use ``posted_at``". Set when the
    # operator picks a day on the transactions page, or by a rule
    # carrying a ``post_date_offset_days``. Stored rather than
    # passed once so the choice survives a re-tag: without it,
    # changing the category later silently walked the line back to
    # the bank's date.
    report_date_override     = Column(Date, nullable=True)
    # An admin's "already handled, leave it": the row books nothing,
    # matches nothing and drops out of the review list. NULL on every
    # row written before the feature. Restore clears both.
    dismissed_at             = Column(DateTime, nullable=True)
    dismissed_by             = Column(Integer, nullable=True)
    # A transfer between two of the store's own accounts (owner,
    # 2026-12-16): the bank row on the other side, both tagged
    # ``internal_transfer`` (BankSync `transfers.py`). NULL = never
    # paired; 0 = a person said "not a pair", so the sync leaves it.
    # No foreign key: deleting a row never fails on its twin.
    transfer_pair_id         = Column(Integer, nullable=True)
    # A person said this row is not a returned check (`return_checks.py`):
    # not linked by the sync, not asked again. NULL = never asked.
    not_returned_check       = Column(Boolean, nullable=True)
    created_at               = Column(DateTime, default=utc_now)
    __table_args__ = (
        Index("ix_bank_transaction_store_posted",
              "store_id", "posted_at"),
    )

    @property
    def amount(self) -> float:
        return float((self.amount_cents or 0) / 100.0)


class BankRule(Base):
    """Operator-managed rule that auto-categorizes BankTransactions on
    sync.

    All match conditions are independently optional — a rule may be
    as minimal as "description contains EmagineNet" or as specific
    as "description contains EmagineNet AND amount = $180.00 AND
    debit on account ••0210". Lower priority numbers match first;
    the first matching enabled rule wins and stops further
    evaluation.

    Manual categorization on a transaction (via the UI) sets
    ``matched_rule_id=NULL`` — the rule is only credited when sync
    auto-applies it. This lets us count true automations.
    """

    __tablename__ = "bank_rule"
    id                  = Column(Integer, primary_key=True)
    store_id            = Column(Integer, ForeignKey("tenancy_store.id"),
                                  nullable=False, index=True)
    enabled             = Column(Boolean, default=True)
    priority            = Column(Integer, default=100)

    # All four conditions optional. desc_match_type "" means "skip
    # description match"; if non-empty, desc_match_value is required.
    desc_match_type     = Column(String(20), default="")  # "" | contains | starts_with | equals | regex
    desc_match_value    = Column(String(500), default="")
    sign_filter         = Column(String(10), default="")  # "" | credit | debit
    amount_min_cents    = Column(Integer, nullable=True)  # absolute cents; None = unbounded
    amount_max_cents    = Column(Integer, nullable=True)
    account_filter_id   = Column(Integer,
                                  ForeignKey("bank_stripe_account.id"),
                                  nullable=True)

    # Output: a daily-book line-item kind from ``_LINE_ITEM_KINDS``,
    # OR a non-posting tag from ``BANK_CATEGORIES_NON_POSTING``.
    target_kind         = Column(String(40), nullable=False)
    auto_post           = Column(Boolean, default=True)
    # Shift the booked day this many days from the bank's posting
    # date. 0 = the bank's date. Negative books earlier: a remote
    # check deposit the bank posts the next morning belongs on the
    # previous day's close-out (-1). Only consulted when the rule
    # books a daily-book line.
    post_date_offset_days = Column(Integer, default=0)

    description         = Column(String(200), default="")  # operator note
    match_count         = Column(Integer, default=0)
    last_matched_at     = Column(DateTime, nullable=True)
    created_at          = Column(DateTime, default=utc_now)
    updated_at          = Column(DateTime, default=utc_now,
                                  onupdate=utc_now)


class BankRuleTemplate(Base):
    """REMOVED FEATURE — no route, page or service reads or writes
    this since 2026-12-04 (owner: a store's rules are made by signing
    in as the store, every store's differ). The table stays because
    dropping a table from the running database needs its own
    migration and loses the rows; the model stays so the schema and
    the models agree. Staff ``_hand_over`` still moves its
    ``created_by``. Drop both together in a later migration.

    What it was: a rule the superadmin wrote once for every store —
    "Intermex commission deposit", "Remote deposit fee" — that a store
    copied into its own ``BankRule`` list from the rules page.

    Platform-wide (no ``store_id``) and never applied by itself: a
    template only becomes automation when a store uses it, which
    creates an ordinary store rule with these conditions. So editing
    or deleting a template never changes a store's rules, and a
    store can still change its copy (add its account, adjust the
    words). The fields mirror ``BankRule`` minus what is per-store
    (account, priority, match counters).

    ``target_kind`` must be a category every store has — a daily-book
    kind, a shipped P&L line, or a fixed non-posting tag; never a
    blank P&L slot (it only means something once a store names it)
    or a per-account bank charge. See BankSync INVARIANTS.md
    "Rule templates".
    """

    __tablename__ = "bank_rule_template"
    id                    = Column(Integer, primary_key=True)
    name                  = Column(String(120), nullable=False)
    # Shown to stores: False hides it from the rules page without
    # deleting it.
    enabled               = Column(Boolean, nullable=False, default=True)
    desc_match_type       = Column(String(20), nullable=False, default="")
    desc_match_value      = Column(String(500), nullable=False, default="")
    sign_filter           = Column(String(10), nullable=False, default="")
    amount_min_cents      = Column(Integer, nullable=True)
    amount_max_cents      = Column(Integer, nullable=True)
    target_kind           = Column(String(40), nullable=False)
    auto_post             = Column(Boolean, nullable=False, default=True)
    post_date_offset_days = Column(Integer, nullable=False, default=0)
    created_by            = Column(Integer, ForeignKey("tenancy_user.id"),
                                    nullable=True)
    created_at            = Column(DateTime, default=utc_now)
    updated_at            = Column(DateTime, default=utc_now,
                                    onupdate=utc_now)


class BankDailyMatch(Base):
    """One bank transaction ↔ one daily book entry it is the same
    money as. See BankSync INVARIANTS.md "Matching".

    ``state``:
      * ``matched``  — the entry IS this bank row. One bank row may
                       match several same-day entries of one kind (a
                       morning and an afternoon deposit the bank
                       posted as one); an entry matches at most one
                       bank row.
      * ``rejected`` — the person said "No, different" (or unmatched
                       it): never suggested or auto-matched again.

    ``method``: ``auto`` (sure match, nobody asked), ``confirmed``
    (a person said yes to a suggestion or picked the entry).

    A match only links two records: it moves no money, so it is
    allowed on a locked day. ``daily_line_item_id`` carries no DB
    foreign key on purpose (same as ``settles_item_id``): a
    constraint onto the live line-item table would lock it, and the
    service drops the link when the entry is deleted or its amount
    changes; readers join on the live entry anyway.
    """

    __tablename__ = "bank_daily_match"
    id                  = Column(Integer, primary_key=True)
    store_id            = Column(Integer, ForeignKey("tenancy_store.id"),
                                 nullable=False, index=True)
    bank_transaction_id = Column(Integer, ForeignKey("bank_transaction.id"),
                                 nullable=False, index=True)
    daily_line_item_id  = Column(Integer, nullable=False, index=True)
    state               = Column(String(12), nullable=False)
    method              = Column(String(12), nullable=False, default="auto")
    created_by          = Column(Integer, ForeignKey("tenancy_user.id"),
                                 nullable=True)
    created_at          = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint(
            "bank_transaction_id", "daily_line_item_id",
            name="uq_bank_daily_match_pair",
        ),
    )


class BankCatalog(Base):
    """A bank a store's money services can run through, kept by the
    superadmin (System → Banks). The banks in code
    (``Services/msb_banks.py``) are the defaults; a row with the same
    ``key`` replaces that bank, a row with a new key adds one.

    ``accounts`` / ``transfer_words``: JSON lists of strings.
    ``rules``: JSON list of ``{"words": str, "msb_only": bool}``: a
    bank line containing the words is the bank's charge on the
    account it hit; ``msb_only`` limits it to the store's MSB account.
    Read through ``msb_banks.catalog`` — never raw.
    """

    __tablename__ = "bank_catalog"
    id             = Column(Integer, primary_key=True)
    key            = Column(String(40), nullable=False)
    name           = Column(String(120), nullable=False)
    accounts       = Column(Text, nullable=True)
    transfer_words = Column(Text, nullable=True)
    rules          = Column(Text, nullable=True)
    created_at     = Column(DateTime, default=utc_now)
    updated_at     = Column(DateTime, default=utc_now, onupdate=utc_now)
    __table_args__ = (
        UniqueConstraint("key", name="uq_bank_catalog_key"),
    )


# Re-export Store for existing
# ``from api.Modules.BankSync.Models import Store`` call sites.
from api.Modules.Tenancy.Models import Store  # noqa: E402


__all__ = [
    "BankCatalog", "BankDailyBalance", "BankDailyMatch", "BankRule", "BankRuleTemplate", "BankTransaction", "Store",
    "StripeBankAccount",
]
