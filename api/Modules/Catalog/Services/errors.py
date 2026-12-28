"""What a Catalog service refuses; the Controllers answer 404 / 409."""
from datetime import date


class CatalogNotFoundError(Exception):
    pass


class CatalogConflictError(Exception):
    """Something in the store's catalog stands in the way: a name or a
    scan code already used."""


class GroupPriceQuestion(CatalogConflictError):
    """The new price is the price of every item in the group: the person
    says yes first (``price_whole_group``)."""

    def __init__(self, group: str, count: int) -> None:
        super().__init__(
            f'This price also changes {count} more in the price group "{group}".'
        )
        self.group = group
        self.count = count


class CountQuestion(CatalogConflictError):
    """Goods on this invoice were counted the day they came: the person
    says whether they came after the count (``came_after_count``)."""

    def __init__(self, item: str, more: int, day: date) -> None:
        super().__init__(
            f'"{item}" was counted on {day.isoformat()}. Did these goods '
            "come (or go back) before the count, or after?"
        )
        # That day: today for an invoice dated ahead.
        self.day = day
        self.item = item
        # How many other items on it were counted that day too.
        self.more = more


class SameInvoiceQuestion(CatalogConflictError):
    """One much like it is saved already: is it the same paper typed
    again, or another one (``another_paper``)?"""

    def __init__(
        self, invoice_id: int, number: str, day: date, total_cents: int,
    ) -> None:
        super().__init__(
            f'Invoice "{number}" of this vendor looks like the same paper.'
        )
        self.invoice_id = invoice_id
        self.number = number
        self.day = day
        self.total_cents = total_cents


__all__ = [
    "CatalogConflictError", "CatalogNotFoundError", "CountQuestion",
    "GroupPriceQuestion", "SameInvoiceQuestion",
]
