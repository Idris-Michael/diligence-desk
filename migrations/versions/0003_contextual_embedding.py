"""Contextual embeddings: each chunk embedded with its document title (both parties) in front.

Revision ID: 0003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chunks", sa.Column("embedding_ctx", Vector(768), nullable=True))
    op.create_index(
        "ix_chunks_embedding_ctx",
        "chunks",
        ["embedding_ctx"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding_ctx": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_embedding_ctx", table_name="chunks")
    op.drop_column("chunks", "embedding_ctx")
