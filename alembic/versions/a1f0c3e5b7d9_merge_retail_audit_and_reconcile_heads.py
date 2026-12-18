"""merge the two heads left by #1164 and #1165

#1164 (a3c7e9b1d5f2, item movement returns) and #1165 (a9d4e2c7b1f5,
ACH small difference) both revised f2b8d4a6c9e1 and merged within
minutes, so main had two heads and ``upgrade head`` refused to run.
This revision joins them. No schema change.

Revision ID: a1f0c3e5b7d9
Revises: a3c7e9b1d5f2, a9d4e2c7b1f5
Create Date: 2026-12-18 15:20:00.000000

"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = 'a1f0c3e5b7d9'
down_revision: Union[str, Sequence[str], None] = ('a3c7e9b1d5f2', 'a9d4e2c7b1f5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
