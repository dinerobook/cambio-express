"""every store gets the starting P&L categories

Owner, 2026-12-23: the P&L lines came from an old spreadsheet; the ones
nobody uses leave the lists, and every store starts with the clean
categories the superadmin keeps (``msb_category_template``): the money
services list, plus the list of its own kind of business.

The superadmin's lists get the owner's approved names first
(``_tidy_lists``: only a row still named as it was shipped changes).

Data only, additive for a store: a name it already has (case and spaces
ignored, archived ones too: it was put away on purpose), or the old
name of the same thing (``_OLD_NAMES``), is skipped, and no row, tag or
figure is touched. A new category is empty, so no total moves. No
application import. Run again, it adds nothing.

Revision ID: c8f2a6d4b9e1
Revises: b5d8e1a3f7c2
Create Date: 2026-12-23 20:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8f2a6d4b9e1'
down_revision: Union[str, None] = 'b5d8e1a3f7c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_meta = sa.MetaData()
_store = sa.Table(
    "tenancy_store", _meta,
    sa.Column("id", sa.Integer, primary_key=True), sa.Column("business_type", sa.String),
)
_template = sa.Table(
    "msb_category_template", _meta,
    sa.Column("id", sa.Integer, primary_key=True), sa.Column("business_type", sa.String),
    sa.Column("section", sa.String), sa.Column("name", sa.String),
    sa.Column("parent", sa.String), sa.Column("position", sa.Integer),
    sa.Column("created_at", sa.DateTime), sa.Column("updated_at", sa.DateTime),
)
_category = sa.Table(
    "msb_monthly_pl_category", _meta,
    sa.Column("id", sa.Integer, primary_key=True), sa.Column("store_id", sa.Integer),
    sa.Column("name", sa.String), sa.Column("section", sa.String),
    sa.Column("parent", sa.String), sa.Column("archived_at", sa.DateTime),
    sa.Column("created_at", sa.DateTime), sa.Column("updated_at", sa.DateTime),
)

# New name -> the name it was shipped under (d8b4f2a6c1e3).
_OLD_NAMES = {
    "rent and utilities": "utilities",
    "water and trash": "water",
    "repairs and supplies": "repairs and maintenance",
}
_RENAMES = {
    "Utilities": "Rent and utilities",
    "Water": "Water and trash",
    "Repairs and maintenance": "Repairs and supplies",
}
# "Taxes and licenses" is a built-in line now; the other two are small
# enough for "Repairs and supplies" and "Miscellaneous" (money services
# list only).
_DROPS = {"msb": ("Licenses and permits", "Office supplies", "Security and alarm")}
_DROP_ALL = ("Licenses and permits",)
# (section, name, parent)
_NEW = (
    ("expense", "Accounting", "accounting_charges"),
    ("expense", "Legal", "accounting_charges"),
    ("expense", "Miscellaneous", ""),
    ("income", "Other income", ""),
)


def _key(name: object) -> str:
    return " ".join(str(name or "").split()).lower()


def _tidy_lists(bind: sa.Connection, now: datetime) -> None:
    kinds = [k for (k,) in bind.execute(sa.select(_template.c.business_type).distinct())]
    for kind in kinds:
        mine = _template.c.business_type == kind
        names = {
            _key(n) for (n,) in bind.execute(sa.select(_template.c.name).where(mine))
        }
        for old, new in _RENAMES.items():
            if _key(old) not in names or _key(new) in names:
                continue
            bind.execute(_template.update().where(mine, _template.c.name == old)
                         .values(name=new, updated_at=now))
            bind.execute(_template.update().where(mine, _template.c.parent == old)
                         .values(parent=new, updated_at=now))
            names.add(_key(new))
        has_subs = bind.execute(sa.select(_template.c.id).where(
            mine, _template.c.parent == "Rent")).first()
        if "rent and utilities" in names and has_subs is None:
            bind.execute(_template.update().where(
                mine, _template.c.name == "Rent", _template.c.parent == "",
            ).values(parent="Rent and utilities", updated_at=now))
        for name in _DROPS.get(kind, _DROP_ALL):
            used = bind.execute(sa.select(_template.c.id).where(
                mine, _template.c.parent == name)).first()
            if used is None:
                bind.execute(_template.delete().where(
                    mine, _template.c.name == name, _template.c.parent == ""))
        last = bind.execute(
            sa.select(sa.func.max(_template.c.position)).where(mine)).scalar() or 0
        for section, name, parent in _NEW:
            if _key(name) in names:
                continue
            last += 1
            bind.execute(_template.insert().values(
                business_type=kind, section=section, name=name, parent=parent,
                position=last, created_at=now, updated_at=now))


def _give_store(
    bind: sa.Connection, store_id: int, wanted: list[sa.Row], now: datetime,
) -> None:
    have: set[str] = set()
    tops: dict[str, str] = {}      # name -> the slug its sub-categories carry
    for c in bind.execute(sa.select(_category).where(_category.c.store_id == store_id)):
        have.add(_key(c.name))
        if not c.parent and c.archived_at is None:
            tops[_key(c.name)] = f"plc_{c.id}"
    listed = {_key(t.name) for t in wanted if not t.parent}

    def has(name: str) -> bool:
        return name in have or _OLD_NAMES.get(name, name) in have

    # Top level first, so a sub-category finds its parent.
    for t in sorted(wanted, key=lambda t: bool(t.parent)):
        name, under = _key(t.name), _key(t.parent)
        if has(name):
            continue
        parent = None
        if t.parent:
            parent = tops.get(under) or tops.get(_OLD_NAMES.get(under, under))
            if parent is None:
                if under in listed or under in have:
                    continue       # the store put that one away
                parent = str(t.parent)       # a built-in line's field
        new_id = bind.execute(_category.insert().values(
            store_id=store_id, name=t.name, section=t.section, parent=parent,
            created_at=now, updated_at=now,
        )).inserted_primary_key[0]
        have.add(name)
        if parent is None:
            tops[name] = f"plc_{new_id}"


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    _tidy_lists(bind, now)
    lists: dict[str, list[sa.Row]] = {}
    for t in bind.execute(sa.select(_template).order_by(_template.c.position, _template.c.id)):
        lists.setdefault(str(t.business_type), []).append(t)
    for store_id, kind in bind.execute(sa.select(_store.c.id, _store.c.business_type)).all():
        _give_store(
            bind, int(store_id),
            lists.get("msb", []) + lists.get(str(kind or ""), []), now)


def downgrade() -> None:
    """Nothing to undo: the categories are the stores' own now."""
