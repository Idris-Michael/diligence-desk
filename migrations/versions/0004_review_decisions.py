"""Lawyer review decisions: an append-only, hash-chained log.

A decision is never changed or removed: a second decision on the same field is a new row, and the latest
row is the field's state. A trigger refuses UPDATE and DELETE so the rule holds for every client, not only
this code; the hash chain shows if someone with superuser rights edits the table anyway.

Revision ID: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_decisions",
        sa.Column("seq", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("ts", sa.Text, nullable=False),  # ISO text, hashed exactly as stored
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("extraction_runs.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("contract_id", sa.String(16), nullable=False),
        sa.Column("field", sa.String(48), nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("original_value", sa.Text, nullable=False),
        sa.Column("final_value", sa.Text, nullable=True),  # null when rejected: no approved value
        sa.Column("reviewer", sa.String(64), nullable=False),
        sa.Column("note", sa.Text, nullable=False, server_default=""),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False, unique=True),
        sa.CheckConstraint("action in ('accept', 'edit', 'reject')", name="ck_review_action"),
        sa.CheckConstraint("(action = 'reject') = (final_value is null)", name="ck_review_final_value"),
    )
    op.create_index("ix_review_field", "review_decisions", ["run_id", "contract_id", "field", "seq"])
    op.execute(
        """
        create function review_decisions_append_only() returns trigger language plpgsql as $$
        begin
          raise exception 'review_decisions is append-only: % refused', tg_op;
        end $$;
        create trigger review_decisions_no_change before update or delete on review_decisions
          for each row execute function review_decisions_append_only();
        create trigger review_decisions_no_truncate before truncate on review_decisions
          for each statement execute function review_decisions_append_only();
        """
    )


def downgrade() -> None:
    op.execute("drop table review_decisions")
    op.execute("drop function review_decisions_append_only()")
