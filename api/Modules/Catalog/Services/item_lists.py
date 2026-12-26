"""The two lists a store keeps for its items: categories and price
groups. A category only helps finding items; the items of a price group
share one price.
"""
from __future__ import annotations

from typing import Any, TypeVar

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from api.Modules.Catalog.Models import (
    ItemCategory, PriceBookItem, PriceGroup,
)
from api.Modules.Catalog.Services.errors import (
    CatalogConflictError, CatalogNotFoundError,
)
from api.Modules.Catalog.Services.prices import By, set_price_and_cost

ListRow = TypeVar("ListRow", ItemCategory, PriceGroup)

_ITEM_COLUMN: dict[Any, Any] = {
    ItemCategory: PriceBookItem.category_id,
    PriceGroup: PriceBookItem.price_group_id,
}
_WORD: dict[Any, str] = {ItemCategory: "category", PriceGroup: "price group"}


def list_rows(
    db: Session, store_id: int, model: type[ListRow],
) -> list[tuple[ListRow, int]]:
    """The store's list with how many items each row has, A to Z."""
    return (
        db.query(model, func.count(PriceBookItem.id))
          .outerjoin(PriceBookItem, and_(
              _ITEM_COLUMN[model] == model.id,
              PriceBookItem.is_active.is_(True),
          ))
          .filter(model.store_id == store_id)
          .group_by(model.id)
          .order_by(func.lower(model.name), model.id)
          .all()
    )


def item_count(db: Session, row: ItemCategory | PriceGroup) -> int:
    return int(
        db.query(func.count(PriceBookItem.id))
          .filter(
              _ITEM_COLUMN[type(row)] == row.id,
              PriceBookItem.is_active.is_(True),
          )
          .scalar() or 0
    )


def find_row(
    db: Session, store_id: int, model: type[ListRow], row_id: int,
) -> ListRow:
    row = db.query(model).filter_by(id=row_id, store_id=store_id).first()
    if row is None:
        raise CatalogNotFoundError(f"{_WORD[model].capitalize()} not found.")
    return row


def _free_name(
    db: Session, store_id: int, model: type[ListRow], name: str,
    row_id: int | None = None,
) -> str:
    name = " ".join(name.split())
    if not name:
        raise CatalogConflictError("Type a name.")
    same = (
        db.query(model)
          .filter(model.store_id == store_id, func.lower(model.name) == name.lower())
          .first()
    )
    if same is not None and same.id != row_id:
        raise CatalogConflictError(
            f'There is already a {_WORD[model]} called "{same.name}".'
        )
    return name


def add_row(
    db: Session, store_id: int, model: type[ListRow], name: str,
) -> ListRow:
    row = model(store_id=store_id, name=_free_name(db, store_id, model, name))
    db.add(row)
    db.flush()
    return row


def rename_row(
    db: Session, store_id: int, model: type[ListRow], row_id: int, name: str,
) -> ListRow:
    row = find_row(db, store_id, model, row_id)
    row.name = _free_name(db, store_id, model, name, row_id)
    db.flush()
    return row


def change_items(
    db: Session, row: ItemCategory | PriceGroup, *,
    add: list[int], remove: list[int],
) -> tuple[int, int]:
    """Put items in a list and take others out: how many each way. One
    in another list of the kind leaves it. An item that is not the
    store's stops the whole change."""
    column = _ITEM_COLUMN[type(row)]
    joining, leaving = set(add), set(remove) - set(add)
    mine = db.query(PriceBookItem).filter(
        PriceBookItem.store_id == row.store_id,
        PriceBookItem.is_active.is_(True),
    )
    if mine.filter(PriceBookItem.id.in_(joining)).count() != len(joining):
        raise CatalogNotFoundError("Item not found.")
    added = mine.filter(
        PriceBookItem.id.in_(joining), column.is_distinct_from(row.id),
    ).update({column: row.id}, synchronize_session="fetch")
    removed = mine.filter(
        PriceBookItem.id.in_(leaving), column == row.id,
    ).update({column: None}, synchronize_session="fetch")
    db.flush()
    return added, removed


def delete_row(
    db: Session, store_id: int, model: type[ListRow], row_id: int,
) -> ListRow:
    """Take one off the list. Its items stay, with none."""
    row = find_row(db, store_id, model, row_id)
    column = _ITEM_COLUMN[model]
    db.query(PriceBookItem).filter(
        PriceBookItem.store_id == store_id, column == row_id,
    ).update({column: None}, synchronize_session=False)
    db.delete(row)
    db.flush()
    return row


# ── Price groups ───────────────────────────────────────────


def group_price(db: Session, group_id: int) -> int | None:
    """What the group's items cost the customer: the price set last.
    None while it has no item."""
    found = (
        db.query(PriceBookItem.price_cents)
          .filter(
              PriceBookItem.price_group_id == group_id,
              PriceBookItem.is_active.is_(True),
          )
          .order_by(PriceBookItem.price_at.desc(), PriceBookItem.id.desc())
          .first()
    )
    return None if found is None else int(found[0])


def others_at_another_price(
    db: Session, group_id: int, price_cents: int, *, item_id: int | None = None,
) -> list[PriceBookItem]:
    query = db.query(PriceBookItem).filter(
        PriceBookItem.price_group_id == group_id,
        PriceBookItem.is_active.is_(True),
        PriceBookItem.price_cents != price_cents,
    )
    if item_id is not None:
        query = query.filter(PriceBookItem.id != item_id)
    return query.all()


def change_group_items(
    db: Session, group: PriceGroup, *,
    add: list[int], remove: list[int], price_cents: int | None, by: By,
) -> tuple[int, int, int]:
    """The same for a price group, whose items then cost the same: the
    price that was sent, else the group's own, else the one the new
    items already share. Also how many got a new price."""
    if price_cents is None:
        price_cents = group_price(db, int(group.id))
    added, removed = change_items(db, group, add=add, remove=remove)
    if not add:
        return added, removed, 0
    if not price_cents:
        prices = {
            int(cents or 0) for (cents,) in
            db.query(PriceBookItem.price_cents)
              .filter(PriceBookItem.id.in_(set(add)))
        }
        price_cents = prices.pop() if len(prices) == 1 else 0
    if not price_cents:
        raise CatalogConflictError("Type the price of this group.")
    return added, removed, price_group(db, group, price_cents, by=by)


def price_group(
    db: Session, group: PriceGroup, price_cents: int, *, by: By,
) -> int:
    """One price for every item of the group. How many changed."""
    items = others_at_another_price(db, int(group.id), price_cents)
    for item in items:
        set_price_and_cost(
            db, item, price_cents=price_cents,
            cost_cents=int(item.cost_cents or 0),
            by=By("group", by.name),
        )
    db.flush()
    return len(items)


__all__ = [
    "add_row", "change_group_items", "change_items", "delete_row",
    "find_row", "group_price", "item_count",
    "list_rows", "others_at_another_price", "price_group", "rename_row",
]
