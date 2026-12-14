"""Embedding lưu halfvec (16 bit) thay vector (32 bit): nửa dung lượng để DB vừa gói cloud nhỏ.

Đo trên bộ eval truy xuất trước khi đổi: xếp hạng cosine gần như không đổi. Chiều giữ 1536.
"""

from alembic import op

revision = "0021_halfvec_embeddings"
down_revision = "0020_compact_locations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE chunk_embeddings ALTER COLUMN embedding TYPE halfvec(1536) "
        "USING embedding::halfvec(1536)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE chunk_embeddings ALTER COLUMN embedding TYPE vector(1536) "
        "USING embedding::vector(1536)"
    )
