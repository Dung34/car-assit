"""Tạo bảng figures: hình của tài liệu và mô tả VLM, theo docs/DATA.md mục 5.

Bảng này cũng là cache VLM: cùng ảnh, prompt, model thì không gọi lại, nên ingest lại ra đúng chunk.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "figures",
        sa.Column("figure_id", sa.Text(), primary_key=True),
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pdf_page", sa.Integer(), nullable=False),
        sa.Column("bbox", ARRAY(sa.Float()), nullable=False),
        sa.Column("image_path", sa.Text(), nullable=False),
        sa.Column("image_sha256", sa.CHAR(64), nullable=False),
        sa.Column("callouts", JSONB(), nullable=False),
        sa.Column("callout_issues", JSONB(), nullable=False),
        sa.Column("description", JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("vlm_model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_figures_description_cache",
        "figures",
        ["image_sha256", "prompt_version", "vlm_model"],
    )


def downgrade() -> None:
    op.drop_index("ix_figures_description_cache", table_name="figures")
    op.drop_table("figures")
