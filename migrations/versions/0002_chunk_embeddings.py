"""Tạo bảng chunk_embeddings (pgvector) cho dense retrieval, theo DATA-CONTRACT mục 3.4.

Nối sau ingestion_v2_sections để chỉ có một head, không cần merge revision.
Tuần 1 quét toàn bảng nên chưa tạo index HNSW.
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "0002"
down_revision = "ingestion_v2_sections"
branch_labels = None
depends_on = None

# Số chiều gốc của text-embedding-3-small; đổi model khác chiều cần migration mới
EMBEDDING_DIM = 1536


def upgrade() -> None:
    op.create_table(
        "chunk_embeddings",
        sa.Column(
            "chunk_id",
            sa.Text(),
            sa.ForeignKey("chunks.chunk_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.PrimaryKeyConstraint("chunk_id", "embedding_model", name="pk_chunk_embeddings"),
    )


def downgrade() -> None:
    op.drop_table("chunk_embeddings")
