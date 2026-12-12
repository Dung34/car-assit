"""Create ingestion tables. Retrieval migration 0002 should depend on revision 0001."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "documents",
        sa.Column("doc_id", sa.Text(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_uri", sa.Text(), nullable=False),
        sa.Column("format", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("brand", sa.Text(), nullable=False, server_default="VinFast"),
        sa.Column("model", sa.Text()),
        sa.Column("model_year", sa.Integer()),
        sa.Column("trim", sa.Text()),
        sa.Column("market", sa.Text(), nullable=False, server_default="VN"),
        sa.Column("language", sa.Text(), nullable=False, server_default="vi"),
        sa.Column("effective_date", sa.Date()),
        sa.Column("version", sa.Text()),
        sa.Column("checksum_sha256", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("license_note", sa.Text(), nullable=False, server_default=""),
    )
    op.create_table(
        "chunks",
        sa.Column("chunk_id", sa.Text(), primary_key=True),
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page_start", sa.Integer()),
        sa.Column("page_end", sa.Integer()),
        sa.Column("section_path", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("chunker", sa.Text(), nullable=False),
        sa.Column("chunk_config_hash", sa.CHAR(8), nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("model_year", sa.Integer()),
        sa.Column("language", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "doc_id", "chunk_config_hash", "seq", name="uq_chunks_document_config_seq"
        ),
    )


def downgrade() -> None:
    op.drop_table("chunks")
    op.drop_table("documents")
    # The extension may also be used by retrieval; do not drop it here.
