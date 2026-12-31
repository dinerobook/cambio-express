"""Batches — Models.

* ``ACHBatch`` — one ACH withdrawal that settles a day's transfers
                 with a money-transfer company.
* ``ACHSchedule`` — a company's ACH calendar (which bank day takes
                 each sales day) for the opt-in auto-reconcile
                 (``ach_auto_reconcile``, Batches CLAUDE.md).
* ``ACHPull`` — one scheduled pull DineroBook matched (or tried to)
                 against the bank feed, linked to the ``ACHBatch`` it
                 made.

``Transfer`` is re-exported from ``api/Modules/Transfers/Models`` so
existing ``from api.Modules.Batches.Models import Transfer`` call
sites keep working.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Integer,
    String, Text, UniqueConstraint, func,
)
from sqlalchemy.orm import Session

from api.Core.Database import Base
from api.Core.Money import to_cents, to_dollars
from api.Core.Clock import utc_now


class ACHBatch(Base):
    __tablename__ = "msb_ach_batch"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False)
    ach_date       = Column(Date, nullable=False)
    company        = Column(String(30), nullable=False)
    batch_ref      = Column(String(60), nullable=False)
    # Integer cents (P0-3) — dollar view via the @property below.
    ach_amount_cents = Column(BigInteger, nullable=False, default=0)
    transfer_dates = Column(String(60), default="")
    status         = Column(String(30), default="Pending")
    reconciled     = Column(Boolean, default=False)
    notes          = Column(String(255), default="")
    created_at     = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "batch_ref"),)

    @property
    def ach_amount(self) -> float:
        return to_dollars(self.ach_amount_cents)  # type: ignore[arg-type]

    @ach_amount.setter
    def ach_amount(self, dollars: object) -> None:
        self.ach_amount_cents = to_cents(dollars)  # type: ignore[assignment]

    @property
    def transfers_total_cents(self) -> int:
        """Sum of what the ACH actually debits, in exact cents:
        send amount + federal tax. The store fee stays with the
        store, so it's excluded from this total, and so is a payout
        linked to the batch (cash the store paid out, not money the
        ACH settles for a send)."""
        # Lazy import to avoid Transfer ↔ ACHBatch module-import cycle.
        from api.Modules.Transfers.Models import Transfer
        s = Session.object_session(self)
        if s is None:
            return 0
        v = (s.query(
                func.coalesce(func.sum(Transfer.send_amount_cents), 0)
              + func.coalesce(func.sum(Transfer.federal_tax_cents), 0))
             .filter_by(store_id=self.store_id, batch_id=self.batch_ref)
             .filter(Transfer.status != "Cancelled", Transfer.is_send)
             .scalar())
        return int(v or 0)

    @property
    def transfers_total(self) -> float:
        return to_dollars(self.transfers_total_cents)

    @property
    def credit_cents(self) -> int:
        """Credits this ACH carries: the debit card sends and payouts
        of the company's previous batch (Services/batches.py)."""
        from api.Modules.Batches.Services.batches import credits_for_store
        s = Session.object_session(self)
        if s is None or self.id is None:
            return 0
        credit = credits_for_store(s, int(self.store_id)).get(int(self.id))
        return credit.credit_cents if credit else 0

    @property
    def variance_cents(self) -> int:
        return (int(self.ach_amount_cents or 0) - self.transfers_total_cents
                + self.credit_cents)

    @property
    def variance(self) -> float:
        """Against the linked sends only. A screen shows
        ``BatchSummary.variance``: a batch the ACH auto-reconcile made
        expects its pull, worked out from the daily book."""
        return to_dollars(self.variance_cents)

    @property
    def transfer_count(self) -> int:
        from api.Modules.Transfers.Models import Transfer
        s = Session.object_session(self)
        if s is None:
            return 0
        return int(s.query(Transfer).filter_by(
            store_id=self.store_id, batch_id=self.batch_ref,
        ).filter(Transfer.status != "Cancelled", Transfer.is_send).count())


class ACHSchedule(Base):
    """A company's ACH calendar for one stream (transfers or money
    orders), set up once by the store (owner, 2026-12-14).

    ``pull_days`` has seven characters, Monday first: character ``i``
    is the weekday (``0`` Monday … ``6`` Sunday) of the bank day that
    takes sales weekday ``i``, or ``-`` when that day is never pulled.
    ``parts`` is the comma list of daily book figures the pull is made
    of (``Services/ach_auto.py::PARTS``). Reading only: nothing here
    ever writes the daily book."""
    __tablename__ = "msb_ach_schedule"
    id               = Column(Integer, primary_key=True)
    store_id         = Column(Integer, ForeignKey("tenancy_store.id"),
                              nullable=False, index=True)
    company          = Column(String(40), nullable=False)
    stream           = Column(String(20), nullable=False, default="transfers")
    pull_days        = Column(String(7), nullable=False, default="-------")
    bank_words       = Column(String(60), nullable=False, default="")
    parts            = Column(String(200), nullable=False, default="")
    tolerance_cents  = Column(BigInteger, nullable=False, default=0)
    starts_on        = Column(Date, nullable=False)
    active           = Column(Boolean, nullable=False, default=True)
    # The sales days a person says another pull took (a holiday made
    # the company late): "<sales day>:<scheduled run>", comma-separated.
    # NULL = every day goes where ``pull_days`` says.
    moved_days       = Column(Text, nullable=True)
    created_at       = Column(DateTime, default=utc_now)
    updated_at       = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint("store_id", "company", "stream",
                         name="uq_msb_ach_schedule_company_stream"),
    )


class ACHPull(Base):
    """One scheduled pull of one company's stream: the bank day it was
    due, the sales days it takes, and what DineroBook found.

    ``state``:
      * ``reconciled`` — the bank row equals the expected pull (within
        the allowed difference); linked by itself or by a person.
      * ``accepted``   — a person accepted a different bank amount,
        with a note.
      * ``review``     — something needs a person: the amount is off,
        several rows fit, or a person unmatched it.

    A pull that has not reached the bank is not stored (worked out
    live). ``batch_id`` / ``bank_transaction_id`` carry no database
    foreign key on purpose (same as ``bank_daily_match``): the
    service drops the link itself. ``bank_tag_set`` says DineroBook
    put the "MT ACH" tag on the bank row, so unmatching takes off
    only its own tag. ``expected_cents`` is the expected pull frozen
    when it was reconciled, so a later edit of a covered day shows."""
    __tablename__ = "msb_ach_pull"
    id                  = Column(Integer, primary_key=True)
    store_id            = Column(Integer, ForeignKey("tenancy_store.id"),
                                 nullable=False, index=True)
    company             = Column(String(40), nullable=False)
    stream              = Column(String(20), nullable=False)
    scheduled_on        = Column(Date, nullable=False)
    covered_days        = Column(String(120), nullable=False, default="")
    expected_cents      = Column(BigInteger, nullable=False, default=0)
    batch_id            = Column(Integer, nullable=True, index=True)
    bank_transaction_id = Column(Integer, nullable=True, index=True)
    bank_tag_set        = Column(Boolean, nullable=False, default=False)
    state               = Column(String(20), nullable=False, default="review")
    method              = Column(String(20), nullable=False, default="auto")
    note                = Column(String(255), nullable=False, default="")
    rejected_bank_ids   = Column(String(255), nullable=False, default="")
    matched_at          = Column(DateTime, nullable=True)
    matched_by          = Column(Integer, nullable=True)
    created_at          = Column(DateTime, default=utc_now)
    # An accepted pull that is off: the P&L line the difference goes
    # on (a `pl_*` bank category, Batches CLAUDE.md "On the P&L") and
    # its size, frozen on Accept. NULL = not P&L money.
    pl_slug             = Column(String(40), nullable=True)
    pl_cents            = Column(BigInteger, nullable=True)
    # Whose batch ``batch_id`` is. NULL = DineroBook made it; "typed" /
    # "typed_cleared" = a person typed it (the second: the bank row
    # cleared it); "edited" = DineroBook made it and a person changed
    # it. Only a NULL one is ever rewritten or deleted.
    batch_origin        = Column(String(20), nullable=True)
    __table_args__ = (
        UniqueConstraint("store_id", "company", "stream", "scheduled_on",
                         name="uq_msb_ach_pull_scheduled"),
    )


# Re-export Transfer so existing
# ``from api.Modules.Batches.Models import Transfer`` keeps working.
def __getattr__(name: str) -> Any:
    # Lazy fallthrough avoids the Batches ↔ Transfers module cycle
    # at import time. Only fires the first time ``Transfer`` is
    # looked up on this module.
    if name == "Transfer":
        from api.Modules.Transfers.Models import Transfer as _T
        globals()["Transfer"] = _T
        return _T
    raise AttributeError(name)


__all__ = ["ACHBatch", "ACHPull", "ACHSchedule", "Transfer"]
