"""Price-book items: find, add, change, delete.

* **An item follows its department** for the sales tax, EBT, minimum
  age, discount and product code until it is given its own (Passport's
  "exception item"): NULL in the column = the department's.
* **A new price on an item in a price group is the price of the whole
  group.** The person says yes first (``price_whole_group``).
* **A carton holds N of another item** (``pack_of_item_id``,
  ``pack_units``): one level only. Its stock is kept on that item.
* A deleted item (``is_active`` False) comes back when its scan code is
  added again, with what was typed now.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Query, Session, selectinload

from api.Core.Database.lock_store import lock_store
from api.Core.Money import to_cents
from api.Core.Sorting import order_by_slug
from api.Modules.Catalog.Models import (
    ItemCategory, PriceBookItem, PriceGroup, PurchaseInvoiceLine, Vendor,
)
from api.Modules.Catalog.Services.barcodes import (
    code_in_full, near_codes, normalize_scan_code,
)
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError, GroupPriceQuestion,
)
from api.Modules.Catalog.Services.item_costs import (
    case_now, family_of, family_root, forget_cost, join_cost, part_ways,
    settle_costs, share_cost, type_case,
)
from api.Modules.Catalog.Services.item_lists import (
    find_row, others_at_another_price, price_group,
)
from api.Modules.Catalog.Services.prices import By, set_price_and_cost
from api.Modules.Catalog.Services.products import items_by_barcode, link_item
from api.Modules.Catalog.Services.register_items import sold_as_they_are
from api.Modules.Catalog.Services.stock import (
    Stock, forget_counts, keep_shelves, shelves,
)
from api.Modules.DayClose.Models import Department

# Column slugs the price book sorts by (``?sort=``); anything else =
# name A→Z.
ITEM_SORT_COLUMNS: dict[str, Any] = {
    "name":  PriceBookItem.name,
    "code":  PriceBookItem.pos_code,
    "price": PriceBookItem.price_cents,
    "cost":  PriceBookItem.cost_cents,
}


def items_query(
    db: Session,
    store_id: int,
    *,
    q: str = "",
    department_id: int | None = None,
    vendor_id: int | None = None,
    category_id: int | None = None,
    price_group_id: int | None = None,
    sort: str = "",
    direction: str = "asc",
) -> Query:
    """Filtered item query for the shared ``paginate()`` helper.
    Search matches name substring OR scan-code prefix — the two
    ways an operator actually looks an item up."""
    query = (
        db.query(PriceBookItem)
          .options(
              selectinload(PriceBookItem.department),
              selectinload(PriceBookItem.vendor),
              selectinload(PriceBookItem.category),
              selectinload(PriceBookItem.price_group),
              selectinload(PriceBookItem.linked_item),
              selectinload(PriceBookItem.pack_of),
          )
          .filter(
              PriceBookItem.store_id == store_id,
              PriceBookItem.is_active.is_(True),
          )
    )
    needle = q.strip()
    if needle:
        query = query.filter(
            PriceBookItem.name.ilike(f"%{needle}%")
            | PriceBookItem.pos_code.like(f"{needle}%")
        )
    for column, wanted in (
        (PriceBookItem.department_id, department_id),
        (PriceBookItem.vendor_id, vendor_id),
        (PriceBookItem.category_id, category_id),
        (PriceBookItem.price_group_id, price_group_id),
    ):
        if wanted is not None:
            query = query.filter(column == wanted)
    return order_by_slug(
        query, ITEM_SORT_COLUMNS, sort, direction,
        default=(PriceBookItem.name, PriceBookItem.id),
        tiebreak=(PriceBookItem.id,),
    )


def live_item(db: Session, store_id: int, item_id: int) -> PriceBookItem:
    item = (
        db.query(PriceBookItem)
          .filter_by(id=item_id, store_id=store_id, is_active=True)
          .first()
    )
    if item is None:
        raise CatalogNotFoundError("Item not found.")
    return item


def live_vendor(db: Session, store_id: int, vendor_id: int) -> Vendor:
    vendor = (
        db.query(Vendor)
          .filter_by(id=vendor_id, store_id=store_id, is_active=True)
          .first()
    )
    if vendor is None:
        raise CatalogNotFoundError("Vendor not found.")
    return vendor


def _item_with_code(
    db: Session, store_id: int, pos_code: str, but: int | None = None,
) -> PriceBookItem | None:
    """The item that has this scan code, else the one that has the same
    barcode written another way: one barcode is one item, two would share
    out its stock and its sales. A live one before a deleted one."""
    exact = (
        db.query(PriceBookItem)
          .filter(
              PriceBookItem.store_id == store_id,
              PriceBookItem.pos_code == pos_code, PriceBookItem.id != (but or 0),
          )
          .first()
    )
    if exact is not None and exact.is_active:
        return exact
    return (
        items_by_barcode(db, store_id, [pos_code], but=but).get(pos_code)
        or exact
        or items_by_barcode(
            db, store_id, [pos_code], but=but, deleted=True,
        ).get(pos_code)
    )


def _take_code(db: Session, item: PriceBookItem, pos_code: str) -> None:
    """The scan code is free for this item. A deleted item of that
    barcode is brought back by adding it again: its past sales are its
    own. But where this item is the live one of the barcode there is
    nothing to bring back, and a deleted one that has the very code takes
    this item's old one."""
    store_id, own = int(item.store_id), str(item.pos_code)
    same = _item_with_code(db, store_id, pos_code, but=int(item.id))
    if same is None:
        return
    if same.is_active:
        raise CatalogConflictError(
            f'An item with scan code "{same.pos_code}" already exists.'
        )
    if items_by_barcode(db, store_id, [pos_code]).get(pos_code) is not item:
        raise CatalogConflictError(
            f'A deleted item has the scan code "{same.pos_code}". Add '
            "it again to bring it back."
        )
    if same.pos_code != pos_code:
        return
    # One code, one row at any moment.
    same.pos_code = f"-{same.id}"
    db.flush()
    item.pos_code = pos_code
    db.flush()
    same.pos_code = own


def _near(db: Session, store_id: int, *codes: str) -> set[int]:
    """The shelves whose barcode may be read as one of these codes: with
    another item under the code (or none any more), a sale of long ago
    is not to move from one to the other."""
    root = func.coalesce(PriceBookItem.pack_of_item_id, PriceBookItem.id)
    return {int(one) for (one,) in db.query(root).filter(
        PriceBookItem.store_id == store_id,
        PriceBookItem.pos_code.in_(near_codes(codes)),
    )}


def _check_links(
    db: Session, store_id: int, fields: dict[str, Any], item_id: int | None,
) -> None:
    """Everything an item points at is the store's own."""
    if fields.get("department_id") is not None:
        found = db.query(Department.id).filter_by(
            id=fields["department_id"], store_id=store_id,
        ).first()
        if found is None:
            raise CatalogNotFoundError("Department not found.")
    if fields.get("vendor_id") is not None:
        live_vendor(db, store_id, int(fields["vendor_id"]))
    if fields.get("category_id") is not None:
        find_row(db, store_id, ItemCategory, int(fields["category_id"]))
    if fields.get("price_group_id") is not None:
        find_row(db, store_id, PriceGroup, int(fields["price_group_id"]))
    if fields.get("linked_item_id") is not None:
        linked = int(fields["linked_item_id"])
        if linked == item_id:
            raise CatalogConflictError("An item cannot be linked to itself.")
        live_item(db, store_id, linked)
    if fields.get("pack_of_item_id") is not None:
        single = live_item(db, store_id, int(fields["pack_of_item_id"]))
        if single.id == item_id:
            raise CatalogConflictError("An item cannot hold itself.")
        if single.pack_of_item_id is not None:
            raise CatalogConflictError(
                f'"{single.name}" is itself a carton. Pick the single item.'
            )
        if item_id is not None and db.query(PriceBookItem.id).filter_by(
            store_id=store_id, pack_of_item_id=item_id, is_active=True,
        ).first():
            raise CatalogConflictError(
                "Another item holds this one, so it cannot be a carton."
            )


# Fields stored as they are sent; None = follows the department, or
# nothing there.
_PLAIN = (
    "department_id", "vendor_id", "category_id", "price_group_id",
    "linked_item_id", "case_size", "margin_goal", "min_age",
    "is_taxable", "is_ebt", "is_discountable", "unit_of_measure",
    "price_required", "quantity_allowed", "quantity_required",
    "is_for_sale", "stock_min", "pack_of_item_id", "pack_units",
)
_TEXT = ("item_number", "size")
# Request field → cents column; None = not there.
_MONEY = {
    "case_cost": "case_cost_cents",
    "case_discount": "case_discount_cents",
    "case_rebate": "case_rebate_cents",
    "return_price": "return_price_cents",
}


def _put(item: PriceBookItem, fields: dict[str, Any]) -> None:
    """The fields that were sent, on the item."""
    case = case_now(item)
    for key in _PLAIN:
        if key in fields:
            setattr(item, key, fields[key])
    for key in _TEXT:
        if key in fields:
            setattr(item, key, str(fields[key]).strip())
    for key, column in _MONEY.items():
        if key in fields:
            value = fields[key]
            setattr(item, column, None if value is None else to_cents(value))
    if case_now(item) != case:
        type_case(item)
    if "nacs_code" in fields:
        item.nacs_code = str(fields["nacs_code"] or "").strip() or None
    if "receipt_name" in fields:
        item.receipt_name = str(fields["receipt_name"]).strip()
    # The receipt says the name unless it was given its own words.
    if item.receipt_name == item.name:
        item.receipt_name = ""
    # Passport: asked for only where more than one may be sold.
    if not item.quantity_allowed:
        item.quantity_required = False
    # A carton's stock is the single's.
    if item.pack_of_item_id is None:
        item.pack_units = None
    elif (item.pack_units or 0) < 2:
        raise CatalogConflictError("Type how many it holds: 2 or more.")
    else:
        item.stock_min = None


def _name(fields: dict[str, Any]) -> str:
    name = str(fields["name"]).strip()
    if not name:
        raise CatalogConflictError("Item name is required.")
    return name


def _code(fields: dict[str, Any]) -> tuple[str, str]:
    """The scan code and its format."""
    code = normalize_scan_code(fields["pos_code"])
    if not code.raw:
        raise CatalogConflictError("Scan code is required.")
    return code.raw, "plu" if code.kind == "store" else "upc"


def _roots(item: PriceBookItem, fields: dict[str, Any]) -> set[int]:
    """The shelf an item is on, and the one these fields put it on."""
    found = {family_root(item)} if item.id is not None else set()
    if fields.get("pack_of_item_id") is not None:
        found.add(int(fields["pack_of_item_id"]))
    return found


def _free_packs(db: Session, item: PriceBookItem) -> list[PriceBookItem]:
    """What holds this item stands alone: the item is deleted, or it
    becomes a carton itself (only deleted ones hold it then)."""
    packs = db.query(PriceBookItem).filter_by(
        store_id=item.store_id, pack_of_item_id=item.id,
    ).all()
    for pack in packs:
        pack.pack_of_item_id = pack.pack_units = None
    return packs


def _price_the_group(
    db: Session, item: PriceBookItem, by: By, *, agreed: bool,
) -> None:
    if item.price_group_id is None:
        return
    group = find_row(
        db, int(item.store_id), PriceGroup, int(item.price_group_id),
    )
    price = int(item.price_cents or 0)
    others = others_at_another_price(
        db, int(group.id), price, item_id=int(item.id),
    )
    if not others:
        return
    if not agreed:
        raise GroupPriceQuestion(str(group.name), len(others))
    price_group(db, group, price, by=by)


def create_item(
    db: Session, store_id: int, fields: dict[str, Any], *,
    source: str = "manual", share_name: bool = True, by: By = By(),
) -> PriceBookItem:
    """``share_name=False`` when the name is a stand-in ("Item 0123"):
    the item still links to a shared product that already exists, but
    never creates one under that name (Services/products.py).

    A cost that is sent was typed. A carton without one costs what its
    single does; its own is typed on it once it is there, and so is the
    right number in one that was deleted: one road with ``update_item``."""
    lock_store(db, store_id)
    pos_code, code_format = _code(fields)
    name = _name(fields)
    full = code_in_full(pos_code)
    if full != pos_code and not sold_as_they_are(db, store_id, [pos_code]):
        # A short barcode: the register sends its 12 digits. A code the
        # store made up may look like one, and is sold as it is.
        pos_code = full
    item = _item_with_code(db, store_id, pos_code)
    if item is not None and item.is_active:
        raise CatalogConflictError(
            f'An item with scan code "{item.pos_code}" already exists.'
        )
    _check_links(db, store_id, fields, int(item.id) if item is not None else None)
    shared: list[PriceBookItem] = []
    came_back, pack_was = item is not None, item and item.pack_of_item_id
    costs = to_cents(fields.get("cost") or 0)
    typed = costs > 0
    then: dict[str, Any] = {}
    if fields.get("pack_of_item_id") is not None:
        if typed:
            then["cost"], typed = fields["cost"], False
        units = fields.get("pack_units")
        if pack_was == fields["pack_of_item_id"] and units != item.pack_units:
            then["pack_units"] = units
            fields = {**fields, "pack_units": item.pack_units}
        single = live_item(db, store_id, int(fields["pack_of_item_id"]))
        costs = int(single.cost_cents or 0) * int(fields.get("pack_units") or 0)
    if item is None:
        item = PriceBookItem(store_id=store_id, pos_code=pos_code)
        near = _near(db, store_id, pos_code)
    else:
        near = _near(db, store_id, pos_code, str(item.pos_code))
    was = shelves(db, store_id, _roots(item, fields) | near)
    if came_back:
        # A deleted item of this code comes back with what was typed
        # now: nothing typed on it before stays behind. What its invoices
        # say still holds where nothing is typed.
        shared = family_of(db, item)
        blank = PriceBookItem.__table__.columns
        for key in (*_PLAIN, *_TEXT, *_MONEY.values(), "nacs_code", "receipt_name"):
            default = blank[key].default
            setattr(item, key, None if default is None else default.arg)
        type_case(item)
        item.typed_case_at = None
        item.price_cost_cents = 0       # nobody decided this price yet
        if costs:
            item.cost_cents = 0         # decided now, be it the same again
        item.pos_code = pos_code
        item.is_active = True
    item.pos_code_format = code_format
    item.name = name
    item.source = source
    _put(item, {
        "unit_of_measure": "each", "quantity_allowed": True, **fields,
    })
    db.add(item)
    if not set_price_and_cost(
        db, item, by=by, price_cents=to_cents(fields.get("price") or 0),
        cost_cents=costs, dated=typed,
    ):
        db.flush()
    if came_back and not typed:
        forget_cost(db, item)
    if item.pack_of_item_id is not None:
        _free_packs(db, item)
    if item.pack_of_item_id is None or item.pack_of_item_id != pack_was:
        part_ways(db, shared)
    if item.pack_of_item_id is not None:
        join_cost(db, item, by)
    keep_shelves(db, store_id, was)
    link_item(db, item, source=source, named=share_name)
    db.flush()
    if then:
        update_item(db, store_id, int(item.id), then, by=by)
    # Last: a price is decided beside what the others cost from now on.
    _price_the_group(
        db, item, by, agreed=bool(fields.get("price_whole_group")),
    )
    db.flush()
    return item


def update_item(
    db: Session, store_id: int, item_id: int, changes: dict[str, Any], *,
    by: By = By(),
) -> PriceBookItem:
    """Change what ``changes`` names and nothing else. A cost it names
    was typed by a person: what the page fills in by itself is not sent."""
    lock_store(db, store_id)
    item = live_item(db, store_id, item_id)
    _check_links(db, store_id, changes, item_id)
    # "Item 0123" is the stand-in for an item that came without a name.
    code_was, name_was = str(item.pos_code), str(item.name)
    named = not re.fullmatch(r"Item \d+", name_was)
    # A new scan code or another single changes nothing on the shelf.
    was: dict[int, Stock] = {}
    shared: list[PriceBookItem] = []
    relinked = (
        changes.get("pack_of_item_id", item.pack_of_item_id)
        != item.pack_of_item_id
    )
    recoded = "pos_code" in changes and _code(changes)[0] != code_was
    if recoded or relinked:
        near = _near(db, store_id, code_was, _code(changes)[0]) if recoded else set()
        was = shelves(db, store_id, _roots(item, changes) | near)
        shared = family_of(db, item)
    if "pos_code" in changes:
        pos_code, code_format = _code(changes)
        if recoded:
            _take_code(db, item, pos_code)
        item.pos_code, item.pos_code_format = pos_code, code_format
    if recoded and not relinked:
        # Before a new number in the carton: that one is a correction,
        # and does change the shelf.
        keep_shelves(db, store_id, was)
        was = {}
    if "name" in changes:
        item.name = _name(changes)
    group_was = item.price_group_id
    pack_was = (item.pack_of_item_id, item.pack_units)
    price_was, cost_was = int(item.price_cents or 0), int(item.cost_cents or 0)
    costs = to_cents(changes["cost"]) if "cost" in changes else cost_was
    if changes.get("pack_of_item_id") is not None and pack_was[0] is None:
        forget_counts(db, item)
        shared += _free_packs(db, item)
    _put(item, changes)
    pack_is = (item.pack_of_item_id, item.pack_units)
    if pack_is[0] != pack_was[0]:
        part_ways(db, shared)
    elif pack_is != pack_was:
        # It always held that many: what was bought of it did too.
        db.query(PurchaseInvoiceLine).filter_by(
            item_id=item.id, shelf_item_id=pack_is[0],
        ).update(
            {PurchaseInvoiceLine.shelf_units: pack_is[1]},
            synchronize_session="fetch",
        )
    # The carton of another now, its own cost taken off: as a new carton
    # without one, it says nothing about what the singles cost.
    emptied = not costs and pack_is[0] not in (None, pack_was[0])
    if pack_is[0] is not None and pack_is != pack_was and not emptied:
        join_cost(db, item, by)
    # As if it was linked first, and its cost typed after.
    typed = "cost" in changes and costs != int(item.cost_cents or 0)
    set_price_and_cost(
        db, item, by=by,
        price_cents=(
            to_cents(changes["price"]) if "price" in changes else price_was
        ),
        cost_cents=costs if typed or emptied else int(item.cost_cents or 0),
        dated=not costs or pack_is[0] is None,      # else ``share_cost`` does
    )
    if emptied:
        join_cost(db, item, by)
    elif typed:
        share_cost(db, item, by)
        if not costs:       # what its invoices say
            settle_costs(db, store_id, {family_root(item)}, by=by)
    keep_shelves(db, store_id, was)
    # A new code (or a first real name) may now match a shared
    # product; an item saved before the catalog existed links here.
    if "pos_code" in changes or "name" in changes:
        # A name nobody changed is not a name somebody gave: it must not
        # become the shared product's.
        renamed = str(item.name) != name_was
        link_item(
            db, item, source="manual", named=renamed or (recoded and named),
        )
    if int(item.price_cents) != price_was or item.price_group_id != group_was:
        _price_the_group(
            db, item, by, agreed=bool(changes.get("price_whole_group")),
        )
    db.flush()
    return item


def delete_item(db: Session, store_id: int, item_id: int) -> PriceBookItem:
    """Take an item off the price book. Past sales keep its cost and
    past invoices its name; an item sold together with it, or a carton
    that holds it, stands alone. Nobody follows its stock any more."""
    lock_store(db, store_id)
    item = live_item(db, store_id, item_id)
    if item.pack_of_item_id is None:
        forget_counts(db, item)
    db.query(PriceBookItem).filter_by(
        store_id=store_id, linked_item_id=item.id,
    ).update({PriceBookItem.linked_item_id: None}, synchronize_session=False)
    was = shelves(db, store_id, _near(db, store_id, str(item.pos_code)))
    part_ways(db, [item, *_free_packs(db, item)])
    item.is_active = False
    keep_shelves(db, store_id, was)
    return item


__all__ = [
    "create_item", "delete_item", "items_query", "live_item", "live_vendor",
    "update_item",
]
