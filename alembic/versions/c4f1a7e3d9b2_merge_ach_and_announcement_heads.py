"""merge the two heads #1165 and #1166 left (ACH small difference,
announcement broadcast counts)

#1165 added ``a9d4e2c7b1f5`` off ``f2b8d4a6c9e1`` and #1166 added
``b8d2e6f1a4c9`` off ``a3c7e9b1d5f2`` (itself off ``f2b8d4a6c9e1``).
Both merged, so the graph had two heads and ``alembic upgrade head``
at boot refused to run: production answered 502 (2026-12-18). This
empty revision joins them, so the boot upgrade applies whichever of
the two a database still lacks (both are idempotent adds of nullable
columns) and ends on one head.

Revision ID: c4f1a7e3d9b2
Revises: a9d4e2c7b1f5, b8d2e6f1a4c9
Create Date: 2026-12-18 15:45:00.000000

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = 'c4f1a7e3d9b2'
down_revision: Union[str, Sequence[str], None] = ('a9d4e2c7b1f5', 'b8d2e6f1a4c9')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
