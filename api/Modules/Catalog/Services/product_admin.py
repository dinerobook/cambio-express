"""System → Products: the superadmin's side of the shared products
(owner, 2026-12-25).

A store names a product the first time somebody scans it; here the
superadmin corrects that name or size, marks it checked, adds one or
takes one off.

* **A corrected name reaches the stores**: every item that still has the
  shared name takes the new one, the same for the size. An item a store
  named in its own words keeps them. Prices and costs are never touched,
  and nothing here says which store sells what.
* **Deleted stays deleted**: the row is kept, so the next store that
  scans the code does not bring it back. The stores' items stay. Adding
  the code here again brings it back.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Query, Session

from api.Core.Clock import utc_now
from api.Core.Sorting import order_by_slug
from api.Modules.Catalog.Models import PriceBookItem, Product
from api.Modules.Catalog.Services.barcodes import clean_code, normalize_scan_code
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)

SOURCE = "superadmin"

PRODUCT_SORT_COLUMNS: dict[str, Any] = {
    "name": func.lower(Product.name),
    "code": Product.gtin,
    "size": Product.size,
}


def products_query(
    db: Session, *, q: str = "", checked: bool | None = None,
    sort: str = "", direction: str = "asc",
) -> Query:
    query = db.query(Product).filter(Product.is_active.is_(True))
    needle = q.strip()
    if needle:
        words = [
            Product.name.icontains(needle, autoescape=True),
            Product.gtin.contains(clean_code(needle).upper(), autoescape=True),
        ]
        # A barcode in another spelling (no check digit, no zeros).
        key = normalize_scan_code(needle).key
        if key:
            words.append(Product.gtin == key)
        query = query.filter(or_(*words))
    if checked is not None:
        query = query.filter(Product.is_verified.is_(checked))
    return order_by_slug(
        query, PRODUCT_SORT_COLUMNS, sort, direction,
        default=(func.lower(Product.name), Product.id),
        tiebreak=(Product.id,),
    )


def find_product(db: Session, product_id: int) -> Product:
    product = db.query(Product).filter_by(id=product_id, is_active=True).first()
    if product is None:
        raise CatalogNotFoundError("Product not found.")
    return product


def _words(name: str, size: str) -> tuple[str, str]:
    name, size = " ".join(name.split()), " ".join(size.split())
    if not name:
        raise CatalogConflictError("Type the name.")
    return name, size


def create_product(
    db: Session, *, code: str, name: str, size: str, checked: bool,
) -> Product:
    scan = normalize_scan_code(code)
    if scan.kind == "store":
        raise CatalogConflictError(
            "A code this short is each store's own, so no product can have it."
        )
    if scan.key is None:
        raise CatalogConflictError("This is not a scan code.")
    name, size = _words(name, size)
    product = db.query(Product).filter_by(gtin=scan.key).first()
    if product is not None and product.is_active:
        raise CatalogConflictError(
            f'This code is already "{product.name}".'
        )
    if product is None:
        product = Product(
            gtin=scan.key, name=name, size=size, is_verified=checked,
            source=SOURCE,
        )
        db.add(product)
        db.flush()
        return product
    product.is_active = True
    _correct(db, product, name=name, size=size, checked=checked)
    return product


def _correct(
    db: Session, product: Product, *, name: str, size: str, checked: bool,
) -> int:
    """The new words on the product and on the items that had the old
    ones. How many items changed."""
    changed: set[int] = set()
    for column, attribute, old, new in (
        (PriceBookItem.name, "name", str(product.name), name),
        (PriceBookItem.size, "size", str(product.size), size),
    ):
        if old == new:
            continue
        same = db.query(PriceBookItem).filter(
            PriceBookItem.product_id == product.id, column == old,
        )
        changed.update(
            int(i) for (i,) in same.with_entities(PriceBookItem.id)
        )
        same.update(
            {attribute: new, "updated_at": utc_now()},
            synchronize_session=False,
        )
        setattr(product, attribute, new)
    product.is_verified = checked
    db.flush()
    return len(changed)


def update_product(
    db: Session, product_id: int, *, name: str, size: str, checked: bool,
) -> tuple[Product, int]:
    """Returns the product and how many store items took its new words."""
    product = find_product(db, product_id)
    name, size = _words(name, size)
    return product, _correct(db, product, name=name, size=size, checked=checked)


def delete_product(db: Session, product_id: int) -> Product:
    product = find_product(db, product_id)
    product.is_active = False
    db.flush()
    return product


__all__ = [
    "create_product", "delete_product", "find_product", "products_query",
    "update_product",
]
