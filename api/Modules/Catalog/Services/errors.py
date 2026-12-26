"""What a Catalog service refuses; the Controllers answer 404 / 409."""


class CatalogNotFoundError(Exception):
    pass


class CatalogConflictError(Exception):
    """Something in the store's catalog stands in the way: a name or a
    scan code already used, a price that would change other items."""


__all__ = ["CatalogConflictError", "CatalogNotFoundError"]
