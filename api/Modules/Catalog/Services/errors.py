"""What a Catalog service refuses; the Controllers answer 404 / 409."""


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
    """Goods on this invoice were counted on its own date: the person
    says whether they came after the count (``came_after_count``)."""

    def __init__(self, item: str, more: int) -> None:
        super().__init__(
            f'"{item}" was counted on the date of this invoice. Did these '
            "goods come (or go back) before the count, or after?"
        )
        self.item = item
        # How many other items on it were counted that day too.
        self.more = more


__all__ = [
    "CatalogConflictError", "CatalogNotFoundError", "CountQuestion",
    "GroupPriceQuestion",
]
