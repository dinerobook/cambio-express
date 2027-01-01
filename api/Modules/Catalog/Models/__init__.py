"""Catalog — Models.

The price book + vendors foundation (P2-1, HANDOFF.md §2). Where
DayClose captures what SOLD, Catalog captures what the store
SELLS: the items on the shelves and the vendors that supply them.
Both tables are operator-owned catalogs per the pivot's product
principle — the operator names their world, we never hardcode it.

* ``Vendor``        — a supplier the store buys from (beer
                      distributor, grocery wholesaler…). Purchase invoices (Phase 2+)
                      will hang off these rows.
* ``PriceBookItem`` — one sellable item: scan code (UPC or keyed
                      PLU), name, retail price, cost, department +
                      vendor links. ``source`` records provenance —
                      "manual" (keyed by the operator) or
                      "modisoft" (the import file).

Money is integer cents from day one (P0-3 convention) — no Float
columns in this module, ever.
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger, Boolean, Column, ColumnElement, Date, DateTime, Float, ForeignKey,
    Index, Integer, String, UniqueConstraint, and_, false, text, true,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import relationship

from api.Core.Database import Base
from api.Core.Money import DollarView
from api.Core.Clock import utc_now

# Wide enough for every barcode there is: no rule stops a code for its
# length (owner, 2026-12-25: stores make their own codes).
CODE_LENGTH = 100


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
    # False = deleted. The row stays: its invoices keep their vendor.
    is_active      = Column(Boolean, default=True, nullable=False)
    created_at     = Column(DateTime, default=utc_now)
    __table_args__ = (UniqueConstraint("store_id", "name"),)


class ItemCategory(Base):
    """A store's own grouping of its items (Soda, Cereal): for finding
    them. The department stays what the money goes by."""

    __tablename__ = "retail_item_category"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name       = Column(String(60), nullable=False)
    created_at = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint("store_id", "name", name="uq_retail_item_category_store_name"),
    )


class PriceGroup(Base):
    """Items that share one price (every 20 oz soda): a new price on one
    is the price of all of them. It holds no price itself."""

    __tablename__ = "retail_price_group"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    name       = Column(String(60), nullable=False)
    created_at = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint("store_id", "name", name="uq_retail_price_group_store_name"),
    )


class PriceBookItem(Base):
    """One item a store sells.

    The columns marked "follows" are the item's own only when it
    differs from its department (Passport's "exception item"): NULL =
    the same as the department, now and after the department changes.
    """

    __tablename__ = "retail_price_book_item"
    id              = Column(Integer, primary_key=True)
    store_id        = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    # The scan code as the register knows it — UPC digits, or a
    # short keyed PLU ("2" = ice bag). Stored as a string so
    # leading zeros survive.
    pos_code        = Column(String(CODE_LENGTH), nullable=False)
    # "plu" for a short code of the store's own, else "upc". Worked out
    # from the code, never asked.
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
    # Follows the department.
    is_taxable      = Column(Boolean, nullable=True)
    # False = deleted. The row stays: past sales are costed by its code
    # and invoice lines point at it.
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
    # EBT can pay for it. Follows the department.
    is_ebt          = Column(Boolean, nullable=True)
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
    # Gilbarco's item fields (Passport manual, p. 14-91 to 14-94;
    # owner, 2026-12-25). "" = printed as the name.
    receipt_name    = Column(String(160), nullable=False, default="", server_default="")
    category_id     = Column(
        Integer, ForeignKey("retail_item_category.id"), nullable=True, index=True,
    )
    price_group_id  = Column(
        Integer, ForeignKey("retail_price_group.id"), nullable=True, index=True,
    )
    # Sold together with this one, like a bottle deposit.
    linked_item_id  = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=True, index=True,
    )
    unit_of_measure = Column(
        String(20), nullable=False, default="each", server_default="each",
    )
    # The cashier types the price at the register.
    price_required  = Column(Boolean, nullable=False, default=False, server_default=false())
    # What a customer gets back for it. NULL = the price.
    return_price_cents = Column(BigInteger, nullable=True)
    # When the price was last set: a sale before it never changes it.
    price_at        = Column(DateTime, nullable=True)
    # Money the vendor pays back later for a case; never in the cost.
    case_rebate_cents = Column(BigInteger, nullable=True)
    # Percent the store wants to keep of the price.
    margin_goal     = Column(Float, nullable=True)
    # Follow the department. min_age 0 = no limit for this item.
    min_age         = Column(Integer, nullable=True)
    is_discountable = Column(Boolean, nullable=True)
    nacs_code       = Column(String(10), nullable=True)
    quantity_allowed  = Column(Boolean, nullable=False, default=True, server_default=true())
    quantity_required = Column(Boolean, nullable=False, default=False, server_default=false())
    # Off = the register does not sell it (recalled, out of season).
    is_for_sale     = Column(Boolean, nullable=False, default=True, server_default=true())
    # The cost its price was last decided at (Services/price_checks.py).
    price_cost_cents = Column(BigInteger, nullable=False, default=0, server_default="0")
    # The register's own last price, and since when it sells at it. A
    # price with no time is what the register had before a person
    # changed ours, until a sale says it (Services/register_prices.py).
    register_price_cents = Column(BigInteger, nullable=True)
    register_price_at    = Column(DateTime, nullable=True)
    # Low when fewer than this many are left (Services/stock.py).
    stock_min       = Column(Integer, nullable=True)
    # A carton: it holds ``pack_units`` of that item. Its stock and its
    # cost are the single's; price and margin stay its own.
    pack_of_item_id = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=True, index=True,
    )
    pack_units      = Column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("store_id", "pos_code"),)

    department  = relationship("Department")
    vendor      = relationship("Vendor")
    product     = relationship("Product")
    category    = relationship("ItemCategory")
    price_group = relationship("PriceGroup")
    linked_item = relationship(
        "PriceBookItem", remote_side=[id], foreign_keys=[linked_item_id],
    )
    pack_of     = relationship(
        "PriceBookItem", remote_side=[id], foreign_keys=[pack_of_item_id],
    )


class PriceBookItemChange(Base):
    """An item's price or cost, each time one of them changed: what they
    were from then on, who changed it and where."""

    __tablename__ = "retail_price_book_item_change"
    id          = Column(Integer, primary_key=True)
    store_id    = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    item_id     = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=False, index=True,
    )
    changed_at  = Column(DateTime, nullable=False, default=utc_now)
    price_cents = Column(BigInteger, nullable=False)
    cost_cents  = Column(BigInteger, nullable=False)
    # One of CHANGE_SOURCES.
    source      = Column(String(20), nullable=False)
    user_name   = Column(String(120), nullable=False, default="", server_default="")


# Where a price or a cost changed: the item page, a price group, a
# purchase invoice, Prices to check, the import file, the register's own
# sale, or the price an item had when its history began.
CHANGE_SOURCES = (
    "item", "group", "invoice", "check", "import", "register", "start",
)


class ItemCost(Base):
    """What an item cost from a day on. The one in force on a day is the
    last by (from_date, set_at, id) that began by then
    (Services/item_costs.py)."""

    __tablename__ = "retail_item_cost"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    item_id    = Column(Integer, ForeignKey("retail_price_book_item.id"), nullable=False)
    from_date  = Column(Date, nullable=False)
    cost_cents = Column(BigInteger, nullable=False)
    # The purchase invoice that said it; NULL = typed, imported, or of
    # an invoice that was deleted since.
    invoice_id = Column(
        Integer, ForeignKey("retail_purchase_invoice.id"), nullable=True, index=True,
    )
    set_at     = Column(DateTime, nullable=False, default=utc_now)
    __table_args__ = (
        Index("ix_retail_item_cost_item_id_from_date", "item_id", "from_date"),
    )


class ItemCount(Base):
    """How many of an item a person counted on the shelf. The newest one
    is where its stock starts; an item never counted has no stock figure
    (Services/stock.py)."""

    __tablename__ = "retail_item_count"
    id         = Column(Integer, primary_key=True)
    store_id   = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    item_id    = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=False, index=True,
    )
    quantity   = Column(Float, nullable=False)
    counted_at = Column(DateTime, nullable=False, default=utc_now)
    # The store's own day it was counted on.
    counted_on = Column(Date, nullable=False)
    # What verified invoices brought since, in singles, minus what went
    # back (``invoice_lines.put_in_stock``).
    received    = Column(Float, nullable=False, default=0.0, server_default="0")
    # Sold since the count, in singles, under a scan code the item no
    # longer has, or before it was linked (``stock.keep_shelves``).
    sold_before = Column(Float, nullable=False, default=0.0, server_default="0")
    user_name  = Column(String(120), nullable=False, default="", server_default="")


class Product(Base):
    """The universal product catalog: one row per scan code, shared by
    every store. Only facts true everywhere live here (barcode, name,
    size). Price, cost, department, tax and vendor are the store's own
    and stay on its price-book item: no store ever sees another store's
    price or cost through this table.

    Rows are learned from store data (an import, a typed item): the
    first store to bring a code names it, and later stores never
    overwrite that name (their own wording stays on their item). The
    superadmin corrects them on System → Products
    (``Services/product_admin.py``). Platform-level, not per store: a
    store leaving does not delete the products it introduced.
    """

    __tablename__ = "retail_product"
    id          = Column(Integer, primary_key=True)
    # GTIN-14 for a real barcode, else the code as typed
    # (Services/barcodes.py).
    gtin        = Column(String(CODE_LENGTH), nullable=False, unique=True)
    name        = Column(String(160), nullable=False)
    size        = Column(String(40), nullable=False, default="", server_default="")
    # The superadmin checked the name.
    is_verified = Column(Boolean, nullable=False, default=False, server_default=false())
    # False = deleted by the superadmin; a store scanning it again does
    # not bring it back.
    is_active   = Column(Boolean, nullable=False, default=True, server_default=true())
    # Who first brought it: "modisoft", "gilbarco", "manual".
    source      = Column(String(20), nullable=False, default="", server_default="")
    created_at  = Column(DateTime, default=utc_now)
    updated_at  = Column(DateTime, default=utc_now, onupdate=utc_now)


# Invoice lifecycle. Not a DB enum so a future state ("disputed",
# "credited") lands without a migration.
INVOICE_STATUSES = ("open", "paid")
# How an invoice was paid ("" = not paid, or paid before 2026-12-26,
# when nobody was asked).
PAID_HOW = ("cash", "check", "bank")
BUY_UNITS = ("each", "case")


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
    # Always 0 since 2026-12-26: freight or a deposit is a line without
    # an item. The column waits for a migration that drops it.
    other_cents    = Column(BigInteger, nullable=False, default=0)
    # The total was typed from the paper: it is what the vendor is owed,
    # whatever the lines add up to. Else the total follows the lines.
    total_typed    = Column(Boolean, nullable=False, default=False, server_default=false())
    tax      = DollarView("tax_cents")
    status   = Column(String(16), nullable=False, default="open")
    paid_on  = Column(Date, nullable=True)
    # One of PAID_HOW, and the check's number when there is one. Several
    # invoices paid with one check carry the same number.
    paid_how     = Column(String(8), nullable=False, default="", server_default="")
    check_number = Column(String(40), nullable=False, default="", server_default="")
    # Paid from the register's cash: it is on the Daily book's Cash
    # Purchases, so the Retail P&L does not count it again.
    paid_from_register = Column(
        Boolean, nullable=False, default=False, server_default=false(),
    )
    notes      = Column(String(500), nullable=False, default="")
    created_by = Column(Integer, ForeignKey("tenancy_user.id"), nullable=True)
    created_by_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(
        DateTime, default=utc_now, onupdate=utc_now,
    )
    # NULL = to be compared with the paper: the Retail P&L waits for it
    # (owner, 2026-12-26). A verified invoice that is changed goes back to
    # NULL. Its goods go in the stock and its costs to the items at a
    # line's first Verify (``shelf_item_id``), and stay there.
    verified_at      = Column(DateTime, nullable=True)
    verified_by_name = Column(String(120), nullable=False, default="", server_default="")
    # When it counted for the first time. It stays: the stock and the
    # price book heard it then, and hear nothing twice.
    first_verified_at = Column(DateTime, nullable=True)
    __table_args__ = (
        UniqueConstraint("store_id", "vendor_id", "invoice_number"),
        # The list, newest first, and a period of the Retail P&L.
        Index(
            "ix_retail_purchase_invoice_store_id_invoice_date",
            "store_id", "invoice_date", "id",
        ),
    )

    vendor = relationship("Vendor")
    lines  = relationship(
        "PurchaseInvoiceLine", backref="invoice",
        cascade="all, delete-orphan", order_by="PurchaseInvoiceLine.id",
    )

    @hybrid_property
    def total_cents(self) -> int:
        """What the vendor is owed. The lines need not come to it: a
        difference is shown, never blocked."""
        return (
            int(self.subtotal_cents or 0)
            + int(self.tax_cents or 0)
            + int(self.other_cents or 0)
        )

    @total_cents.inplace.expression
    @classmethod
    def _total_cents(cls) -> ColumnElement[int]:
        return cls.subtotal_cents + cls.tax_cents + cls.other_cents

    @hybrid_property
    def is_to_pay(self) -> bool:
        """Not paid yet, and there is something to pay: a paper of free
        goods only comes to nothing."""
        return self.status == "open" and self.total_cents != 0

    @is_to_pay.inplace.expression
    @classmethod
    def _is_to_pay(cls) -> ColumnElement[bool]:
        return and_(cls.status == "open", cls.total_cents != 0)


class InvoiceBankLink(Base):
    """A bank row and a vendor invoice it paid, or one a person said it
    did not (``Services/bank_rows.py``). One check for several invoices is
    one link each. The link counts nowhere: the money is on the Retail P&L
    through the invoice."""
    __tablename__ = "retail_invoice_bank_link"
    id       = Column(Integer, primary_key=True)
    store_id = Column(Integer, ForeignKey("tenancy_store.id"), nullable=False, index=True)
    bank_transaction_id = Column(
        Integer, ForeignKey("bank_transaction.id"), nullable=False,
    )
    invoice_id = Column(
        Integer, ForeignKey("retail_purchase_invoice.id"), nullable=False, index=True,
    )
    # "auto": the program, by check number and amount. "yes": a person.
    # "no": a person said these two are not the same. "again": they were
    # one until the invoice or the bank's amount changed; a person is asked.
    state = Column(String(8), nullable=False)
    # What the yes wrote on the invoice, for Undo to take back: it was not
    # paid, and the boxes of its payment that were empty.
    gave_paid   = Column(Boolean, nullable=False, default=False, server_default=false())
    gave_how    = Column(String(8), nullable=False, default="", server_default="")
    gave_on     = Column(Date, nullable=True)
    gave_number = Column(String(40), nullable=False, default="", server_default="")
    created_at  = Column(DateTime, default=utc_now)
    __table_args__ = (
        UniqueConstraint(
            "bank_transaction_id", "invoice_id",
            name="uq_retail_invoice_bank_link_pair",
        ),
        # One invoice, one bank row that holds it.
        Index(
            "uq_retail_invoice_bank_link_invoice", "invoice_id", unique=True,
            sqlite_where=text("state IN ('auto', 'yes')"),
            postgresql_where=text("state IN ('auto', 'yes')"),
        ),
    )


class PurchaseInvoiceLine(Base):
    __tablename__ = "retail_purchase_invoice_line"
    # Not stored: the page that is being saved still shows it as an item
    # that was deleted meanwhile.
    item_gone = False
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
    # A scanned code the store has no item for yet: the item is made
    # from these (its name is ``description``) when the invoice is
    # verified, and the line is that item's from then on. The department
    # is only a number here: one deleted since is asked for again.
    new_code          = Column(String(CODE_LENGTH), nullable=False, default="", server_default="")
    new_department_id = Column(Integer, nullable=True)
    # On the line of an item the store has: the retail price somebody
    # typed for it here, which it gets at Verify. NULL = nobody did.
    new_price_cents   = Column(BigInteger, nullable=True)
    # Quantity can be fractional (weighted goods, split cases) —
    # Float like gallons/hourly_rate: a measure, not money.
    # Always plus, also for goods sent back (``is_return``).
    quantity        = Column(Float, nullable=False, default=1.0)
    # What was bought: one of BUY_UNITS. ``quantity`` and ``unit_cost``
    # count that; ``units_per_case`` is how many a case holds.
    buy_unit        = Column(String(8), nullable=False, default="each", server_default="each")
    units_per_case  = Column(Integer, nullable=True)
    # Goods that went back to the vendor.
    is_return       = Column(Boolean, nullable=False, default=False, server_default=false())
    # "For store use": a thing the store uses up itself (bags, cleaning),
    # no item and in no stock. A person says it, never the program; the
    # Retail P&L counts it under Expenses, not in cost of goods.
    store_use       = Column(Boolean, nullable=False, default=False, server_default=false())
    # Whose stock the goods went in when the line was verified for the
    # first time: the item's own, or its single's for a carton. NULL = not
    # yet; what is in goes in no second time.
    shelf_item_id = Column(
        Integer, ForeignKey("retail_price_book_item.id"), nullable=True,
    )
    unit_cost_cents = Column(BigInteger, nullable=False, default=0)
    unit_cost       = DollarView("unit_cost_cents")
    # What the vendor takes off each of them, as the paper prints it.
    discount_cents  = Column(BigInteger, nullable=False, default=0, server_default="0")
    discount        = DollarView("discount_cents")
    # Stored (not derived) so the operator can key the printed
    # extended amount even when it rounds differently than
    # quantity × (unit cost − discount).
    line_total_cents = Column(BigInteger, nullable=False, default=0)
    line_total       = DollarView("line_total_cents")

    item = relationship("PriceBookItem", foreign_keys=[item_id])

    @property
    def signed_cents(self) -> int:
        """What it puts on the invoice: minus for goods sent back."""
        cents = int(self.line_total_cents or 0)
        return -cents if self.is_return else cents

    @property
    def units(self) -> float:
        """How many single items it is: 2 cases of 24 = 48."""
        each = int(self.units_per_case or 1) if self.buy_unit == "case" else 1
        return float(self.quantity or 0) * each


__all__ = [
    "BUY_UNITS", "INVOICE_STATUSES", "InvoiceBankLink", "ItemCost",
    "ItemCount", "PAID_HOW", "PriceBookItem", "Product",
    "PurchaseInvoice", "PurchaseInvoiceLine", "Vendor",
]
