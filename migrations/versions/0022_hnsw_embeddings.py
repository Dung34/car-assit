"""Index HNSW cho embedding (halfvec, cosine).

DB cloud (Supabase gói nhỏ, CPU chia sẻ) quét tuần tự ~20k vector mất 5–7 giây mỗi câu hỏi;
index đưa về vài chục ms. Truy vấn bật hnsw.iterative_scan để lọc xong vẫn đủ top_k.
"""

from alembic import op

revision = "0022_hnsw_embeddings"
down_revision = "0021_halfvec_embeddings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_chunk_embeddings_hnsw ON chunk_embeddings "
        "USING hnsw (embedding halfvec_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunk_embeddings_hnsw")
