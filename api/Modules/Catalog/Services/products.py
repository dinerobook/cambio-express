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
    ScanCode, normalize_scan_code, short_barcode_in_full,
)

NAME_MAX = 160
SIZE_MAX = 40
# How many keys one IN (...) query carries.
_CHUNK = 500


@dataclass(frozen=True)
class ProductSeed:
    key: str
    name: str
    size: str = ""


def _chunks(values: list[str]) -> Iterable[list[str]]:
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


def _known_as(db: Session, store_id: int, code: ScanCode) -> ScanLookup:
    product = (
        db.query(Product).filter(Product.gtin == code.key).first()
        if code.key else None
    )
    item = None
    if code.kind != "invalid":
        item = (
            db.query(PriceBookItem)
              .filter_by(store_id=store_id, pos_code=code.raw, is_active=True)
              .first()
        )
    if item is None and product is not None:
        item = (
            db.query(PriceBookItem)
              .filter_by(
                  store_id=store_id, product_id=product.id, is_active=True,
              )
              .order_by(PriceBookItem.id)
              .first()
        )
    if product is not None and not product.is_active:
        product = None
    return ScanLookup(code=code, item=item, product=product)


def lookup_scan_code(db: Session, store_id: int, raw: str) -> ScanLookup:
    """What the price book knows about a scanned code. A short barcode
    the store does not have is looked up by its 12 digits too.
    Read-only."""
    found = _known_as(db, store_id, normalize_scan_code(raw))
    full = short_barcode_in_full(raw)
    if found.item is not None or full is None:
        return found
    long = _known_as(db, store_id, normalize_scan_code(full))
    return ScanLookup(
        code=found.code, item=long.item,
        product=found.product or long.product,
    )


__all__ = [
    "ProductSeed", "ScanLookup", "ensure_products", "link_item",
    "lookup_scan_code", "products_by_key",
]
