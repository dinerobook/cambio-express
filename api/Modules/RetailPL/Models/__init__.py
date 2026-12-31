"""RetailPL — Models.

The Retail P&L stores no total: it is worked out from the books each
time it is read. Kept here is only what a person says: the expenses and
other income typed on the Daily book's Expenses tab, their names, and
what was changed on the statement itself.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from api.Core.Clock import utc_now
from api.Core.Database import Base


class RetailExpenseCategory(Base):
    """One of a store's own names for an expense or other income of its
    Retail side: "Rent", "ATM commission" (Setup → Chart of accounts →
    Expense categories). Its own list: the money services' P&L has
    another (owner, 2026-12-30: "dono alag module ha").

    Everything points at ``slug``, so the name can change freely. A
    deleted one leaves every picker and keeps naming what is on it;
    added again it is this row that comes back."""
    __tablename__ = "retail_expense_category"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    # "income" | "expense": which half of the statement it is on.
    section: Mapped[str] = mapped_column(String(10), nullable=False)
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, nullable=True,
    )
    created_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, default=utc_now,
    )
    created_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )

    @property
    def slug(self) -> str:
        return f"rec_{self.id}"


class RetailPLEntry(Base):
    """An expense or other income a person typed on the Daily book's
    Expenses tab: the rent, the payroll, a fuel bill. A store that never
    connects a bank or never reconciles has its whole statement this way
    (owner, 2026-12-22); one with a bank may type beside it."""
    __tablename__ = "retail_pl_entry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    day: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    # "goods" | "fuel" | "lottery" | "bank_charges", or one of the
    # store's expense categories ("rec_12").
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # "check" | "bank" | "card" | "cash" (never the register's cash: that
    # is on the day). None: typed before 2026-12-30, nobody was asked.
    paid_by: Mapped[str | None] = mapped_column(String(10), nullable=True)
    note: Mapped[str] = mapped_column(
        String(200), nullable=False, default="", server_default="",
    )
    created_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, default=utc_now,
    )
    created_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )
    updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )


class RetailPLBankLine(Base):
    """Whether one bank category counts on the Retail P&L. No row =
    it does."""
    __tablename__ = "retail_pl_bank_line"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    # The bank category: "rec_12", "lottery", "bank_charges".
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    counted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )
    __table_args__ = (
        UniqueConstraint("store_id", "slug", name="uq_retail_pl_bank_line"),
    )


class RetailPLFigure(Base):
    """One line's figure for one month, as a person changed it. It
    counts instead of the automatic one (owner, 2026-12-22: "auto fill
    ho jaye; garbar ho toh change kar ke save")."""
    __tablename__ = "retail_pl_figure"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    # The month's first day.
    month: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # The line's key on the statement, or "fuel_cost".
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The line's money another line already counted when it was changed
    # (a bill typed by hand): what moves after that comes off it.
    moved_cents: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0",
    )
    # The lines vendor invoices are on: what the line came to by itself
    # when it was changed. The figure is never more than what it comes to
    # now and what was put on top of this. None: changed before 2026-12-29.
    auto_then_cents: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True,
    )
    # The lottery's estimate alone: the days it was said for ("1,2,9"),
    # those with no real commission then. One known since takes its
    # share off.
    for_days: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )
    __table_args__ = (
        UniqueConstraint(
            "store_id", "month", "key", name="uq_retail_pl_figure",
        ),
    )


__all__ = [
    "RetailExpenseCategory", "RetailPLBankLine", "RetailPLEntry",
    "RetailPLFigure",
]
