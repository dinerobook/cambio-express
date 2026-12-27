"""The universal product catalog (``retail_product``).

Every store keeps its own price-book item (price, cost, department,
tax, vendor). When the item's scan code is a shared one (5 characters
or more, ``barcodes.py``) it also points at one ``Product`` row, so the
next store that scans the same code gets the name and size filled in.

* The first store to bring a code names it; later stores never
  overwrite the shared name (their own wording stays on their item).
  Only the superadmin corrects it (``product_admin.py``).
* An item with no real name (an import row without a description gets
  a stand-in like "Item 0123") never creates a product: it only links
  to one that already exists.
* A product the superadmin deleted is not made again by a store and
  fills nothing in; the items that had it stay as they are.
* Nothing here reads or returns another store's price, cost or item.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, cast

from sqlalchemy import Table, insert as sa_insert
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import PriceBookItem, Product
from api.Modules.Catalog.Services.barcodes import (
    ScanCode, keys_of, normalize_scan_code, short_barcode_in_full, spellings,
)
from api.Modules.Catalog.Services.register_items import sold_as_they_are

NAME_MAX = 160
SIZE_MAX = 40
# How many keys one IN (...) query carries.
_CHUNK = 500


@dataclass(frozen=True)
class ProductSeed:
    key: str
    name: str
    size: str = ""


def _chunks(values: list[Any]) -> Iterable[list[Any]]:
    for i in range(0, len(values), _CHUNK):
        yield values[i:i + _CHUNK]


def products_by_key(
    db: Session, keys: Iterable[str], *, deleted: bool = False,
) -> dict[str, Product]:
    """The products of these keys; ``deleted`` = those the superadmin
    took off too."""
    wanted = sorted({k for k in keys if k})
    found: dict[str, Product] = {}
    for part in _chunks(wanted):
        query = db.query(Product).filter(Product.gtin.in_(part))
        if not deleted:
            query = query.filter(Product.is_active.is_(True))
        for p in query.all():
            found[str(p.gtin)] = p
    return found


def _insert_ignoring_existing(
    db: Session, rows: list[dict[str, Any]],
) -> None:
    """INSERT the rows, skipping any code another request created in
    the meantime (two stores importing the same file at once)."""
    if not rows:
        return
    dialect = db.get_bind().dialect.name
    table = cast(Table, Product.__table__)
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        db.execute(
            pg_insert(table).on_conflict_do_nothing(index_elements=["gtin"]),
            rows,
        )
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert
        db.execute(
            sqlite_insert(table).on_conflict_do_nothing(index_elements=["gtin"]),
            rows,
        )
    else:  # pragma: no cover — prod is Postgres, tests SQLite
        db.execute(sa_insert(table), rows)


def ensure_products(
    db: Session, seeds: Iterable[ProductSeed], *, source: str,
) -> tuple[dict[str, Product], int]:
    """Product rows for every seed, creating the missing ones.
    Returns ``(key → Product, how many were created)``. Existing rows
    are never changed; a deleted one is neither made again nor
    returned."""
    by_key: dict[str, ProductSeed] = {}
    for s in seeds:
        name = s.name.strip()[:NAME_MAX]
        if s.key and name and s.key not in by_key:
            by_key[s.key] = ProductSeed(s.key, name, s.size.strip()[:SIZE_MAX])
    have = products_by_key(db, by_key, deleted=True)
    missing = [
        {"gtin": k, "name": s.name, "size": s.size, "source": source[:20]}
        for k, s in by_key.items() if k not in have
    ]
    if missing:
        db.flush()
        _insert_ignoring_existing(db, missing)
        have.update(products_by_key(db, [str(m["gtin"]) for m in missing]))
    return {k: p for k, p in have.items() if p.is_active}, len(missing)


def link_item(
    db: Session, item: PriceBookItem, *, source: str, named: bool = True,
) -> ScanCode:
    """Point ``item.product_id`` at the shared product for its scan
    code (creating the product when the item has a real name), or clear
    it for a code of its own. Returns the normalized code."""
    code = normalize_scan_code(item.pos_code)
    if code.key is None:
        item.product_id = None
        return code
    if named:
        products, _ = ensure_products(
            db,
            [ProductSeed(code.key, str(item.name or ""), str(item.size or ""))],
            source=source,
        )
    else:
        products = products_by_key(db, [code.key])
    product = products.get(code.key)
    item.product_id = product.id if product is not None else None
    return code


@dataclass(frozen=True)
class ScanLookup:
    code: ScanCode
    # This store's own item for the code (same spelling, or another
    # spelling of the same barcode). None when the store does not sell it,
    # or deleted it.
    item: PriceBookItem | None
    # The shared product, when someone has named the code.
    product: Product | None


def items_by_barcode(
    db: Session, store_id: int, raws: Iterable[str], *,
    deleted: bool = False, but: int | None = None,
) -> dict[str, PriceBookItem]:
    """The store's item of each of these barcodes, by the code as it was
    given, whichever way either is written: with or without its first
    zeros or its check digit, a can's short one or its 12 digits. One
    barcode is one item. ``deleted``: the deleted ones instead; ``but``:
    not this one."""
    ways = {raw: ways for raw in raws if len(ways := spellings(raw)) > 1}
    there: dict[str, PriceBookItem] = {}
    for part in _chunks(sorted({way for some in ways.values() for way in some})):
        for item in db.query(PriceBookItem).filter(
            PriceBookItem.store_id == store_id,
            PriceBookItem.is_active.is_(not deleted),
            PriceBookItem.pos_code.in_(part),
        ).order_by(PriceBookItem.id):
            if item.id != but:
                there[str(item.pos_code)] = item
    if not there:
        return {}
    own = sold_as_they_are(db, store_id, (*ways, *there))
    found: dict[str, PriceBookItem] = {}
    for raw, some in ways.items():
        keys = set(keys_of(raw, own))
        item = next((
            there[way] for way in some
            if way in there and not keys.isdisjoint(keys_of(way, own))
        ), None)
        if item is not None:
            found[raw] = item
    return found


def lookup_scan_codes(
    db: Session, store_id: int, raws: Iterable[str],
) -> dict[str, ScanLookup]:
    """What the price book knows about these scanned codes, by the code
    as it was given. The shared product of a short barcode is looked up
    by its 12 digits too. Read-only, and a handful of queries however
    many codes there are."""
    ways: dict[str, list[ScanCode]] = {}
    for raw in raws:
        full = short_barcode_in_full(raw)
        ways[raw] = [
            normalize_scan_code(one) for one in (raw, full) if one is not None
        ]
    codes = [code for both in ways.values() for code in both]
    products = products_by_key(
        db, (code.key for code in codes if code.key), deleted=True,
    )

    def items_by(column: Any, wanted: set[Any]) -> dict[Any, PriceBookItem]:
        found: dict[Any, PriceBookItem] = {}
        for part in _chunks(sorted(wanted)):
            for item in db.query(PriceBookItem).filter(
                PriceBookItem.store_id == store_id,
                PriceBookItem.is_active.is_(True), column.in_(part),
            ).order_by(PriceBookItem.id):
                found.setdefault(getattr(item, column.key), item)
        return found

    by_code = items_by(
        PriceBookItem.pos_code, {both[0].raw for both in ways.values() if both[0].raw},
    )
    by_barcode = items_by_barcode(
        db, store_id, [raw for raw, both in ways.items() if both[0].raw not in by_code],
    )
    # A code somebody made up, in other letters ("abc12", "ABC12").
    by_product = items_by(PriceBookItem.product_id, {
        int(products[code.key].id) for code in codes
        if code.kind == "custom" and code.key in products
    })

    out: dict[str, ScanLookup] = {}
    for raw, both in ways.items():
        known = [products[code.key] for code in both if code.key in products]
        item = by_code.get(both[0].raw) or by_barcode.get(raw)
        if item is None and both[0].kind == "custom" and both[0].key in products:
            item = by_product.get(products[both[0].key].id)
        out[raw] = ScanLookup(
            code=both[0], item=item,
            product=next((product for product in known if product.is_active), None),
        )
    return out


def lookup_scan_code(db: Session, store_id: int, raw: str) -> ScanLookup:
    return lookup_scan_codes(db, store_id, [raw])[raw]


__all__ = [
    "ProductSeed", "ScanLookup", "ensure_products", "items_by_barcode",
    "link_item", "lookup_scan_code", "lookup_scan_codes", "products_by_key",
]
