"""Transfers — Models.

* ``Transfer`` — one row per remittance / bill payment / top-up
                 logged by a cashier. The core revenue-bearing
                 entity.

Re-exports of ``ACHBatch``, ``Customer``, ``Store``, ``User`` cover
the Transfers services' existing import surface.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, ForeignKey, Index, Integer, String,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Money import to_cents, to_dollars
from api.Core.Clock import utc_now

# The service type of a payout: the store hands cash to a recipient
# for the company instead of taking cash in. Lives here (not in
# Services/tax.py) so every module that sums transfer volume can
# filter on ``Transfer.is_send`` without importing the tax rules.
PAYOUT_SERVICE = "Payout"

# How the customer paid for a send. ``None`` on the column (every row
# saved before debit card existed) reads as cash.
PAYMENT_CASH = "cash"
PAYMENT_DEBIT_CARD = "debit_card"
PAYMENT_METHODS: tuple[str, ...] = (PAYMENT_CASH, PAYMENT_DEBIT_CARD)

# Transfer statuses that never count as volume: dashboards, BI, the
# tax pack, daily-summary emails and the reports all leave them out.
# BOTH spellings of cancel are listed on purpose. The app writes
# "Cancelled" (two L) — see EditTransfer.tsx and INVARIANTS.md — but
# this list once shipped with only the one-L "Canceled", so for a long
# time no caller excluded a cancelled transfer. Keeping the one-L form
# covers any row written while it was the only value tested for. Do
# not "tidy" either spelling away;
# tests/Modules/Transfers/test_transfer_exclusion_spelling.py pins both.
EXCLUDED_TRANSFER_STATUSES: list[str] = ["Cancelled", "Canceled", "Rejected"]


class Transfer(Base):
    __tablename__ = "msb_transfer"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False)
    created_by     = Column(Integer, ForeignKey("tenancy_user.id"))
    # Linked to Customer for returning-customer autofill. Nullable so
    # legacy transfers stay valid.
    customer_id    = Column(Integer, ForeignKey("msb_customer.id"), nullable=True)
    send_date      = Column(Date, nullable=False)
    company        = Column(String(30), nullable=False)
    # Service performed for the customer. Money Transfer is the
    # historical default — we still apply ``Store.federal_tax_rate``
    # to it. Bill Payment, Top Up, and Recharge are non-remittance
    # services that the cashier also runs through the same companies,
    # but the federal tax doesn't apply (no ACH withdrawal that would
    # carry it). Server-side tax math in new_transfer / edit_transfer
    # is the gate, not this column.
    service_type   = Column(String(30), default="Money Transfer", nullable=False)
    # How the customer paid: "cash" or "debit_card" (on the company's
    # card terminal, so no cash reached the drawer). NULL on rows saved
    # before the column existed = cash. A payout is always cash.
    payment_method = Column(String(20), nullable=True)
    sender_name    = Column(String(120), nullable=False)
    # Money is stored as INTEGER CENTS (P0-3 — exact math; see
    # api/Core/Money.py). The dollar-named @property pairs below
    # keep Python readers/writers and ORM kwargs speaking dollars;
    # SQL expressions must use the _cents columns explicitly.
    send_amount_cents = Column(BigInteger, nullable=False, default=0)
    fee_cents         = Column(BigInteger, default=0)
    # Federal tax (e.g. 1%) the customer pays on the send amount.
    # Tracked separately from ``fee`` because it leaves the store
    # with the ACH withdrawal — it's not store revenue.
    federal_tax_cents = Column(BigInteger, default=0)
    commission_cents  = Column(BigInteger, default=0)
    recipient_name = Column(String(120), default="")
    country        = Column(String(60), default="")
    recipient_phone= Column(String(40), default="")
    # Sender snapshot: a copy of Customer fields at transfer time.
    # The canonical source of truth is the linked Customer row so
    # updates flow both ways — we mirror here so old transfers still
    # display even after a customer edits their info or the Customer
    # row is deleted.
    sender_phone        = Column(String(40), default="")
    sender_phone_country= Column(String(8),  default="")
    sender_address      = Column(String(255), default="")
    sender_dob          = Column(Date, nullable=True)
    confirm_number = Column(String(60), default="")
    status         = Column(String(30), default="Sent")
    status_notes   = Column(String(255), default="")
    batch_id       = Column(String(60), default="")
    internal_notes = Column(String(255), default="")
    # Processed-by attribution (separate from the login user under
    # ``created_by``): ``employee_id`` links to the store's
    # named-employee roster for analytics; ``employee_name`` is the
    # string snapshot captured at save-time so historical transfers
    # display the correct name forever — even if the roster row is
    # later deactivated, renamed, or deleted.
    employee_id    = Column(Integer, ForeignKey("tenancy_store_employee.id"), nullable=True)
    employee_name  = Column(String(120), default="")
    created_at     = Column(DateTime, default=utc_now)
    updated_at     = Column(DateTime, default=utc_now)
    # Idempotency key the New Transfer form sends once per form
    # (``Idempotency-Key`` header). A repeat create with the same
    # key in the same store returns this row instead of logging a
    # duplicate. NULL for every row saved without a key.
    client_request_id = Column(String(64), nullable=True)
    creator        = relationship("User", foreign_keys=[created_by])
    employee       = relationship("StoreEmployee", foreign_keys=[employee_id])
    # Indexes for the hot-path queries:
    # • (store_id, send_date)   the period filter every Reports aggregator uses
    # • customer_id             the umbrella-customer + new-vs-returning lookup
    # • created_by              the sales-by-employee + employee-activity reports
    # • status                  the active-vs-cancelled filter on every list view
    # • confirm_number          the transfers-list "look up by confirmation #" search
    # • (store_id, client_request_id) UNIQUE — one transfer per form save
    __table_args__ = (
        Index("ix_msb_transfer_store_send_date", "store_id", "send_date"),
        Index("ix_msb_transfer_customer_id",    "customer_id"),
        Index("ix_msb_transfer_created_by",     "created_by"),
        Index("ix_msb_transfer_status",         "status"),
        Index("ix_msb_transfer_confirm_number", "confirm_number"),
        Index(
            "ux_msb_transfer_store_client_request_id",
            "store_id", "client_request_id", unique=True,
        ),
    )

    # ── Dollar views over the cents columns ────────────────
    # Getter returns dollars, setter accepts dollars — so ORM
    # kwargs (Transfer(send_amount=25.0)) and every Python call
    # site keep their existing contract while the stored value
    # is exact integer cents.

    @property
    def send_amount(self) -> float:
        return to_dollars(self.send_amount_cents)  # type: ignore[arg-type]

    @send_amount.setter
    def send_amount(self, dollars: object) -> None:
        self.send_amount_cents = to_cents(dollars)  # type: ignore[assignment]

    @property
    def fee(self) -> float:
        return to_dollars(self.fee_cents)  # type: ignore[arg-type]

    @fee.setter
    def fee(self, dollars: object) -> None:
        self.fee_cents = to_cents(dollars)  # type: ignore[assignment]

    @property
    def federal_tax(self) -> float:
        return to_dollars(self.federal_tax_cents)  # type: ignore[arg-type]

    @federal_tax.setter
    def federal_tax(self, dollars: object) -> None:
        self.federal_tax_cents = to_cents(dollars)  # type: ignore[assignment]

    @property
    def commission(self) -> float:
        return to_dollars(self.commission_cents)  # type: ignore[arg-type]

    @commission.setter
    def commission(self, dollars: object) -> None:
        self.commission_cents = to_cents(dollars)  # type: ignore[assignment]

    @hybrid_property
    def is_send(self) -> bool:
        """True for everything but a payout. Sums of transfer VOLUME
        (dashboards, sales reports, batch totals) filter on this so a
        payout is never counted as money sent."""
        return bool(self.service_type != PAYOUT_SERVICE)

    @is_send.inplace.expression
    @classmethod
    def _is_send_expression(cls) -> ColumnElement[bool]:
        return cls.service_type != PAYOUT_SERVICE

    @property
    def is_payout(self) -> bool:
        return bool(self.service_type == PAYOUT_SERVICE)

    @property
    def is_debit_card(self) -> bool:
        return bool(self.payment_method == PAYMENT_DEBIT_CARD)

    @property
    def paid_by(self) -> str:
        """Display label for the payment method, NULL read as cash —
        what the audit diff compares, so an edit of a row saved
        before the column existed doesn't log "— → cash"."""
        return "Debit card" if self.is_debit_card else "Cash"

    @property
    def total_collected_cents(self) -> int:
        """What the customer actually handed over, in exact cents:
        send amount + store fee + federal tax."""
        return int(
            (self.send_amount_cents or 0)
            + (self.fee_cents or 0)
            + (self.federal_tax_cents or 0)
        )

    @property
    def total_collected(self) -> float:
        """Dollar view of ``total_collected_cents``."""
        return to_dollars(self.total_collected_cents)


# Re-export the surrounding entities the Transfers services touch.
from api.Modules.Batches.Models import ACHBatch  # noqa: E402
from api.Modules.Customers.Models import Customer  # noqa: E402
from api.Modules.Tenancy.Models import Store, User  # noqa: E402


__all__ = [
    "ACHBatch", "Customer", "EXCLUDED_TRANSFER_STATUSES", "PAYMENT_CASH", "PAYMENT_DEBIT_CARD",
    "PAYMENT_METHODS", "PAYOUT_SERVICE", "Store", "Transfer", "User",
]
