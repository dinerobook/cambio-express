"""The register's price on the price book (owner, 2026-12-25: "agar xml
arae ho toh price update kardo").

Each sale the register sends names its items by scan code with their
shelf price (``RegularSellPrice``, one unit). When that differs from the
price book and the sale is newer than the price there, the item takes
it, with "Register" in its price history.

* Only items the store already has: nothing is added by the register.
* Only when the REGISTER's price changes (``register_price_cents`` is
  the last one it sold at). A price a person set here stays while the
  register still sells at the old one; Prices to check lists it as one
  to change at the register.
* An older sale that arrives late changes nothing (``price_at``,
  ``register_price_at``).
* Sales only: a refund, a voided line, training, a line whose price the
  cashier typed, fuel, or no price at all says nothing about the shelf.
* An item whose price is typed at the register keeps what it has.
* The other items of its price group change when they are sold: the
  register spoke about this one.

Measured on two real stores' journals (2026-12-25): of 8,111 codes sold,
20 had two prices on one day, so a day is followed sale by sale.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, Iterable

from sqlalchemy.orm import Session

from api.Core.Clock import local_to_utc
from api.Modules.Catalog.Models import PriceBookItem, Product
from api.Modules.Catalog.Services.barcodes import normalize_scan_code
from api.Modules.Catalog.Services.prices import By, set_price_and_cost
from api.Modules.Tenancy.Models import Store

if TYPE_CHECKING:
    from api.Modules.PosImport.Services.naxml import PjrEvent

REGISTER = By("register", "Register")
# How many codes one IN (...) query carries.
_CHUNK = 500


def _newest_prices(
    events: Iterable[PjrEvent],
) -> dict[str, tuple[datetime, int]]:
    """Scan code → when it was last sold and its shelf price then."""
    newest: dict[str, tuple[datetime, int]] = {}
    for event in events:
        sold_at = event.ended_at or event.started_at
        if (
            event.kind != "sale" or event.training_mode or event.suspended
            or sold_at is None
        ):
            continue
        for line in event.items:
            code = (line.pos_code or "").strip()
            if (
                not code or line.is_fuel or line.status != "normal"
                or line.quantity <= 0 or line.regular_price_cents <= 0
                or line.price_override_cents is not None
            ):
                continue
            if code not in newest or sold_at >= newest[code][0]:
                newest[code] = (sold_at, line.regular_price_cents)
    return newest


def _items_by_code(
    db: Session, store_id: int, codes: list[str],
) -> dict[str, PriceBookItem]:
    """The store's item for each code: the same spelling, else another
    spelling of the same barcode."""
    found: dict[str, PriceBookItem] = {}
    for i in range(0, len(codes), _CHUNK):
        for item in db.query(PriceBookItem).filter(
            PriceBookItem.store_id == store_id,
            PriceBookItem.is_active.is_(True),
            PriceBookItem.pos_code.in_(codes[i:i + _CHUNK]),
        ):
            found[str(item.pos_code)] = item
    keys = {
        key: code for code in codes if code not in found
        if (key := normalize_scan_code(code).key) is not None
    }
    wanted = sorted(keys)
    for i in range(0, len(wanted), _CHUNK):
        for item, key in (
            db.query(PriceBookItem, Product.gtin)
              .join(Product, Product.id == PriceBookItem.product_id)
              .filter(
                  PriceBookItem.store_id == store_id,
                  PriceBookItem.is_active.is_(True),
                  Product.gtin.in_(wanted[i:i + _CHUNK]),
              )
              .order_by(PriceBookItem.id.desc())
        ):
            found[keys[str(key)]] = item
    return found


def take_register_prices(
    db: Session, store_id: int, events: Iterable[PjrEvent],
) -> int:
    """The shelf prices of these sales, on the store's items. How many
    items changed. The caller commits."""
    newest = _newest_prices(events)
    if not newest:
        return 0
    items = _items_by_code(db, store_id, sorted(newest))
    if not items:
        return 0
    zone = db.query(Store.timezone).filter_by(id=store_id).scalar()
    changed = 0
    item: Any
    for code, item in items.items():
        sold_at, price_cents = newest[code]
        at = local_to_utc(sold_at, zone)
        assert at is not None
        if item.register_price_at is not None and item.register_price_at > at:
            continue
        said = item.register_price_cents
        if said == price_cents:
            item.register_price_at = item.register_price_at or at
            continue
        item.register_price_cents, item.register_price_at = price_cents, at
        if item.price_required or (
            item.price_at is not None and item.price_at >= at
        ):
            continue
        changed += set_price_and_cost(
            db, item, price_cents=price_cents,
            cost_cents=int(item.cost_cents or 0), by=REGISTER, at=at,
        )
    db.flush()
    return changed


__all__ = ["take_register_prices"]
