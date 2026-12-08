"""add the US address parts to stores and logins

The owner (2026-12-07): "address wala kardo jo usa ka standard ha
dono per karna user aur store dono per". The US standard (USPS
Publication 28; the web's autofill names) is line 1, line 2, city,
state and ZIP. The existing free-text ``address`` column stays and is
line 1, so every saved address keeps showing; these add the rest.

Additive: four empty-by-default columns on each table, so every row
works exactly as before. Idempotent both ways. Spelled out literally
(a migration never imports application code).

Revision ID: c5d1a7e3b9f2
Revises: b8e4f2a6c1d9
Create Date: 2026-12-07 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c5d1a7e3b9f2'
down_revision: Union[str, None] = 'b8e4f2a6c1d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLES = ("tenancy_store", "tenancy_user")
# (column, length): line 2, city, 2-letter state, ZIP or ZIP+4.
_PARTS = (
    ("address_line2", 255),
    ("city", 60),
    ("state", 2),
    ("zip_code", 10),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table in _TABLES:
        have = _columns(table)
        missing = [(n, size) for n, size in _PARTS if n not in have]
        if not missing:
            continue
        with op.batch_alter_table(table) as batch:
            for name, size in missing:
                batch.add_column(sa.Column(
                    name, sa.String(length=size), nullable=True,
                    server_default="",
                ))


def downgrade() -> None:
    for table in _TABLES:
        have = _columns(table)
        present = [n for n, _size in _PARTS if n in have]
        if not present:
            continue
        with op.batch_alter_table(table) as batch:
            for name in present:
                batch.drop_column(name)
