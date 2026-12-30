"""Fuel — Models.

``FuelGrade`` is a grade the store sells, named by the register's own
grade number (Passport's FGM ``FuelGradeID``, "001"). A grade is a
``tank`` (it has a tank and a stick reading) or a ``blend`` (mixed at
the pump from other grades: ``FuelBlendPart`` says from which and how
much of each).

``FuelDay`` is one store day (its notes); ``FuelDayLine`` is one grade
on that day. Every number a person types is nullable: NULL means
"not typed". For gallons sold and the amount, NULL means "take the
register's figure"; a typed number is kept over the register's.

Gallons are a measure, not money: Float, like the register's own
``sales_volume``. Money is integer cents.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger, Date, DateTime, Float, ForeignKey, Integer, String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.Core.Clock import utc_now
from api.Core.Database import Base

TANK = "tank"
BLEND = "blend"
GRADE_KINDS = (TANK, BLEND)


class FuelGrade(Base):
    __tablename__ = "retail_fuel_grade"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    # The register's grade number, as text ("001"): leading zeros kept.
    code: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    # One of GRADE_KINDS; "removed" is not a grade but the note that the
    # store deleted them all (Services/ready_grades.py, which alone
    # reads it).
    kind: Mapped[str] = mapped_column(
        String(10), nullable=False, default=TANK, server_default=TANK,
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now,
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("store_id", "code", name="uq_retail_fuel_grade_code"),
    )

    blend_parts: Mapped[list["FuelBlendPart"]] = relationship(
        "FuelBlendPart", foreign_keys="FuelBlendPart.grade_id",
        back_populates="grade", cascade="all, delete-orphan",
        order_by="FuelBlendPart.id",
    )


class FuelBlendPart(Base):
    """One grade a blend is mixed from, and its share in percent."""

    __tablename__ = "retail_fuel_blend_part"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    grade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_grade.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    source_grade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_grade.id"), nullable=False,
        index=True,
    )
    percent: Mapped[float] = mapped_column(Float, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "grade_id", "source_grade_id", name="uq_retail_fuel_blend_part",
        ),
    )

    grade: Mapped[FuelGrade] = relationship(
        "FuelGrade", foreign_keys=[grade_id], back_populates="blend_parts",
    )


class FuelDay(Base):
    """One store's fuel book for one day. Created by the first save:
    opening a day writes nothing."""

    __tablename__ = "retail_fuel_day"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str] = mapped_column(
        String(1000), nullable=False, default="", server_default="",
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )

    __table_args__ = (
        UniqueConstraint("store_id", "day", name="uq_retail_fuel_day"),
    )

    lines: Mapped[list["FuelDayLine"]] = relationship(
        "FuelDayLine", back_populates="fuel_day",
        cascade="all, delete-orphan",
    )


class FuelDayLine(Base):
    """One grade on one day: only what a person typed."""

    __tablename__ = "retail_fuel_day_line"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    fuel_day_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_day.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    grade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_grade.id"), nullable=False,
        index=True,
    )
    # NULL = take the register's figure.
    gallons_sold: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount_sold_cents: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True,
    )
    # What the company delivered (gallons into the tank that day).
    delivered_gallons: Mapped[float | None] = mapped_column(
        Float, nullable=True,
    )
    # The stick reading when the day closed. It is the next day's
    # opening.
    closing_inches: Mapped[float | None] = mapped_column(Float, nullable=True)
    closing_gallons: Mapped[float | None] = mapped_column(
        Float, nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "fuel_day_id", "grade_id", name="uq_retail_fuel_day_line",
        ),
    )

    fuel_day: Mapped[FuelDay] = relationship(
        "FuelDay", back_populates="lines",
    )


class FuelInvoice(Base):
    """A fuel delivery's invoice from the jobber (owner, 2026-12-15;
    the old back office's Fuel Invoices). The store types the invoice's
    lines, one per tank grade: net gallons and that grade's amount. No
    freight / tax / fee breakdown: the owner chose the total ("fees alag
    dikhane ki zarurat q ha? total amount likh den gay"). The invoice
    total is its lines added; cost per gallon is a line's amount over
    its gallons. An invoice's gallons are the Fuel book's Delivered for
    its date, unless a person typed another number there."""

    __tablename__ = "retail_fuel_invoice"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    payee: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    invoice_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    # The bill of lading number on the delivery.
    bol_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now,
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )

    lines: Mapped[list[FuelInvoiceLine]] = relationship(
        "FuelInvoiceLine", back_populates="invoice",
        cascade="all, delete-orphan", order_by="FuelInvoiceLine.id",
    )


class FuelInvoiceLine(Base):
    """One tank grade on an invoice: net gallons delivered and what
    they cost (cents)."""

    __tablename__ = "retail_fuel_invoice_line"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    invoice_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_invoice.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    grade_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_grade.id"), nullable=False,
        index=True,
    )
    net_gallons: Mapped[float] = mapped_column(Float, nullable=False)
    amount_cents: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0,
    )

    invoice: Mapped[FuelInvoice] = relationship(
        "FuelInvoice", back_populates="lines",
    )


class FuelCardFee(Base):
    """A fee the jobber takes on the card money it holds (owner,
    2026-12-15): either on one day's card row (``code`` = the register's
    payment number; an empty box is 0) or a fee of its own (``code``
    NULL, e.g. a monthly fee). Rows exist only where a fee was typed."""

    __tablename__ = "retail_fuel_card_fee"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    day: Mapped[date] = mapped_column(Date, nullable=False)
    # The register's payment number; NULL = a fee of its own.
    code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fee_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    note: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now,
    )


class FuelPayment(Base):
    """A payment settling the store's account with the jobber: the
    invoices it pays (+), the card money it takes back (−) and fees.
    ``amount_cents`` is what changed hands (invoices − cards); each
    settled item is a ``FuelPaymentItem``."""

    __tablename__ = "retail_fuel_payment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    pay_date: Mapped[date] = mapped_column(Date, nullable=False)
    payee: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    ref_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    bank: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utc_now)
    updated_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("tenancy_user.id"), nullable=True,
    )

    items: Mapped[list[FuelPaymentItem]] = relationship(
        "FuelPaymentItem", back_populates="payment",
        cascade="all, delete-orphan", order_by="FuelPaymentItem.id",
    )


class FuelPaymentItem(Base):
    """One thing a payment settled: an invoice, one day's card row
    (day + payment number) or a fee of its own. ``amount_cents`` is
    what it counted for, signed (an invoice +, card money −)."""

    __tablename__ = "retail_fuel_payment_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True,
    )
    payment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retail_fuel_payment.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # "invoice" | "card" | "fee"
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    invoice_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("retail_fuel_invoice.id"), nullable=True, index=True,
    )
    day: Mapped[date | None] = mapped_column(Date, nullable=True)
    code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fee_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("retail_fuel_card_fee.id"), nullable=True,
    )
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    payment: Mapped[FuelPayment] = relationship(
        "FuelPayment", back_populates="items",
    )


__all__ = [
    "BLEND", "FuelBlendPart", "FuelCardFee", "FuelDay", "FuelDayLine",
    "FuelGrade", "FuelInvoice", "FuelInvoiceLine", "FuelPayment",
    "FuelPaymentItem", "GRADE_KINDS", "TANK",
]
