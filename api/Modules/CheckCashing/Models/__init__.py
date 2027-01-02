"""Check cashing — Models.

A standalone module (owner, 2026-11-07): it keeps its own customers,
companies and settings and touches no other part of the software —
not the daily book, the monthly P&L, Returned checks or the Transfers
customer list. Connections come later, as a separate decision.

Behind the opt-in ``check_desk`` feature flag (off until a store is
switched on). See this module's ``INVARIANTS.md``.

* ``CheckCashingSettings`` — one row per store: the default fee, the
  optional base charge and what an expired ID does.
* ``CheckCustomer``        — a person who cashes checks. Pinned to the
  store that added them, shared across that store's owner umbrella.
* ``CheckCustomerId``      — one identity document of a customer (a
  driver license, a passport…). A customer always has at least one.
* ``CheckCompany``         — whoever wrote the check (an employer, a
  government agency…), found by its routing + account numbers.
  Shared across the owner umbrella like customers.
* ``CashedCheck``          — one check brought to the counter: cashed,
  not accepted ("declined") or voided later. Belongs to the store that
  took it, on that store's day.
* ``CheckDevice``          — the one computer a store has activated for
  check cashing (owner, 2026-11-09). Only a hash of the key the
  browser holds is stored; a switched-off computer keeps its row.
* ``CheckPicture``         — a picture: the front or back of a check,
  the front or back of an ID, or the customer's photo. The server
  re-encodes every picture (JPEG, no metadata, size-capped) and keeps
  the bytes in the row for the pilot (owner, 2026-11-09: pictures in
  the cloud until the scanner program can keep them on the store PC).
* ``BadCheck``             — a cashed check the bank sent back (no
  funds, stopped, fraud…): what the customer owes, open until paid
  back or written off. One per cashed check, at the store that cashed
  it.
* ``BadCheckPayment``      — money the customer brought back against a
  bad check, at any store of the owner.
* ``CtrReport``            — a Currency Transaction Report: one
  customer's cash on one business day over the line, until a manager
  saves FinCEN's BSA ID for it.
* ``OfacList`` / ``OfacEntry`` — the Treasury's sanctions list (SDN), one
  copy for the whole platform, refreshed by itself.
* ``OfacDecision``         — a manager's answer to "is this customer or
  company the one on the list?", kept as the store's record.

Money is integer cents. A percent fee is stored in basis points
(1% = 100), so ``fee_value`` is cents for a ``flat`` fee and basis
points for a ``percent`` fee; ``fee_kind`` NULL = no own fee.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, ForeignKey, Integer,
    LargeBinary, String, Text, UniqueConstraint,
)
from sqlalchemy.sql.expression import false as sa_false
from sqlalchemy.orm import deferred, relationship

from api.Core.Clock import utc_now
from api.Core.Database import Base

# Stored values. The SPA shows them through label helpers.
FEE_KINDS = ("percent", "flat")
PARTY_STATUSES = ("normal", "trusted", "blocked")
EXPIRED_ID_MODES = ("warn", "block")
CHECK_STATUSES = ("cashed", "declined", "voided")
# What a picture shows. Check pictures belong to a cashed check, ID
# pictures to one of a customer's IDs, the photo to the customer.
PICTURE_KINDS = ("check_front", "check_back", "id_front", "id_back", "photo")
CHECK_PICTURE_KINDS = ("check_front", "check_back")
ID_PICTURE_KINDS = ("id_front", "id_back")
# Why the bank sent a check back, and where a bad check stands.
BAD_CHECK_REASONS = ("nsf", "closed_account", "stop_payment", "fraud", "other")
BAD_CHECK_STATUSES = ("open", "paid", "written_off")
# Currency Transaction Reports (PR 6a). ``ctr`` = over $10,000 in a
# business day; ``gto`` = $1,000 to $10,000 under FinCEN's Southwest
# Border order. Where one stands: to file, filed (BSA ID saved), or
# not needed any more (a same-day void took the day under the line).
CTR_KINDS = ("ctr", "gto")
CTR_STATUSES = ("to_file", "filed", "not_needed")
# A manager's answer to a name on the OFAC list.
OFAC_DECISIONS = ("not_same", "same")
TIN_TYPES = ("ssn", "itin", "foreign")
GENDERS = ("male", "female", "unknown")
ID_TYPES = (
    "drivers_license", "state_id", "passport", "matricula",
    "military_id", "other",
)


class CheckCashingSettings(Base):
    __tablename__ = "msb_check_settings"
    id                    = Column(Integer, primary_key=True)
    store_id              = Column(
        Integer, ForeignKey("tenancy_store.id"), nullable=False,
        unique=True, index=True,
    )
    default_fee_kind      = Column(String(10), nullable=False, default="percent")
    default_fee_value     = Column(BigInteger, nullable=False, default=0)
    # Base charge: a check under ``base_charge_under_cents`` pays at
    # least ``base_charge_cents``. Either NULL = no base charge.
    base_charge_cents       = Column(BigInteger, nullable=True)
    base_charge_under_cents = Column(BigInteger, nullable=True)
    # What an expired ID does at Cash a check: warn (default) or block.
    expired_id_mode       = Column(String(10), nullable=False, default="warn")
    updated_by            = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    updated_at            = Column(DateTime, default=utc_now, onupdate=utc_now)
    # (PR 2, added last so the table matches the migrations.)
    # Most one customer may cash in a store day across the owner's
    # stores; above it a manager must approve. NULL = no limit.
    daily_limit_cents     = Column(BigInteger, nullable=True)
    # (PR 6a, CTR.) The business as FinCEN knows it: the CTR's filer
    # and transaction location. Blank until an Admin fills them in;
    # the CTR page says what is missing. ``ein`` is 9 digits; stores
    # of one owner with the same EIN add a customer's cash together.
    legal_name            = Column(String(150), nullable=False, default="", server_default="")
    ein                   = Column(String(9), nullable=False, default="", server_default="")
    street                = Column(String(100), nullable=False, default="", server_default="")
    city                  = Column(String(50), nullable=False, default="", server_default="")
    state                 = Column(String(2), nullable=False, default="", server_default="")
    zip_code              = Column(String(9), nullable=False, default="", server_default="")
    contact_name          = Column(String(100), nullable=False, default="", server_default="")
    contact_phone         = Column(String(16), nullable=False, default="", server_default="")
    msb_registration      = Column(String(30), nullable=False, default="", server_default="")
    # Southwest Border Geographic Targeting Order: cash from $1,000 is
    # reported too (FinCEN, MSBs in named counties). Off by default.
    gto_enabled           = Column(Boolean, nullable=False, default=False, server_default=sa_false())
    # Compare customers and companies with the OFAC list at Cash a
    # check. Off until an Admin turns it on.
    ofac_enabled          = Column(Boolean, nullable=False, default=False, server_default=sa_false())


class CheckCustomer(Base):
    __tablename__ = "msb_check_customer"
    id            = Column(Integer, primary_key=True)
    store_id      = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    full_name     = Column(String(120), nullable=False)
    dob           = Column(Date, nullable=True)
    phone_country = Column(String(8), nullable=False, default="+1")
    phone_number  = Column(String(40), nullable=False, default="")
    address       = Column(String(255), nullable=False, default="")
    status        = Column(String(10), nullable=False, default="normal")
    status_reason = Column(String(255), nullable=False, default="")
    fee_kind      = Column(String(10), nullable=True)
    fee_value     = Column(BigInteger, nullable=True)
    notes         = Column(Text, nullable=False, default="")
    created_by    = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at    = Column(DateTime, default=utc_now)
    updated_at    = Column(DateTime, default=utc_now, onupdate=utc_now)

    # (PR 6a, CTR.) What a Currency Transaction Report asks about
    # the person. ``address`` above is the street line. The SSN / ITIN
    # is stored encrypted (``Services/pii.py``) with its last four
    # digits beside it for the masked view; never in a log or a CSV.
    tin_type      = Column(String(10), nullable=False, default="", server_default="")
    tin_encrypted = Column(Text, nullable=False, default="", server_default="")
    tin_last4     = Column(String(4), nullable=False, default="", server_default="")
    occupation    = Column(String(50), nullable=False, default="", server_default="")
    city          = Column(String(50), nullable=False, default="", server_default="")
    state         = Column(String(3), nullable=False, default="", server_default="")
    zip_code      = Column(String(9), nullable=False, default="", server_default="")
    country       = Column(String(2), nullable=False, default="US", server_default="US")
    gender        = Column(String(10), nullable=False, default="", server_default="")

    ids = relationship(
        "CheckCustomerId", back_populates="customer",
        order_by="CheckCustomerId.id", cascade="all, delete-orphan",
    )


class CheckCustomerId(Base):
    __tablename__ = "msb_check_customer_id"
    id          = Column(Integer, primary_key=True)
    # The customer's home store, copied so the retention purge can
    # walk this table by ``store_id`` like every other per-store row.
    store_id    = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    customer_id = Column(
        Integer, ForeignKey("msb_check_customer.id"), nullable=False, index=True,
    )
    id_type     = Column(String(20), nullable=False)
    id_number   = Column(String(60), nullable=False)
    # Issuing state or country ("TX", "Mexico").
    issuer      = Column(String(60), nullable=False, default="")
    expires_on  = Column(Date, nullable=True)
    created_at  = Column(DateTime, default=utc_now)

    customer = relationship("CheckCustomer", back_populates="ids")


class CheckCompany(Base):
    __tablename__ = "msb_check_company"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name           = Column(String(160), nullable=False)
    # From the MICR line: 9-digit ABA routing number + the payer's
    # account number. Together they identify the company.
    routing_number = Column(String(9), nullable=False, default="", index=True)
    account_number = Column(String(20), nullable=False, default="")
    address        = Column(String(255), nullable=False, default="")
    phone          = Column(String(40), nullable=False, default="")
    status         = Column(String(10), nullable=False, default="normal")
    status_reason  = Column(String(255), nullable=False, default="")
    fee_kind       = Column(String(10), nullable=True)
    fee_value      = Column(BigInteger, nullable=True)
    notes          = Column(Text, nullable=False, default="")
    created_by     = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at     = Column(DateTime, default=utc_now)
    updated_at     = Column(DateTime, default=utc_now, onupdate=utc_now)


class CashedCheck(Base):
    __tablename__ = "msb_cashed_check"
    id                 = Column(Integer, primary_key=True)
    # The store that took the check, and its business day there.
    store_id           = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    store_day          = Column(Date, nullable=False, index=True)
    customer_id        = Column(
        Integer, ForeignKey("msb_check_customer.id"), nullable=False, index=True,
    )
    company_id         = Column(
        Integer, ForeignKey("msb_check_company.id"), nullable=False, index=True,
    )
    check_number       = Column(String(20), nullable=False, default="")
    check_date         = Column(Date, nullable=True)
    amount_cents       = Column(BigInteger, nullable=False)
    # The fee rule that applied (see ``CheckCashingSettings``) and the
    # fee it gave, then the fee actually charged (the cashier may
    # change it) and the cash handed over.
    fee_kind           = Column(String(10), nullable=True)
    fee_value          = Column(BigInteger, nullable=True)
    fee_suggested_cents = Column(BigInteger, nullable=False, default=0)
    fee_cents          = Column(BigInteger, nullable=False, default=0)
    cash_cents         = Column(BigInteger, nullable=False, default=0)
    # The bottom line of the check as read or typed.
    micr               = Column(String(120), nullable=False, default="")
    status             = Column(String(10), nullable=False, default="cashed")
    # Why it was not accepted.
    reason             = Column(String(255), nullable=False, default="")
    # Warnings the cashier saw and went past, comma-separated codes;
    # ``approved_by`` is the manager when one of them needed approval.
    warnings           = Column(String(255), nullable=False, default="")
    approved_by        = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_by         = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at         = Column(DateTime, default=utc_now)
    voided_by          = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    voided_at          = Column(DateTime, nullable=True)
    void_reason        = Column(String(255), nullable=False, default="")
    # How fresh our OFAC list was when the names were compared with it;
    # NULL = not compared (the check was off, or no list yet).
    ofac_list_at       = Column(DateTime, nullable=True)

    customer = relationship("CheckCustomer")
    company = relationship("CheckCompany")


class CheckDevice(Base):
    __tablename__ = "msb_check_device"
    id           = Column(Integer, primary_key=True)
    store_id     = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # The Admin's name for the computer ("Front counter").
    name         = Column(String(60), nullable=False, default="")
    # sha256 of the key in the httpOnly cookie of a computer activated
    # in a plain browser, before the Windows app (public_key NULL).
    token_hash   = Column(String(64), nullable=False, unique=True, index=True)
    created_by   = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at   = Column(DateTime, default=utc_now)
    last_seen_at = Column(DateTime, nullable=True)
    # Set when another computer is activated or an Admin switches it off.
    revoked_at   = Column(DateTime, nullable=True)
    revoked_by   = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    # The public half (base64 SubjectPublicKeyInfo) of the key the Check
    # Desk Windows app keeps in this computer's security chip.
    public_key   = Column(String(255), nullable=True)
    # The platform let the store move once more within MOVE_EVERY.
    move_allowed_at = Column(DateTime, nullable=True)


class CheckPicture(Base):
    __tablename__ = "msb_check_picture"
    id               = Column(Integer, primary_key=True)
    # The store whose computer took the picture (a customer's pictures
    # move with the customer when the purge rehomes it).
    store_id         = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    kind             = Column(String(20), nullable=False)
    # Exactly one owner, set by kind; a check picture is uploaded first
    # and joins its check when the check is saved.
    cashed_check_id  = Column(
        Integer, ForeignKey("msb_cashed_check.id"), nullable=True, index=True,
    )
    customer_id      = Column(
        Integer, ForeignKey("msb_check_customer.id"), nullable=True, index=True,
    )
    customer_id_doc_id = Column(
        Integer, ForeignKey("msb_check_customer_id.id"), nullable=True, index=True,
    )
    mime             = Column(String(20), nullable=False, default="image/jpeg")
    width            = Column(Integer, nullable=False, default=0)
    height           = Column(Integer, nullable=False, default=0)
    size_bytes       = Column(Integer, nullable=False, default=0)
    sha256           = Column(String(64), nullable=False, default="")
    # Loaded only when the picture itself is asked for.
    data             = deferred(Column(LargeBinary, nullable=False))
    created_by       = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at       = Column(DateTime, default=utc_now)
    # Set when a newer picture of the same kind takes its place.
    replaced_at      = Column(DateTime, nullable=True)


class BadCheck(Base):
    __tablename__ = "msb_bad_check"
    id                = Column(Integer, primary_key=True)
    # The store that cashed the check (always the check's own store).
    store_id          = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    cashed_check_id   = Column(
        Integer, ForeignKey("msb_cashed_check.id"), nullable=False, unique=True,
        index=True,
    )
    reason            = Column(String(20), nullable=False, default="nsf")
    # The store day the bank's notice came in.
    returned_on       = Column(Date, nullable=False)
    # The returned-check fee the customer is charged on top of the check.
    fee_cents         = Column(BigInteger, nullable=False, default=0)
    # The check's amount + that fee; paybacks bring it down to zero.
    owed_cents        = Column(BigInteger, nullable=False, default=0)
    paid_cents        = Column(BigInteger, nullable=False, default=0)
    status            = Column(String(12), nullable=False, default="open", index=True)
    note              = Column(String(255), nullable=False, default="")
    created_by        = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at        = Column(DateTime, default=utc_now)
    # Set when the balance reaches zero or a manager writes it off.
    closed_at         = Column(DateTime, nullable=True)
    written_off_by    = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    write_off_note    = Column(String(255), nullable=False, default="")

    check = relationship("CashedCheck")
    payments = relationship(
        "BadCheckPayment", order_by="BadCheckPayment.id",
        back_populates="bad_check",
    )


class BadCheckPayment(Base):
    __tablename__ = "msb_bad_check_payment"
    id           = Column(Integer, primary_key=True)
    bad_check_id = Column(
        Integer, ForeignKey("msb_bad_check.id"), nullable=False, index=True,
    )
    # The store that took the money (any store of the owner).
    store_id     = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    paid_on      = Column(Date, nullable=False)
    amount_cents = Column(BigInteger, nullable=False)
    note         = Column(String(255), nullable=False, default="")
    created_by   = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at   = Column(DateTime, default=utc_now)

    bad_check = relationship("BadCheck", back_populates="payments")


class CtrReport(Base):
    """One Currency Transaction Report: a customer's cash on one
    business day across the owner's stores that share an EIN. Opened
    by the cashing that takes the day over the line; kept in step by
    every cashing and void that day (``Services/ctr.py``, the only
    writer). ``store_id`` is the store where it was opened."""

    __tablename__ = "msb_check_ctr"
    __table_args__ = (
        UniqueConstraint("customer_id", "store_day", "ein", name="uq_msb_check_ctr_day"),
    )
    id            = Column(Integer, primary_key=True)
    store_id      = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    customer_id   = Column(
        Integer, ForeignKey("msb_check_customer.id"), nullable=False, index=True,
    )
    store_day     = Column(Date, nullable=False, index=True)
    # The filer's EIN when the report was opened ("" when not set yet).
    ein           = Column(String(9), nullable=False, default="")
    kind          = Column(String(4), nullable=False, default="ctr")
    cash_cents    = Column(BigInteger, nullable=False, default=0)
    check_count   = Column(Integer, nullable=False, default=0)
    status        = Column(String(12), nullable=False, default="to_file", index=True)
    due_on        = Column(Date, nullable=False)
    # FinCEN's 14-digit BSA ID, typed by the manager who filed it.
    bsa_id        = Column(String(14), nullable=False, default="")
    filed_on      = Column(Date, nullable=True)
    filed_by      = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at    = Column(DateTime, default=utc_now)
    updated_at    = Column(DateTime, default=utc_now, onupdate=utc_now)

    customer = relationship("CheckCustomer")


class OfacList(Base):
    """The one row (id 1) that says which copy of the sanctions list we
    hold. ``Services/ofac_list.py`` is the only writer."""

    __tablename__ = "msb_ofac_list"
    id          = Column(Integer, primary_key=True)
    # sha256 of the files; "" until the first copy is in.
    digest      = Column(String(64), nullable=False, default="", server_default="")
    entry_count = Column(Integer, nullable=False, default=0, server_default="0")
    # When this copy came in, and when the Treasury last confirmed it.
    loaded_at   = Column(DateTime, nullable=True)
    checked_at  = Column(DateTime, nullable=True)
    # When a refresh last started: one at a time, and no hurry after a
    # failure. ``last_error`` is empty after a good one.
    started_at  = Column(DateTime, nullable=True)
    last_error  = Column(String(255), nullable=False, default="", server_default="")


class OfacEntry(Base):
    """A person or organization on the list. Public data, the same for
    every store; replaced as a whole when the Treasury publishes."""

    __tablename__ = "msb_ofac_entry"
    # The Treasury's own number (``ent_num``).
    uid      = Column(Integer, primary_key=True, autoincrement=False)
    kind     = Column(String(12), nullable=False)
    name     = Column(String(400), nullable=False)
    # Other names, one a line.
    aliases  = Column(Text, nullable=False, default="", server_default="")
    programs = Column(String(255), nullable=False, default="", server_default="")
    # Dates and places of birth, nationality, documents, as published.
    remarks  = Column(Text, nullable=False, default="", server_default="")


class OfacDecision(Base):
    """A manager compared a customer or a company with a list entry.
    Never changed, only added to: the latest answer counts, the older
    ones are the store's record. ``store_id`` is the party's home
    store, so the answer goes where the party goes."""

    __tablename__ = "msb_ofac_decision"
    id          = Column(Integer, primary_key=True)
    store_id    = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # Exactly one of the two.
    customer_id = Column(Integer, ForeignKey("msb_check_customer.id"), nullable=True, index=True)
    company_id  = Column(Integer, ForeignKey("msb_check_company.id"), nullable=True, index=True)
    # No foreign key: an entry can leave the list, the record stays.
    entry_uid   = Column(Integer, nullable=False)
    entry_name  = Column(String(400), nullable=False)
    # What the entry and the party said on the day: either one
    # changing asks again.
    entry_hash  = Column(String(64), nullable=False)
    party_name  = Column(String(160), nullable=False)
    party_dob   = Column(Date, nullable=True)
    decision    = Column(String(10), nullable=False)
    note        = Column(String(255), nullable=False, default="")
    decided_by  = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    decided_at  = Column(DateTime, nullable=False, default=utc_now)
