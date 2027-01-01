"""Catalog — Request/response schemas.

Money crosses the API as dollars floats (the app-wide contract);
cents stay in the DB + Services (P0-3 convention). Item lists use
the shared pagination envelope (rows/total/page/total_pages) so the
SPA's Pager + live-search hooks work unchanged.
"""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.Core.Money import to_cents
from api.Core.Uploads import b64_len
from api.Modules.Catalog.Models import CODE_LENGTH

# The largest price-book export we read (a 20,000-item Modisoft file
# is about 1.4 MB).
MAX_IMPORT_BYTES = 20 * 1024 * 1024


# ── Vendors ────────────────────────────────────────────────

# No bill or price is near this; past it the database cannot hold it.
MAX_MONEY = 10_000_000_000
# What an id column holds.
MAX_ID = 2**31 - 1
# The most of one item that is counted.
MAX_COUNT = 10_000_000
# The page counts them too (``MOST_LINES``, lib/invoiceLines.ts). The
# longest of 51 real ones had 47.
MAX_INVOICE_LINES = 1_000

# How the register measures what it sells (Passport's Unit of Measure).
UnitOfMeasure = Literal["each", "pound", "ounce", "gallon", "liter"]


class VendorWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name:           str = Field(..., min_length=1, max_length=120)
    contact_name:   str = Field("", max_length=120)
    phone:          str = Field("", max_length=30)
    email:          str = Field("", max_length=200)
    account_number: str = Field("", max_length=60)
    notes:          str = Field("", max_length=500)


class VendorUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name:           str | None = Field(None, min_length=1, max_length=120)
    contact_name:   str | None = Field(None, max_length=120)
    phone:          str | None = Field(None, max_length=30)
    email:          str | None = Field(None, max_length=200)
    account_number: str | None = Field(None, max_length=60)
    notes:          str | None = Field(None, max_length=500)


class VendorRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    contact_name: str
    phone: str
    email: str
    account_number: str
    notes: str
    item_count: int


class VendorListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendors: list[VendorRow]


class VendorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor: VendorRow


# ── Price-book items ───────────────────────────────────────


class ItemWriteRequest(BaseModel):
    """An item, as Gilbarco's Item Maintenance asks it, plus what the
    store buys it for. A field that follows the department is null."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    pos_code:        str = Field(..., min_length=1, max_length=CODE_LENGTH)
    name:            str = Field(..., min_length=1, max_length=160)
    # "" = the receipt prints the name.
    receipt_name:    str = Field("", max_length=160)
    department_id:   int | None = Field(None, ge=1)
    category_id:     int | None = Field(None, ge=1)
    price_group_id:  int | None = Field(None, ge=1)
    vendor_id:       int | None = Field(None, ge=1)
    # The vendor's ordering number.
    item_number:     str = Field("", max_length=40)
    size:            str = Field("", max_length=40)
    unit_of_measure: UnitOfMeasure = "each"

    price:           float = Field(0, ge=0, le=MAX_MONEY)
    # Yes, every other item of the price group takes this price too.
    price_whole_group: bool = False
    # The cashier types the price.
    price_required:  bool = False
    return_price:    float | None = Field(None, ge=0, le=MAX_MONEY)
    cost:            float = Field(0, ge=0, le=MAX_MONEY)
    case_size:       int | None = Field(None, ge=1, le=1_000_000)
    case_cost:       float | None = Field(None, ge=0, le=MAX_MONEY)
    # The vendor's discount per case; the unit cost is after it.
    case_discount:   float | None = Field(None, ge=0, le=MAX_MONEY)
    # Paid back later; never in the cost.
    case_rebate:     float | None = Field(None, ge=0, le=MAX_MONEY)
    margin_goal:     float | None = Field(None, gt=0, lt=100)

    # null = the same as the department.
    is_taxable:      bool | None = None
    is_ebt:          bool | None = None
    is_discountable: bool | None = None
    # 0 = no limit for this item.
    min_age:         int | None = Field(None, ge=0, le=99)
    nacs_code:       str | None = Field(None, max_length=10)

    quantity_allowed:  bool = True
    quantity_required: bool = False
    linked_item_id:  int | None = Field(None, ge=1)
    is_for_sale:     bool = True

    # Low when this many are left, or fewer. 0 = when none is.
    stock_min:       int | None = Field(None, ge=0, le=1_000_000)
    # A carton: it holds ``pack_units`` of that item.
    pack_of_item_id: int | None = Field(None, ge=1)
    pack_units:      int | None = Field(None, ge=1, le=100_000)


class ItemCreateRequest(ItemWriteRequest):
    # How many there are now: its first count. Null = nobody counted.
    in_stock:        float | None = Field(None, ge=0, le=MAX_COUNT)


class ItemUpdateRequest(ItemWriteRequest):
    """Only what is sent changes; null takes a value off."""

    pos_code: str = Field("", min_length=1, max_length=CODE_LENGTH)
    name:     str = Field("", min_length=1, max_length=160)


class ItemRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    pos_code: str
    name: str
    receipt_name: str
    department_id: int | None
    department_name: str
    category_id: int | None
    category_name: str
    price_group_id: int | None
    price_group_name: str
    vendor_id: int | None
    vendor_name: str
    item_number: str
    size: str
    unit_of_measure: UnitOfMeasure
    price: float
    price_required: bool
    return_price: float | None
    cost: float
    case_size: int | None
    case_cost: float | None
    case_discount: float | None
    case_rebate: float | None
    margin_goal: float | None
    # null = the same as the department.
    is_taxable: bool | None
    is_ebt: bool | None
    is_discountable: bool | None
    min_age: int | None
    nacs_code: str | None
    # The tax that counts: its own, else its department's.
    taxed: bool | None
    quantity_allowed: bool
    quantity_required: bool
    linked_item_id: int | None
    linked_item_code: str
    linked_item_name: str
    is_for_sale: bool
    stock_min: int | None
    pack_of_item_id: int | None
    pack_of_code: str
    pack_of_name: str
    pack_units: int | None
    # What the register last sold it at, when that is not the price.
    register_price: float | None
    # Its cost went up and nobody looked at the price yet.
    price_to_check: bool
    source: str
    # The shared product (universal catalog) this item is, when its
    # scan code is a shared one.
    product_id: int | None


class ItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: ItemRow


class ItemListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[ItemRow]
    total: int
    page: int
    total_pages: int


class ItemChangeRow(BaseModel):
    """What an item's price and cost were from then on. ``changed_at`` is
    in UTC; a price the register brought has ``sold_at`` too, the sale's
    own time as the register wrote it, and that is the one shown."""
    model_config = ConfigDict(extra="forbid")

    id: int
    changed_at: str
    sold_at: str | None
    price: float
    cost: float
    source: Literal[
        "item", "group", "invoice", "check", "import", "register", "start",
    ]
    user_name: str


class ItemChangeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[ItemChangeRow]
    total: int
    page: int
    total_pages: int


# ── Purchases of one item, prices to check, stock ──────────


class ItemPurchaseRow(BaseModel):
    """One time the store bought an item (or sent it back)."""
    model_config = ConfigDict(extra="forbid")

    id: int
    invoice_id: int
    invoice_number: str
    invoice_date: str
    vendor_name: str
    quantity: float
    buy_unit: Literal["each", "case"]
    units_per_case: int | None
    is_return: bool
    unit_cost: float
    line_total: float
    # What one came to on this line.
    cost_of_one: float
    # Its invoice waits to be verified: for the first time, or again
    # because somebody changed it.
    to_verify: bool


class ItemPurchaseListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[ItemPurchaseRow]
    total: int
    page: int
    total_pages: int


class CostUpRow(BaseModel):
    """An item whose cost went up since its price was decided."""
    model_config = ConfigDict(extra="forbid")

    item_id: int
    pos_code: str
    name: str
    price_group_id: int | None
    price_group_name: str
    # How many items take the price (a price group's).
    items: int
    price: float
    cost: float
    # What it cost before. 0 = it had none.
    cost_was: float
    # The margin its price was decided at, in percent. None = no margin.
    margin_was: float | None
    margin_goal: float | None


class AtRegisterRow(BaseModel):
    """An item the register sells at another price than the price book."""
    model_config = ConfigDict(extra="forbid")

    item_id: int
    pos_code: str
    name: str
    # How many items take the price (a price group's).
    items: int
    price: float
    register_price: float


class PriceChecksResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    costs_up: list[CostUpRow]
    at_register: list[AtRegisterRow]


class DecidePriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # null = the price it has stays.
    price: float | None = Field(..., gt=0, le=MAX_MONEY)


class PackRow(BaseModel):
    """A carton that holds an item."""
    model_config = ConfigDict(extra="forbid")

    item_id: int
    pos_code: str
    name: str
    units: int


class StockRow(BaseModel):
    """One counted item, in single items."""
    model_config = ConfigDict(extra="forbid")

    item_id: int
    pos_code: str
    name: str
    department_name: str
    on_hand: float
    counted: float
    counted_at: str
    counted_by: str
    received: float
    sold: float
    stock_min: int | None
    is_low: bool
    # On hand x the cost of one.
    value: float


class StockListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[StockRow]
    total: int
    page: int
    total_pages: int
    # Of the whole search, low or not.
    low_count: int
    total_value: float
    # The last day whose sales the register sent.
    sales_through: str | None


class CountedItem(BaseModel):
    """What is counted: the item, or the single a carton holds."""
    model_config = ConfigDict(extra="forbid")

    item_id: int
    pos_code: str
    name: str
    case_size: int | None
    packs: list[PackRow]


class ItemStockResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: CountedItem
    # null = nobody counted it yet.
    stock: StockRow | None
    sales_through: str | None
    # The store has no timezone saved: nothing can be counted yet.
    needs_timezone: bool = False


class CountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    # How many are on the shelf, in single items.
    quantity: float = Field(..., ge=0, le=MAX_COUNT)


# ── Categories and price groups ────────────────────────────


class NameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=60)


class PriceGroupUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name:  str = Field(..., min_length=1, max_length=60)
    # Sent = every item of the group takes it.
    price: float | None = Field(None, gt=0, le=MAX_MONEY)


# One change moves at most this many items each way.
MAX_ITEMS_MOVED = 1000
ItemIds = list[Annotated[int, Field(ge=1)]]


class ListItemsRequest(BaseModel):
    """Items to put in a category and to take out of it."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    add:    ItemIds = Field(default_factory=list, max_length=MAX_ITEMS_MOVED)
    remove: ItemIds = Field(default_factory=list, max_length=MAX_ITEMS_MOVED)


class GroupItemsRequest(ListItemsRequest):
    # The price of the whole group. Only a group with no price yet needs
    # it, and only when the new items cost different amounts.
    price: float | None = Field(None, gt=0, le=MAX_MONEY)


class CategoryRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    item_count: int


class CategoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: CategoryRow


class CategoryListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[CategoryRow]


class PriceGroupRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    name: str
    item_count: int
    # null while no item is in it.
    price: float | None


class PriceGroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_group: PriceGroupRow


class PriceGroupListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    price_groups: list[PriceGroupRow]


# ── Universal products + scan lookup ───────────────────────


class UniversalProductRow(BaseModel):
    """A shared product: only facts true at every store."""
    model_config = ConfigDict(extra="forbid")

    id: int
    # As printed under the barcode.
    code: str
    name: str
    size: str
    is_verified: bool


class ProductListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[UniversalProductRow]
    total: int
    page: int
    total_pages: int


class ProductUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name:        str = Field(..., min_length=1, max_length=160)
    size:        str = Field("", max_length=40)
    is_verified: bool = False


class ProductWriteRequest(ProductUpdateRequest):
    code: str = Field(..., min_length=1, max_length=CODE_LENGTH)


class ProductResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product: UniversalProductRow
    # How many store items took the new name or size.
    items_changed: int


class RegisterItemRow(BaseModel):
    """What the register's newest sale says of a code."""
    model_config = ConfigDict(extra="forbid")

    name: str
    department_id: int | None
    price: float | None


class ScanLookupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    # gtin = a real barcode, custom = shared as typed, store = this
    # store's own (4 characters or fewer), invalid = no code at all.
    kind: Literal["gtin", "custom", "store", "invalid"]
    note: str
    # This store's item for the code, when it already sells it.
    item: ItemRow | None
    product: UniversalProductRow | None
    # The register sells it and the price book does not have it.
    register_item: RegisterItemRow | None


class ScannedCode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1, max_length=64)
    # Typed, not scanned: it may be the vendor's own number for an item.
    by_hand: bool = False


class ScanLookupsRequest(BaseModel):
    """Everything that was scanned for one invoice, asked in one go."""
    model_config = ConfigDict(extra="forbid")

    codes: list[ScannedCode] = Field(
        ..., min_length=1, max_length=MAX_INVOICE_LINES,
    )
    # Whose invoice it is: a number typed by hand is theirs.
    vendor_id: int | None = None


class ScanLookupsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # One for each code, in the order they were asked.
    found: list[ScanLookupResponse]


# ── Modisoft price book import ─────────────────────────────


class ModisoftImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_base64: str = Field(
        ..., min_length=1, max_length=b64_len(MAX_IMPORT_BYTES),
    )
    # false = check the file and report, writing nothing.
    apply: bool = False
    # false = leave items already in the price book alone.
    update_existing: bool = True


class ImportIssueExample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line: int
    scan_code: str


class ImportIssueRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    count: int
    examples: list[ImportIssueExample]


class ModisoftImportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    applied: bool
    rows_read: int
    items_new: int
    items_updated: int
    items_unchanged: int
    items_skipped: int
    matched_other_spelling: int
    products_new: int
    products_known: int
    store_codes: int
    departments_new: list[str]
    columns_used: list[str]
    columns_ignored: list[str]
    issues: list[ImportIssueRow]


# ── Purchase invoices ──────────────────────────────────────


class InvoiceLineWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    item_id:     int | None = Field(None, ge=1)
    # What a line without an item is for; the name of a new item.
    description: str = Field("", max_length=160)
    # A scanned code the store has no item for: the item is made when
    # the invoice is verified.
    new_code:    str = Field("", max_length=CODE_LENGTH)
    new_department_id: int | None = Field(None, ge=1, le=MAX_ID)
    # The retail price: of the new item, or a new one for an item the
    # store has (null = its price stays). It counts from Verify.
    new_price:   float | None = Field(None, ge=0, le=MAX_MONEY)
    # What was bought: quantity and unit cost count that.
    buy_unit:    Literal["each", "case"] = "each"
    units_per_case: int | None = Field(None, ge=1, le=1_000_000)
    # Sent back to the vendor; the figures stay plus.
    is_return:   bool = False
    # For the store's own use (bags, cleaning): no item, an expense.
    store_use:   bool = False
    # Capped apart: their product, and what one of a big case comes to,
    # have to fit a money column.
    quantity:    float = Field(1, ge=0.001, le=1_000_000)
    unit_cost:   float = Field(0, ge=0, le=10_000_000)
    # What the vendor takes off each case, or each one.
    discount:    float = Field(0, ge=0, le=10_000_000)
    # The printed extended amount — omit to derive quantity × what is
    # left of the cost.
    line_total:  float | None = Field(None, ge=0, le=10_000_000)

    @model_validator(mode="after")
    def _store_use_is_no_item(self) -> "InvoiceLineWrite":
        if self.store_use and (self.item_id or self.new_code.strip()):
            raise ValueError("A line for store use is no item.")
        return self

    @model_validator(mode="after")
    def _discount_leaves_a_cost(self) -> "InvoiceLineWrite":
        if to_cents(self.discount) > to_cents(self.unit_cost):
            raise ValueError("The discount is more than the cost.")
        return self


PaidHow = Literal["cash", "check", "bank"]

class InvoiceWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    vendor_id:      int = Field(..., ge=1)
    invoice_number: str = Field(..., min_length=1, max_length=60)
    invoice_date:   str = Field(..., min_length=10, max_length=10)
    due_date:       str | None = Field(None, min_length=10, max_length=10)
    tax:            float = Field(0, ge=-MAX_MONEY, le=MAX_MONEY)
    # The total printed on the paper, minus on a credit memo. Null = not
    # typed: the total is what the lines and the tax add up to.
    paper_total:    float | None = Field(None, ge=-MAX_MONEY, le=MAX_MONEY)
    status:         str = Field("open", pattern="^(open|paid)$")
    paid_on:        str | None = Field(None, min_length=10, max_length=10)
    paid_how:       PaidHow | None = None
    check_number:   str = Field("", max_length=40)
    notes:          str = Field("", max_length=500)
    # Paid from the register's cash: it goes on the Daily book's Cash
    # Purchases.
    paid_from_register: bool = False
    lines:          list[InvoiceLineWrite] = Field(
        default_factory=list, max_length=MAX_INVOICE_LINES,
    )
    # It matches the paper: its goods, costs and money count from now.
    # Needs the Verify box.
    verify:         bool = False
    # Goods of it were counted on its date: did they come after the
    # count? Asked (409 ``counted_same_day``) while it is not said.
    came_after_count: bool | None = None
    # One much like it is saved already (409 ``same_invoice``): the
    # person looked, and it is another paper.
    another_paper: bool = False


class InvoiceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    vendor_id:      int | None = Field(None, ge=1)
    invoice_number: str | None = Field(None, min_length=1, max_length=60)
    invoice_date:   str | None = Field(None, min_length=10, max_length=10)
    due_date:       str | None = Field(None, min_length=10, max_length=10)
    clear_due_date: bool = False
    tax:            float | None = Field(None, ge=-MAX_MONEY, le=MAX_MONEY)
    # Sent as null = no longer typed; absent = left alone.
    paper_total:    float | None = Field(None, ge=-MAX_MONEY, le=MAX_MONEY)
    status:         str | None = Field(None, pattern="^(open|paid)$")
    paid_on:        str | None = Field(None, min_length=10, max_length=10)
    paid_how:       PaidHow | None = None
    check_number:   str | None = Field(None, max_length=40)
    notes:          str | None = Field(None, max_length=500)
    paid_from_register: bool | None = None
    # Present = replace the full line set; absent = leave lines alone.
    lines:          list[InvoiceLineWrite] | None = Field(
        None, max_length=MAX_INVOICE_LINES,
    )
    # It matches the paper (needs the Verify box). Not said: a verified
    # invoice that changed is to be verified again.
    verify:         bool = False
    came_after_count: bool | None = None
    another_paper: bool = False
    # The ``updated_at`` the page was opened at: an invoice changed since
    # is refused (409), not written over. Absent = not asked.
    seen_at:        str | None = Field(None, max_length=40)


class InvoiceLineRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    item_id: int | None
    item_name: str
    # The linked item's scan code ("" when unlinked).
    item_pos_code: str
    # The item's own case, for a line changed to the case.
    item_case_size: int | None
    item_case_cost: float | None
    item_case_discount: float | None
    # What the item costs and sells at today. No price = the cashier
    # types it.
    item_cost: float | None
    item_price: float | None
    item_margin_goal: float | None
    # A carton costs what the singles in it do: bought on one invoice,
    # both say one cost.
    item_pack_of_item_id: int | None
    item_pack_units: int | None
    # A new price is the price of the whole group.
    item_price_group_id: int | None
    item_price_group_name: str
    description: str
    new_code: str
    new_department_id: int | None
    new_price: float | None
    buy_unit: Literal["each", "case"]
    units_per_case: int | None
    is_return: bool
    store_use: bool
    # A Verify put it in the stock already: changed here, neither the
    # stock nor the item's cost moves.
    in_stock: bool
    quantity: float
    unit_cost: float
    discount: float
    line_total: float


class InvoiceRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    vendor_id: int
    vendor_name: str
    invoice_number: str
    invoice_date: str
    due_date: str | None
    tax: float
    # What the vendor is owed, and the total typed from the paper (null
    # = not typed).
    total: float
    paper_total: float | None
    status: str
    paid_on: str | None
    # "" = not paid, or paid before anybody was asked how.
    paid_how: Literal["", "cash", "check", "bank"]
    check_number: str
    notes: str
    paid_from_register: bool
    line_count: int
    # New items that still miss a name, a department or a price.
    new_items: int
    # UTC. Null = to be verified; ``was_verified``: again.
    verified_at: str | None
    verified_by: str
    was_verified: bool
    entered_by: str
    updated_at: str


class InvoiceBankRow(BaseModel):
    """The bank row that paid it (Money → Reconcile)."""

    model_config = ConfigDict(extra="forbid")

    day: str
    description: str


class InvoiceDetail(InvoiceRow):
    lines: list[InvoiceLineRow]
    # Only for who may see Reconcile.
    in_bank: InvoiceBankRow | None


class InvoiceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice: InvoiceDetail
    # This save verified it.
    verified_now: bool
    # How many price-book items cost something else since this write,
    # and how many prices are to be checked now: theirs, and the ones
    # typed on it.
    items_cost_updated: int
    prices_to_check: int
    # How many items got the retail price typed on it: the register
    # needs it too.
    prices_changed: int
    # How many of those the register has sold at another price: they
    # are listed under Prices to check until it sells them at this one.
    prices_at_register: int


class InvoiceTabCounts(BaseModel):
    """How many invoices each tab of the list has."""
    model_config = ConfigDict(extra="forbid")

    all: int
    to_verify: int
    not_paid: int
    cash: int
    check: int
    bank: int


class InvoiceListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[InvoiceRow]
    total: int
    page: int
    total_pages: int
    counts: InvoiceTabCounts


class VendorOwedRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_id: int
    vendor_name: str
    invoices: int
    total: float
    # The first day one of them is due.
    next_due: str | None


class VendorsOwedResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: list[VendorOwedRow]
    total: float


InvoiceIds = Annotated[
    list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=200),
]


class PayInvoicesRequest(BaseModel):
    """One payment for one or more invoices of a vendor."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    invoice_ids:  InvoiceIds
    paid_how:     PaidHow
    paid_on:      str = Field(..., min_length=10, max_length=10)
    check_number: str = Field("", max_length=40)
    paid_from_register: bool = False
    # What the page said they come to: another total now is refused.
    total:        float | None = Field(None, ge=-MAX_MONEY, le=MAX_MONEY)


class UnpayInvoicesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_ids: InvoiceIds


class PaidInvoicesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoices: int
    total: float
