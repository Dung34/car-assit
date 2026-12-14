"""Snapshot thống nhất (DATA.md §7): snapshot ghim bộ chunk thay vì đóng băng chunk trong JSONB.

- snapshot_documents.set_key: bộ chunk của tài liệu trong snapshot (null với văn bản không chunk).
  Backfill từ chunk_id trong chunks_payload (`doc#set_key#seq`).
- snapshot_documents.batch_id được null: snapshot gồm cả tài liệu không có bảng dữ kiện.
- FK (doc_id, set_key) → chunk_sets không cascade xóa: bộ còn được snapshot tham chiếu thì không
  dọn được (`registry gc`).
- Bỏ snapshots.chunks_payload: chunk đã bất biến theo bộ, đọc thẳng từ bảng chunks.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018_snapshot_chunk_sets"
down_revision = "0017_pipeline_chunk_sets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("snapshot_documents", sa.Column("set_key", sa.CHAR(8)))
    op.alter_column("snapshot_documents", "batch_id", nullable=True)
    op.execute(
        """
        UPDATE snapshot_documents sd SET set_key = x.set_key
        FROM (
            SELECT s.snapshot_id, e->>'doc_id' AS doc_id,
                   min(split_part(e->>'chunk_id', '#', 2)) AS set_key
            FROM snapshots s, jsonb_array_elements(s.chunks_payload) e
            GROUP BY 1, 2
        ) x
        WHERE sd.snapshot_id = x.snapshot_id AND sd.doc_id = x.doc_id
          AND EXISTS (SELECT 1 FROM chunk_sets c
                      WHERE c.doc_id = x.doc_id AND c.set_key = x.set_key)
        """
    )
    op.create_foreign_key(
        "snapshot_documents_chunk_set_fkey",
        "snapshot_documents",
        "chunk_sets",
        ["doc_id", "set_key"],
        ["doc_id", "set_key"],
        onupdate="CASCADE",
    )
    op.create_index("ix_snapshot_documents_set", "snapshot_documents", ["doc_id", "set_key"])
    op.drop_column("snapshots", "chunks_payload")


def downgrade() -> None:
    op.add_column(
        "snapshots",
        sa.Column("chunks_payload", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.execute(
        """
        UPDATE snapshots s SET chunks_payload = coalesce((
            SELECT jsonb_agg(to_jsonb(c) - 'text_sha256' ORDER BY c.chunk_id)
            FROM snapshot_documents sd JOIN chunks c
              ON c.doc_id = sd.doc_id AND c.set_key = sd.set_key
            WHERE sd.snapshot_id = s.snapshot_id
        ), '[]'::jsonb)
        """
    )
    op.alter_column("snapshots", "chunks_payload", server_default=None)
    op.drop_index("ix_snapshot_documents_set", table_name="snapshot_documents")
    op.drop_constraint(
        "snapshot_documents_chunk_set_fkey", "snapshot_documents", type_="foreignkey"
    )
    op.execute("DELETE FROM snapshot_documents WHERE batch_id IS NULL")
    op.alter_column("snapshot_documents", "batch_id", nullable=False)
    op.drop_column("snapshot_documents", "set_key")
