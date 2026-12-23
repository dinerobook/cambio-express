"""The one row of a table for a key, made when it is not there."""
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def one_row(db: Session, model: Any, which: dict[str, Any], **first: Any) -> Any:
    """The one row of ``which`` (the columns of the table's unique key),
    made with ``first`` when it is not there. Two people saving the
    same thing at once both get it."""
    found = db.query(model).filter_by(**which).first()
    if found is not None:
        return found
    row = model(**which, **first)
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return db.query(model).filter_by(**which).one()
    return row


__all__ = ["one_row"]
