"""drop the columns the models let go of on 2026-12-28

The second half of that day's clean-up (``alembic/CLAUDE.md`` "What a
removal takes out of the app"): the release that stopped mapping these
is live, so the server that still named them is gone. Nothing reads any
of them:

* ``retail_department``: nine boxes that are not in Gilbarco's
  Department Maintenance (owner, 2026-12-23), a parent department among
  them.
* ``retail_department_type``: ``default_track_inventory`` and
  ``enable_margin``, the defaults of two of those boxes.
* ``retail_fuel_grade.sort_order``, ``retail_product.brand`` and
  ``nacs_code``, ``tenancy_user.module_access``: no page ever asked for
  them.

``retail_store_daily_entry.fuel_gallons`` is not one of them: it holds
figures a person typed and waits for the owner's word.

The downgrade makes every column again, empty.

Idempotent. A migration never imports application code.

Revision ID: b8e4d2f7a9c3
Revises: a6c1e8f4b2d7
Create Date: 2026-12-29 12:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8e4d2f7a9c3'
down_revision: Union[str, None] = 'a6c1e8f4b2d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _switch(name: str) -> sa.Column:
    return sa.Column(
        name, sa.Boolean(), nullable=False, server_default=sa.false(),
    )


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(
        name, sa.String(length), nullable=False, server_default="",
    )


def _order() -> sa.Column:
    return sa.Column(
        "sort_order", sa.Integer(), nullable=False, server_default="0",
    )


def _retired() -> dict[str, list[sa.Column]]:
    """The columns that go, as they were made. The logins' first: every
    request reads that table before a store's own, so nobody waits for
    the other the wrong way round."""
    return {
        "tenancy_user": [
            sa.Column("module_access", sa.String(300), nullable=True),
        ],
        "retail_department": [
            sa.Column("parent_id", sa.Integer(), nullable=True),
            _order(),
            _switch("track_inventory"),
            sa.Column("retail_margin", sa.Float(), nullable=True),
            sa.Column("min_ring_cents", sa.BigInteger(), nullable=True),
            sa.Column("max_ring_cents", sa.BigInteger(), nullable=True),
            _switch("age_time_restricted"),
            _switch("import_to_deli"),
            _text("pos_icon", 40),
        ],
        "retail_department_type": [
            _switch("default_track_inventory"), _switch("enable_margin"),
        ],
        "retail_fuel_grade": [_order()],
        "retail_product": [_text("brand", 100), _text("nacs_code", 10)],
    }


def _columns(table: str) -> set[str]:
    insp = inspect(op.get_bind())
    if not insp.has_table(table):
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    for table, columns in _retired().items():
        have = _columns(table)
        gone = [c.name for c in columns if c.name in have]
        if gone:
            # ``parent_id`` takes its foreign key with it.
            with op.batch_alter_table(table) as batch:
                for name in gone:
                    batch.drop_column(name)


def downgrade() -> None:
    for table, columns in _retired().items():
        have = _columns(table)
        if not have:
            continue
        for column in columns:
            if column.name not in have:
                op.add_column(table, column)
    if op.get_bind().dialect.name != "sqlite":
        links = inspect(op.get_bind()).get_foreign_keys("retail_department")
        if not any(fk["constrained_columns"] == ["parent_id"] for fk in links):
            op.create_foreign_key(
                None, "retail_department", "retail_department",
                ["parent_id"], ["id"],
            )
