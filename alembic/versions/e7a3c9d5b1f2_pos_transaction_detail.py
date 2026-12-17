"""retail POS: combined files, the same transaction twice, ticket detail

The owner (2026-12-16):

* ``retail_pos_journal_event`` — one row per register event of a
  staged journal file: Passport's "Combine PJR" option writes many
  events into one file, and a transaction that arrives a second time
  in another file is kept apart (``repeat_of``) and shown on the
  store's Developer tab (P11).
* ``retail_pos_transaction.loyalty_program`` (P7, the Cartzie reward
  tender) and ``prepay_voided`` (P13, a prepay that ended in a void).
* ``retail_pos_transaction_line`` promotion and price override (P12).
* ``retail_pos_transaction_tender.card_brand`` (the card's brand only).

Additive: a new table and nullable (or server-defaulted) columns, no
figure changes. Then every booked transaction is marked "not dated by
its period", so the site agent re-books old days one per upload
(``redate_one_old_day``) and they pick up the new columns, the way
``d4f8b2a6c1e3`` did. Re-booking also applies P13 to old days.
Idempotent. A migration never imports application code.

Revision ID: e7a3c9d5b1f2
Revises: b6e3d9a1f4c7
Create Date: 2026-12-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'e7a3c9d5b1f2'
down_revision: Union[str, None] = 'b6e3d9a1f4c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EVENT = "retail_pos_journal_event"
TXN = "retail_pos_transaction"
LINE = "retail_pos_transaction_line"
TENDER = "retail_pos_transaction_tender"


def _columns() -> dict[str, list[sa.Column]]:
    return {
        TXN: [
            sa.Column("loyalty_program", sa.String(length=60), nullable=True),
            sa.Column(
                "prepay_voided", sa.Boolean(), nullable=False,
                server_default=sa.false(),
            ),
        ],
        LINE: [
            sa.Column("promotion_id", sa.String(length=40), nullable=True),
            sa.Column("promotion_reason", sa.String(length=40), nullable=True),
            sa.Column("promotion_cents", sa.BigInteger(), nullable=True),
            sa.Column("price_override_cents", sa.BigInteger(), nullable=True),
            sa.Column(
                "price_override_reason", sa.String(length=40), nullable=True,
            ),
        ],
        TENDER: [
            sa.Column("card_brand", sa.String(length=30), nullable=True),
        ],
    }


def upgrade() -> None:
    insp = inspect(op.get_bind())
    tables = set(insp.get_table_names())
    if EVENT not in tables and "retail_pos_journal_file" in tables:
        op.create_table(
            EVENT,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "store_id", sa.Integer(),
                sa.ForeignKey("tenancy_store.id"), nullable=False,
            ),
            sa.Column(
                "file_id", sa.Integer(),
                sa.ForeignKey(
                    "retail_pos_journal_file.id", ondelete="CASCADE",
                ),
                nullable=False,
            ),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("source_file", sa.String(length=120), nullable=False),
            sa.Column("business_date", sa.Date(), nullable=True),
            sa.Column("event_kind", sa.String(length=16), nullable=False),
            sa.Column("identity_key", sa.String(length=80), nullable=False),
            sa.Column("prepay_key", sa.String(length=80), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("repeat_of", sa.String(length=120), nullable=False),
            sa.Column("repeat_differs", sa.Boolean(), nullable=False),
            sa.UniqueConstraint(
                "store_id", "source_file",
                name="uq_retail_pos_journal_event_store_source",
            ),
        )
        op.create_index(
            "ix_retail_pos_journal_event_file_id", EVENT, ["file_id"],
        )
        op.create_index(
            "ix_retail_pos_journal_event_identity", EVENT,
            ["store_id", "identity_key"],
        )
        op.create_index(
            "ix_retail_pos_journal_event_prepay_key", EVENT,
            ["store_id", "prepay_key"],
        )
        op.create_index(
            "ix_retail_pos_journal_event_business_date", EVENT,
            ["store_id", "business_date"],
        )

    for table, columns in _columns().items():
        if table not in tables:
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        missing = [c for c in columns if c.name not in have]
        if missing:
            with op.batch_alter_table(table) as batch:
                for column in missing:
                    batch.add_column(column)

    # Old days re-book one per upload and so pick up the new columns.
    if TXN in tables and "dated_by_period" in {
        c["name"] for c in insp.get_columns(TXN)
    }:
        op.execute(
            f"UPDATE {TXN} SET dated_by_period = false "
            "WHERE dated_by_period = true"
        )


def downgrade() -> None:
    insp = inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table, columns in _columns().items():
        if table not in tables:
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        present = [c.name for c in columns if c.name in have]
        if present:
            with op.batch_alter_table(table) as batch:
                for name in present:
                    batch.drop_column(name)
    if EVENT in tables:
        op.drop_table(EVENT)
