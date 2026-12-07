"""add tenancy_user.address: a login's own address, optional

The owner (2026-12-06): "users jo ban rae Kahi per bhi sub ki form
field same rakho AUR address ko option rakhna. email toh lazmi
required ho." Every form that makes a login asks the same fields
(name, email, phone, address, password); the address is optional.

One column, additive: empty by default, so every login works exactly
as before. Idempotent both ways. Spelled out literally (a migration
never imports application code).

Revision ID: b8e4f2a6c1d9
Revises: a7d3e9c1f4b8
Create Date: 2026-12-06 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'b8e4f2a6c1d9'
down_revision: Union[str, None] = 'a7d3e9c1f4b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_USER = "tenancy_user"


def _has_address() -> bool:
    cols = inspect(op.get_bind()).get_columns(_USER)
    return any(c["name"] == "address" for c in cols)


def upgrade() -> None:
    if _has_address():
        return
    with op.batch_alter_table(_USER) as batch:
        batch.add_column(sa.Column(
            "address", sa.String(length=255), nullable=True,
            server_default="",
        ))


def downgrade() -> None:
    if not _has_address():
        return
    with op.batch_alter_table(_USER) as batch:
        batch.drop_column("address")
