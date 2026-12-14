"""Tạo bảng icons: từ điển icon của tài liệu, theo docs/DATA.md mục 5."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "icons",
        sa.Column("icon_id", sa.Text(), primary_key=True),
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("phash", sa.Text(), nullable=False),
        sa.Column("image_path", sa.Text(), nullable=False),
        sa.Column("name_vi", sa.Text(), nullable=False),
        sa.Column("description_vi", sa.Text(), nullable=False),
        sa.Column("occurrences", JSONB(), nullable=False),
        sa.Column("callout_refs", JSONB(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("icons")
