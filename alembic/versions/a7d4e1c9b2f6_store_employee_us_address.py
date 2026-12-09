"""tenancy_store_employee: city, state, zip_code (the US address)

The owner (2026-12-09): "is mein toh srif address 1 aur address 2
araha ha baki zip state kon dalega jo usa mein standard ha woo karwaya
tha user mein ushi ko follow karona". A person's employee record holds
the same five-part US address as their login (USPS Publication 28:
line 1, line 2, city, state, ZIP), so the record and the login carry
one address.

Three columns, each with a server default of "": additive, existing
rows read as no city / state / ZIP. Idempotent. A migration never
imports application code.

Revision ID: a7d4e1c9b2f6
Revises: f3c8d2a6b1e4
Create Date: 2026-12-09 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'a7d4e1c9b2f6'
down_revision: Union[str, None] = 'f3c8d2a6b1e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "tenancy_store_employee"
_COLUMNS = (("city", 60), ("state", 2), ("zip_code", 10))


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns(_TABLE)}
    missing = [(name, size) for name, size in _COLUMNS if name not in have]
    if not missing:
        return
    with op.batch_alter_table(_TABLE) as batch:
        for name, size in missing:
            batch.add_column(sa.Column(
                name, sa.String(length=size), nullable=False, server_default="",
            ))


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _TABLE not in insp.get_table_names():
        return
    have = {c["name"] for c in insp.get_columns(_TABLE)}
    with op.batch_alter_table(_TABLE) as batch:
        for name, _size in _COLUMNS:
            if name in have:
                batch.drop_column(name)
