"""Track OCR parser revisions per document without changing the corpus config."""

import sqlalchemy as sa
from alembic import op

revision = "0009_document_processing"
down_revision = "0008_figure_chunk"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "document_processing",
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("chunk_config_hash", sa.CHAR(8), primary_key=True),
        sa.Column("revision", sa.Text(), nullable=False),
    )


def downgrade():
    op.drop_table("document_processing")
