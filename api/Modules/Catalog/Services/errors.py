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


__all__ = ["CatalogConflictError", "CatalogNotFoundError", "GroupPriceQuestion"]
