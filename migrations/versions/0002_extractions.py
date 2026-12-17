"""Extraction runs and their per-field results.

A run is kept whole: re-extracting writes a new run, so v1 and v2 can be compared field by field.

Revision ID: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "extraction_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contracts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("requests", sa.Integer, nullable=False, server_default="0"),
        sa.Column("input_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("failed", JSONB, nullable=False, server_default="{}"),
    )
    op.create_table(
        "extractions",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("extraction_runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("contract_id", sa.String(16), sa.ForeignKey("documents.id"), nullable=False),
        sa.Column("field", sa.String(48), nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("confidence", sa.String(8), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reasons", JSONB, nullable=False),
        sa.Column("quotes", JSONB, nullable=False),
        sa.UniqueConstraint("run_id", "contract_id", "field"),
        sa.CheckConstraint("status in ('auto_ok', 'needs_review')", name="extractions_status"),
    )
    op.create_index("extractions_run_status", "extractions", ["run_id", "status"])


def downgrade() -> None:
    op.drop_table("extractions")
    op.drop_table("extraction_runs")
