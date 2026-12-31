"""Goods of a deleted item that wait on an invoice nobody verified yet.

Verified as it was, their line would put them on the shelf of an item
the price book no longer has: bought, paid for and nowhere to be seen.
So the line is a new item's again, its code and boxes filled from the
deleted one, and Verify makes it anew (``invoice_lines.make_new_items``).
Goods that only went back need no item, and what is in the stock already
stays the past it is.
"""
from __future__ import annotations

from itertools import groupby
from typing import Iterable

from sqlalchemy.orm import Session, joinedload

from api.Modules.Catalog.Models import (
    PriceBookItem, PurchaseInvoice, PurchaseInvoiceLine,
)


def as_new(lines: Iterable[PurchaseInvoiceLine]) -> list[PurchaseInvoiceLine]:
    """``lines``: those of one invoice. Which of them it turned."""
    waiting = [
        line for line in lines
        if line.item is not None and not line.item.is_active
        and line.shelf_item_id is None
    ]
    came = {line.item_id for line in waiting if not line.is_return}
    turned = [line for line in waiting if line.item_id in came]
    # Goods that go back say no price: theirs is on the line that came in.
    typed = {
        line.item_id: line.new_price_cents
        for line in turned if line.new_price_cents
    }
    for line in turned:
        item = line.item
        if line.buy_unit == "case" and not line.units_per_case:
            line.units_per_case = item.case_size
        line.new_code = item.pos_code
        line.description = item.name
        line.new_department_id = item.department_id
        # One typed on the line is the newer word.
        line.new_price_cents = (
            typed.get(line.item_id) or int(item.price_cents or 0) or None
        )
        line.item = line.item_id = None
    return turned


def forget_deleted(db: Session, item: PriceBookItem) -> None:
    """``item`` was just deleted: on every invoice it waits on."""
    lines = (
        db.query(PurchaseInvoiceLine)
          .join(PurchaseInvoice, PurchaseInvoice.id == PurchaseInvoiceLine.invoice_id)
          .options(joinedload(PurchaseInvoiceLine.item))
          .filter(
              PurchaseInvoiceLine.item_id == item.id,
              PurchaseInvoice.verified_at.is_(None),
          )
          .order_by(PurchaseInvoiceLine.invoice_id, PurchaseInvoiceLine.id)
          .all()
    )
    for _invoice, its in groupby(lines, key=lambda line: line.invoice_id):
        as_new(its)


__all__ = ["as_new", "forget_deleted"]
