"""RetailPL — Models.

The Retail P&L stores no total: it is worked out from the books each
time it is read. Kept here is only what a person says on the page.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    JSON, BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from api.Core.Clock import utc_now
from api.Core.Database import Base


class RetailPLEntry(Base):
    """Money a person typed on the Retail P&L: the rent, the payroll, a
    fuel bill. A store that never connects a bank or never reconciles
    has its whole statement this way (owner, 2026-12-22); one with a
    bank may type beside it."""
    __tablename__ = "retail_pl_entry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    day: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    # "goods" | "fuel" | "lottery", or one of the store's P&L
    # categories ("pl_other_taxes", "plc_12", "bank_charges").
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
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
    # The bank category: "pl_other_taxes", "plc_12", "bank_charges".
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
    # The lines vendor invoices are on: what each invoice had on this
    # line and on the others when the figure was given, as {invoice id:
    # [cents here, cents elsewhere]}. Money of theirs that is on another
    # line since comes off the figure (``Services/invoices.py``).
    invoices_then: Mapped[dict[str, list[int]] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True,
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


__all__ = ["RetailPLBankLine", "RetailPLEntry", "RetailPLFigure"]
