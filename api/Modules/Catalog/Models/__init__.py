"""Catalog — Models.

The price book + vendors foundation (P2-1, HANDOFF.md §2). Where
DayClose captures what SOLD, Catalog captures what the store
SELLS: the items on the shelves and the vendors that supply them.
Both tables are operator-owned catalogs per the pivot's product
principle — the operator names their world, we never hardcode it.

* ``Vendor``        — a supplier the store buys from (beer
                      distributor, grocery wholesaler, the lottery
                      commission…). Purchase invoices (Phase 2+)
                      will hang off these rows.
* ``PriceBookItem`` — one sellable item: scan code (UPC or keyed
                      PLU), name, retail price, cost, department +
                      vendor links. ``source`` records provenance —
                      "manual" (keyed by the operator) or
                      "gilbarco" (seeded from register journal
                      data by the warm-start import).

Money is integer cents from day one (P0-3 convention) — no Float
columns in this module, ever.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Float, ForeignKey,
    Integer, String, UniqueConstraint, false,
)
from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Money import DollarView
from api.Core.Clock import utc_now

# POSCode formats we accept — matches the NAXML vocabulary the
# Gilbarco ingest already parses, so warm-started items round-trip.
POS_CODE_FORMATS = ("upc", "plu")


class Vendor(Base):
    __tablename__ = "retail_vendor"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name           = Column(String(120), nullable=False)
    contact_name   = Column(String(120), nullable=False, default="")
    phone          = Column(String(30), nullable=False, default="")
    email          = Column(String(200), nullable=False, default="")
    # The store's account number WITH the vendor — printed on
    # invoices, needed when calling in orders.
    account_number = Column(String(60), nullable=False, default="")
    notes          = Column(String(500), nullable=False, default="")
    # Deactivate instead of delete — items + future purchase
    # invoices keep their FK when a vendor relationship ends.
    is_active      = Column(Boolean, default=True, nullable=False)
    created_at     = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "name"),)


class PriceBookItem(Base):
    __tablename__ = "retail_price_book_item"
    id              = Column(Integer, primary_key=True)
    store_id        = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # The scan code as the register knows it — UPC digits, or a
    # short keyed PLU ("2" = ice bag). Stored as a string so
    # leading zeros survive.
    pos_code        = Column(String(30), nullable=False)
    pos_code_format = Column(String(10), nullable=False, default="upc")
    name            = Column(String(160), nullable=False)
    department_id   = Column(
        Integer, ForeignKey("retail_department.id"), nullable=True, index=True,
    )
    vendor_id       = Column(
        Integer, ForeignKey("retail_vendor.id"), nullable=True, index=True,
    )
    price_cents     = Column(BigInteger, nullable=False, default=0)
    cost_cents      = Column(BigInteger, nullable=False, default=0)
    price           = DollarView("price_cents")
    cost            = DollarView("cost_cents")
    is_taxable      = Column(Boolean, default=True, nullable=False)
    is_active       = Column(Boolean, default=True, nullable=False)
    # Item-editor parity phase 1 (P2-5). item_number = the vendor's
    # ordering number as printed on invoices; size = pack/size label
    # ("12oz", "POUND"). Case fields power the unit-cost derivation
    # (case_cost / case_size, displayed at 4 decimals client-side —
    # cost_cents stays the rounded stored value the rollups use).
    item_number     = Column(String(40), nullable=False, default="")
    size            = Column(String(40), nullable=False, default="")
    case_size       = Column(Integer, nullable=True)
    case_cost_cents = Column(BigInteger, nullable=True)
    case_cost       = DollarView("case_cost_cents")
    # EBT/SNAP-eligible — feeds labels/exports; the POS is still the
    # enforcement point until POS integration lands.
    is_ebt          = Column(Boolean, default=False, nullable=False)
    # Provenance: "manual" or an import source like "gilbarco" /
    # "modisoft". Display only — imported items stay editable.
    source          = Column(String(20), nullable=False, default="manual")
    created_at      = Column(DateTime, default=utc_now)
    updated_at      = Column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    # The universal product this item is (same GTIN at every store).
    # NULL for store codes — PLUs and codes that are not a valid GTIN
    # are never shared (Services/barcodes.py).
    product_id      = Column(
        Integer, ForeignKey("retail_product.id"), nullable=True, index=True,
    )
    # Vendor's discount per case (Modisoft "Case Discount"). The unit
    # cost after it is cost_cents. NULL = not tracked.
    case_discount_cents = Column(BigInteger, nullable=True)
    __table_args__ = (UniqueConstraint("store_id", "pos_code"),)

    department = relationship("Department")
    vendor     = relationship("Vendor")
    product    = relationship("Product")


class Product(Base):
    """The universal product catalog: one row per GTIN, shared by every
    store. Only facts true everywhere live here (barcode, name, brand,
    size, NACS category). Price, cost, department, tax and vendor are
    the store's own and stay on its price-book item — no store ever
    sees another store's price or cost through this table.

    Rows are learned from store data (a Modisoft import, the register
    seed, a typed item): the first store to bring a GTIN names it, and
    later stores never overwrite that name (their own wording stays on
    their item). ``is_verified`` is for a platform-curated name later.
    Platform-level, not per store: a store leaving does not delete the
    products it introduced.
    """

    __tablename__ = "retail_product"
    id          = Column(Integer, primary_key=True)
    gtin        = Column(String(14), nullable=False, unique=True)
    name        = Column(String(160), nullable=False)
    brand       = Column(String(100), nullable=False, default="", server_default="")
    size        = Column(String(40), nullable=False, default="", server_default="")
    nacs_code   = Column(String(10), nullable=False, default="", server_default="")
    is_verified = Column(Boolean, nullable=False, default=False, server_default=false())
    # Who first brought it: "modisoft", "gilbarco", "manual".
    source      = Column(String(20), nullable=False, default="", server_default="")
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)


# Invoice lifecycle. Not a DB enum so a future state ("disputed",
# "credited") lands without a migration.
INVOICE_STATUSES = ("open", "paid")


class PurchaseInvoice(Base):
    __tablename__ = "retail_purchase_invoice"
    id             = Column(Integer, primary_key=True)
    store_id       = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    vendor_id      = Column(
        Integer, ForeignKey("retail_vendor.id"), nullable=False, index=True,
    )
    # The vendor's invoice number as printed — the key the operator
    # reconciles statements against. Unique per (store, vendor):
    # different vendors reuse the same numbering ranges.
    invoice_number = Column(String(60), nullable=False)
    invoice_date   = Column(Date, nullable=False)
    due_date       = Column(Date, nullable=True)
    subtotal_cents = Column(BigInteger, nullable=False, default=0)
    tax_cents      = Column(BigInteger, nullable=False, default=0)
    # Freight, deposits, CRV, misc surcharges — anything on the
    # paper that isn't merchandise or tax.
    other_cents    = Column(BigInteger, nullable=False, default=0)
    subtotal = DollarView("subtotal_cents")
    tax      = DollarView("tax_cents")
    other    = DollarView("other_cents")
    status   = Column(String(16), nullable=False, default="open")
    paid_on  = Column(Date, nullable=True)
    # Paid from the register's cash: the register's payouts already
    # hold it, so the Retail P&L does not count it again.
    paid_from_register = Column(
        Boolean, nullable=False, default=False, server_default=false(),
    )
    notes      = Column(String(500), nullable=False, default="")
    created_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    __table_args__ = (
        UniqueConstraint("store_id", "vendor_id", "invoice_number"),
    )

    vendor = relationship("Vendor")
    lines  = relationship(
        "PurchaseInvoiceLine", backref="invoice",
        cascade="all, delete-orphan",
    )

    @property
    def total_cents(self) -> int:
        """Invoice total — derived, never stored (subtotal + tax +
        other). Line items are supporting detail: their sum is NOT
        forced to equal the subtotal (partial line entry is fine —
        variance is surfaced, never blocked)."""
        return (
            int(self.subtotal_cents or 0)
            + int(self.tax_cents or 0)
            + int(self.other_cents or 0)
        )


class PurchaseInvoiceLine(Base):
    __tablename__ = "retail_purchase_invoice_line"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    invoice_id = Column(
        Integer, ForeignKey("retail_purchase_invoice.id"), nullable=False, index=True,
    )
    # Optional price-book link — misc lines (ice bags of CO2, a
    # one-off charge) have no catalog item.
    item_id     = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=True, index=True,
    )
    description = Column(String(160), nullable=False, default="")
    # Quantity can be fractional (weighted goods, split cases) —
    # Float like gallons/hourly_rate: a measure, not money.
    quantity        = Column(Float, nullable=False, default=1.0)
    unit_cost_cents = Column(BigInteger, nullable=False, default=0)
    unit_cost       = DollarView("unit_cost_cents")
    # Stored (not derived) so the operator can key the printed
    # extended amount even when it rounds differently than
    # quantity × unit cost.
    line_total_cents = Column(BigInteger, nullable=False, default=0)
    line_total       = DollarView("line_total_cents")

    item = relationship("PriceBookItem")


__all__ = [
    "INVOICE_STATUSES", "POS_CODE_FORMATS", "PriceBookItem", "Product",
    "PurchaseInvoice", "PurchaseInvoiceLine", "Vendor",
]
