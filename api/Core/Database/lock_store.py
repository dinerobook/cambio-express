"""Database — one thing at a time for one store."""
from __future__ import annotations

from sqlalchemy.orm import Session


def lock_store(db: Session, store_id: int) -> None:
    """Hold the store's row until this transaction ends, so two people
    (or two register files) doing the same work wait for each other.
    ``FOR NO KEY UPDATE``: a row that only points at the store is still
    written meanwhile. Read what the work decides on AFTER this. SQLite
    has one writer anyway and ignores it."""
    from api.Modules.Tenancy.Models import Store
    db.query(Store.id).filter(Store.id == store_id).with_for_update(
        key_share=True,
    ).first()


__all__ = ["lock_store"]
