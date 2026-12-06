"""one "Sign in as" switch: staff role grants move to sa_impersonate

The owner (2026-12-02) removed view-only sign-in for everyone. The two
staff switches ``sa_impersonate_view`` / ``sa_impersonate_change``
become one, ``sa_impersonate``.

- A role that could fully sign in (``sa_impersonate_change``) keeps
  that power under the new key.
- A view-only grant (``sa_impersonate_view``) is dropped, never turned
  into a full sign-in: that would widen what the role may do.

Data only; no table or column changes. No application imports.

Revision ID: d4f1a7c9e2b6
Revises: c8e2f4a6b1d3
Create Date: 2026-12-02 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'd4f1a7c9e2b6'
down_revision: Union[str, None] = 'c8e2f4a6b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_GRANT = "platform_staff_role_grant"


def _has_grant_table() -> bool:
    return _GRANT in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_grant_table():
        return
    op.execute(sa.text(
        f"DELETE FROM {_GRANT} WHERE area = 'sa_impersonate_view'"
    ))
    op.execute(sa.text(
        f"UPDATE {_GRANT} SET area = 'sa_impersonate' "
        "WHERE area = 'sa_impersonate_change'"
    ))


def downgrade() -> None:
    if not _has_grant_table():
        return
    op.execute(sa.text(
        f"UPDATE {_GRANT} SET area = 'sa_impersonate_change' "
        "WHERE area = 'sa_impersonate'"
    ))
