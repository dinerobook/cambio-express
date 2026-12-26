"""Catalog — Services.

Vendors here; items in ``items.py``, their categories and price groups
in ``item_lists.py``, prices over time in ``prices.py`` and
``register_prices.py``, purchase invoices in ``invoices.py``, costs by
date in ``item_costs.py``, Prices to check in ``price_checks.py``, stock
in ``stock.py``, the shared products in ``products.py`` and
``product_admin.py``. All store
lookups pin to ``store_id`` — cross-store access is impossible by
construction. Raise typed errors; the Controllers translate them
to 404/422 so the service layer stays HTTP-free.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import PriceBookItem, PurchaseInvoice, Vendor
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)
from api.Modules.Catalog.Services.invoices import (
    create_invoice, delete_invoice, invoices_query, live_invoice,
    update_invoice,
)
from api.Modules.Catalog.Services.items import (
    create_item, delete_item, items_query, live_item, live_vendor, update_item,
)

# An item or a vendor is deleted, never switched off (owner,
# 2026-12-25). ``is_active`` False means deleted: the row stays, so past
# invoices and the cost of past sales keep it, and it is on no list and
# in no picker. Adding the same scan code / name brings that row back.


# ── Vendors ────────────────────────────────────────────────


def list_vendors(
    db: Session, store_id: int, *, with_invoices: bool = False,
) -> list[tuple[Vendor, int]]:
    """Vendors with their linked-item counts, name order.
    ``with_invoices``: deleted ones the store still has an invoice of
    too, so those invoices can be looked up by vendor."""
    q = (
        db.query(Vendor, func.count(PriceBookItem.id))
          .outerjoin(PriceBookItem, and_(
              PriceBookItem.vendor_id == Vendor.id,
              PriceBookItem.is_active.is_(True),
          ))
          .filter(Vendor.store_id == store_id)
    )
    if with_invoices:
        q = q.filter(or_(
            Vendor.is_active.is_(True),
            Vendor.id.in_(
                db.query(PurchaseInvoice.vendor_id)
                  .filter(PurchaseInvoice.store_id == store_id)
            ),
        ))
    else:
        q = q.filter(Vendor.is_active.is_(True))
    return q.group_by(Vendor.id).order_by(Vendor.name).all()


def _vendor_named(db: Session, store_id: int, name: str) -> Vendor | None:
    return (
        db.query(Vendor)
          .filter(
              Vendor.store_id == store_id,
              func.lower(Vendor.name) == name.lower(),
          )
          # Two spellings of one name: the one in use answers.
          .order_by(Vendor.is_active.desc(), Vendor.id)
          .first()
    )


def create_vendor(db: Session, store_id: int, fields: dict[str, Any]) -> Vendor:
    name = str(fields["name"]).strip()
    if not name:
        raise CatalogConflictError("Vendor name is required.")
    vendor = _vendor_named(db, store_id, name)
    if vendor is not None and vendor.is_active:
        raise CatalogConflictError(f'A vendor named "{name}" already exists.')
    if vendor is None:
        vendor = Vendor(store_id=store_id)
        db.add(vendor)
    vendor.name = name
    for field in ("contact_name", "phone", "email", "account_number", "notes"):
        setattr(vendor, field, str(fields.get(field) or "").strip())
    vendor.is_active = True
    db.flush()
    return vendor


def update_vendor(
    db: Session, store_id: int, vendor_id: int, changes: dict[str, Any],
) -> Vendor:
    vendor = live_vendor(db, store_id, vendor_id)
    if "name" in changes and changes["name"] is not None:
        name = str(changes["name"]).strip()
        if not name:
            raise CatalogConflictError("Vendor name is required.")
        same = _vendor_named(db, store_id, name)
        if same is not None and same.id != vendor.id:
            raise CatalogConflictError(
                f'A vendor named "{name}" already exists.' if same.is_active
                else f'A deleted vendor is named "{name}". Add it again '
                     "to bring it back."
            )
        vendor.name = name
    for field in ("contact_name", "phone", "email", "account_number", "notes"):
        if field in changes and changes[field] is not None:
            setattr(vendor, field, str(changes[field]).strip())
    db.flush()
    return vendor


def delete_vendor(db: Session, store_id: int, vendor_id: int) -> Vendor:
    """Take a vendor off the list. Its invoices stay under its name;
    its items stay, with no vendor."""
    vendor = live_vendor(db, store_id, vendor_id)
    db.query(PriceBookItem).filter_by(
        store_id=store_id, vendor_id=vendor.id,
    ).update({PriceBookItem.vendor_id: None}, synchronize_session=False)
    vendor.is_active = False
    db.flush()
    return vendor


__all__ = [
    "CatalogConflictError",
    "CatalogNotFoundError",
    "create_invoice",
    "create_item",
    "create_vendor",
    "delete_invoice",
    "delete_item",
    "delete_vendor",
    "invoices_query",
    "items_query",
    "list_vendors",
    "live_item",
    "live_invoice", "update_invoice",
    "update_item",
    "update_vendor",
]
