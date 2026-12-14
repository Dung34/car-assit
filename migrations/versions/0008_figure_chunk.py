"""Mỗi hình trỏ tới chunk riêng của nó (chú thích đọc bằng code hoặc mô tả VLM)."""

import sqlalchemy as sa
from alembic import op

revision = "0008_figure_chunk"
down_revision = "0007_figure_sections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("figures", sa.Column("chunk_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("figures", "chunk_id")
