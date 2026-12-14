"""Khoảng hiệu lực ghi trong văn bản (docs/DATA.md mục 6): một văn bản nhiều khoảng theo mục/xe.

Nguồn: data/team-4.1/reviewed/validity/<doc_id>.yaml (đã duyệt), nạp bằng
`python -m scripts.registry validity`. Ngày kết thúc văn bản ghi là dữ kiện nguồn nên được lưu.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0019_validity_periods"
down_revision = "0018_snapshot_chunk_sets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "validity_periods",
        # period_id sinh từ nội dung: cùng điều khoản ở hai thông báo trùng id → khóa theo văn bản
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
            primary_key=True,
        ),
        sa.Column("period_id", sa.Text(), primary_key=True),
        sa.Column("section", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer()),
        sa.Column("valid_from", sa.Date()),
        sa.Column("valid_to", sa.Date()),
        sa.Column("end_condition", sa.Text()),
        sa.Column("date_basis", sa.Text(), nullable=False),
        sa.Column("date_precision", sa.Text()),
        sa.Column("model_keys", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("review_notes", sa.Text()),
        sa.CheckConstraint(
            "valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to",
            name="ck_validity_periods_range",
        ),
    )


def downgrade() -> None:
    op.drop_table("validity_periods")
