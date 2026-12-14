"""Lịch sử xử lý và chunk set không phá hủy (docs/DATA.md mục 5).

- pipeline_runs/pipeline_steps: mỗi lần xử lý một phiên bản và từng bước của nó (flow trên UI).
- chunk_sets: mỗi bộ chunk của (doc_id, chunk config). Bộ đầu tiên có set_key = config hash nên
  chunk_id không đổi; output khác cho cùng config thành bộ mới (set_key từ nội dung), bộ cũ giữ
  nguyên cùng embedding. Bộ được phục vụ là bộ có revision lớn nhất của (doc_id, config).
- chunks.text_sha256: dùng lại embedding theo nội dung.
- Bỏ document_processing (rỗng): bộ mới sinh theo nội dung, không cần bump revision bằng tay.
Dữ liệu có sẵn được backfill: một chunk set cho mỗi (doc, config) và một run `backfill`.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0017_pipeline_chunk_sets"
down_revision = "0016_document_management"
branch_labels = None
depends_on = None

_DOC_FK = {"ondelete": "CASCADE", "onupdate": "CASCADE"}


def upgrade() -> None:
    op.create_table(
        "pipeline_runs",
        sa.Column("run_id", sa.Text(), primary_key=True),
        sa.Column(
            "doc_id", sa.Text(), sa.ForeignKey("documents.doc_id", **_DOC_FK), nullable=False
        ),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.Text()),
        sa.Column("config", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("code_version", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "queued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text()),
        sa.CheckConstraint("trigger IN ('ui','cli','backfill')", name="ck_pipeline_runs_trigger"),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed')", name="ck_pipeline_runs_status"
        ),
    )
    op.create_index("ix_pipeline_runs_doc", "pipeline_runs", ["doc_id", "queued_at"])
    op.create_index("ix_pipeline_runs_status", "pipeline_runs", ["status", "queued_at"])
    op.create_table(
        "pipeline_steps",
        sa.Column("step_id", sa.Text(), primary_key=True),
        sa.Column(
            "run_id",
            sa.Text(),
            sa.ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("stats", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error", sa.Text()),
        sa.UniqueConstraint("run_id", "stage", name="uq_pipeline_steps_stage"),
        sa.CheckConstraint(
            "status IN ('pending','running','succeeded','failed','skipped','reused')",
            name="ck_pipeline_steps_status",
        ),
    )
    op.create_table(
        "chunk_sets",
        sa.Column(
            "doc_id", sa.Text(), sa.ForeignKey("documents.doc_id", **_DOC_FK), primary_key=True
        ),
        sa.Column("set_key", sa.CHAR(8), primary_key=True),
        sa.Column("chunk_config_hash", sa.CHAR(8), nullable=False),
        sa.Column("revision", sa.BigInteger(), sa.Identity(), nullable=False, unique=True),
        sa.Column(
            "step_id", sa.Text(), sa.ForeignKey("pipeline_steps.step_id", ondelete="SET NULL")
        ),
        sa.Column("num_chunks", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_chunk_sets_config", "chunk_sets", ["doc_id", "chunk_config_hash", "revision"]
    )

    op.add_column("chunks", sa.Column("set_key", sa.CHAR(8)))
    op.add_column("chunks", sa.Column("text_sha256", sa.CHAR(64)))
    op.execute(
        "UPDATE chunks SET set_key = chunk_config_hash, "
        "text_sha256 = encode(sha256(convert_to(text, 'UTF8')), 'hex')"
    )
    op.alter_column("chunks", "set_key", nullable=False)
    op.alter_column("chunks", "text_sha256", nullable=False)
    op.execute(
        "INSERT INTO chunk_sets (doc_id, set_key, chunk_config_hash, num_chunks, created_at) "
        "SELECT c.doc_id, c.chunk_config_hash, c.chunk_config_hash, count(*), d.retrieved_at "
        "FROM chunks c JOIN documents d USING (doc_id) "
        "GROUP BY c.doc_id, c.chunk_config_hash, d.retrieved_at "
        "ORDER BY d.retrieved_at, c.doc_id, c.chunk_config_hash"
    )
    op.create_foreign_key(
        "chunks_chunk_set_fkey",
        "chunks",
        "chunk_sets",
        ["doc_id", "set_key"],
        ["doc_id", "set_key"],
        ondelete="CASCADE",
        onupdate="CASCADE",
    )
    op.drop_constraint("uq_chunks_document_config_seq", "chunks", type_="unique")
    op.create_unique_constraint("uq_chunks_set_seq", "chunks", ["doc_id", "set_key", "seq"])
    op.create_index("ix_chunks_text_sha256", "chunks", ["text_sha256"])
    op.create_index("ix_chunks_config", "chunks", ["chunk_config_hash"])

    # Một run backfill cho mỗi tài liệu đã xử lý: mô tả lại trạng thái, không chạy lại gì
    op.execute(
        """
        INSERT INTO pipeline_runs (run_id, doc_id, trigger, status, queued_at, finished_at)
        SELECT 'run-' || to_char(d.retrieved_at, 'YYYYMMDD') || '-' || substr(md5(d.doc_id), 1, 8),
               d.doc_id, 'backfill', 'succeeded', d.retrieved_at, d.retrieved_at
        FROM documents d
        WHERE EXISTS (SELECT 1 FROM chunk_sets s WHERE s.doc_id = d.doc_id)
           OR EXISTS (SELECT 1 FROM figures f WHERE f.doc_id = d.doc_id)
           OR EXISTS (SELECT 1 FROM fact_batches b WHERE b.doc_id = d.doc_id)
        """
    )
    op.execute(
        """
        INSERT INTO pipeline_steps (step_id, run_id, stage, seq, status, stats)
        SELECT r.run_id || '.' || s.stage, r.run_id, s.stage, s.seq, 'succeeded', s.stats
        FROM pipeline_runs r
        CROSS JOIN LATERAL (
            SELECT 'chunk' AS stage, 1 AS seq,
                   jsonb_build_object('chunks', (SELECT count(*) FROM chunks c
                                                 WHERE c.doc_id = r.doc_id)) AS stats
            WHERE EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = r.doc_id)
            UNION ALL
            SELECT 'figures', 2, jsonb_build_object(
                'figures', (SELECT count(*) FROM figures f WHERE f.doc_id = r.doc_id),
                'icons', (SELECT count(*) FROM icons i WHERE i.doc_id = r.doc_id))
            WHERE EXISTS (SELECT 1 FROM figures f WHERE f.doc_id = r.doc_id)
            UNION ALL
            SELECT 'embed', 3, jsonb_build_object('embedded', (
                SELECT count(*) FROM chunk_embeddings e JOIN chunks c USING (chunk_id)
                WHERE c.doc_id = r.doc_id))
            WHERE EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = r.doc_id)
            UNION ALL
            SELECT 'facts', 4, jsonb_build_object(
                'batches', (SELECT count(*) FROM fact_batches b WHERE b.doc_id = r.doc_id))
            WHERE EXISTS (SELECT 1 FROM fact_batches b WHERE b.doc_id = r.doc_id)
        ) s
        WHERE r.trigger = 'backfill'
        """
    )
    op.execute(
        "UPDATE chunk_sets s SET step_id = r.run_id || '.chunk' "
        "FROM pipeline_runs r WHERE r.doc_id = s.doc_id AND r.trigger = 'backfill'"
    )
    op.drop_table("document_processing")


def downgrade() -> None:
    # Chỉ hạ được khi mỗi (doc, config) còn đúng một bộ chunk
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM chunks WHERE set_key <> chunk_config_hash) "
        "THEN RAISE EXCEPTION 'Còn chunk set sinh theo nội dung; không hạ migration được'; "
        "END IF; END $$"
    )
    op.create_table(
        "document_processing",
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", **_DOC_FK),
            primary_key=True,
        ),
        sa.Column("chunk_config_hash", sa.CHAR(8), primary_key=True),
        sa.Column("revision", sa.Text(), nullable=False),
    )
    op.drop_index("ix_chunks_config", table_name="chunks")
    op.drop_index("ix_chunks_text_sha256", table_name="chunks")
    op.drop_constraint("uq_chunks_set_seq", "chunks", type_="unique")
    op.create_unique_constraint(
        "uq_chunks_document_config_seq", "chunks", ["doc_id", "chunk_config_hash", "seq"]
    )
    op.drop_constraint("chunks_chunk_set_fkey", "chunks", type_="foreignkey")
    op.drop_column("chunks", "text_sha256")
    op.drop_column("chunks", "set_key")
    op.drop_table("chunk_sets")
    op.drop_table("pipeline_steps")
    op.drop_table("pipeline_runs")
