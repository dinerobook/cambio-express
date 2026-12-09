"""tenancy_store_invite.store_employee_id: an invite made for one person

The owner (2026-12-09): "User aur employee dono ek hi ha toh dono ki
field same hi kardo merge kardo". Adding a person with "Can sign in"
on makes their employee record and sends the invite in one go; the
invite remembers that record so the login it makes is the SAME person
(``StoreEmployee.user_id``), not a second one.

One nullable column and its index: additive, existing invites keep
NULL (nothing to link). Idempotent. A migration never imports
application code.

Revision ID: f3c8d2a6b1e4
Revises: e2b7c4f9a1d3
Create Date: 2026-12-09 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'f3c8d2a6b1e4'
down_revision: Union[str, None] = 'e2b7c4f9a1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_INVITE = "tenancy_store_invite"
_COLUMN = "store_employee_id"
_INDEX = "ix_tenancy_store_invite_store_employee_id"


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if _INVITE not in insp.get_table_names():
        return
    if _COLUMN not in {c["name"] for c in insp.get_columns(_INVITE)}:
        with op.batch_alter_table(_INVITE) as batch:
            batch.add_column(sa.Column(_COLUMN, sa.Integer(), nullable=True))
    if _INDEX not in {i["name"] for i in insp.get_indexes(_INVITE)}:
        op.create_index(_INDEX, _INVITE, [_COLUMN])


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if _INVITE not in insp.get_table_names():
        return
    if _INDEX in {i["name"] for i in insp.get_indexes(_INVITE)}:
        op.drop_index(_INDEX, table_name=_INVITE)
    if _COLUMN in {c["name"] for c in insp.get_columns(_INVITE)}:
        with op.batch_alter_table(_INVITE) as batch:
            batch.drop_column(_COLUMN)
