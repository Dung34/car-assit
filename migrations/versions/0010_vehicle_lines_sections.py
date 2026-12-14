"""Đời xe (line_key) cho phiên bản/màu/ưu đãi và bảng mô tả theo mục (vehicle_sections)."""

import sqlalchemy as sa
from alembic import op

revision = "0010_vehicle_lines_sections"
down_revision = "0009_colors_promotions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("vehicle_versions", sa.Column("line_key", sa.Text()))
    op.add_column("vehicle_versions", sa.Column("line_name", sa.Text()))
    op.create_check_constraint(
        "ck_vehicle_versions_line", "vehicle_versions", "(line_key IS NULL) = (line_name IS NULL)"
    )
    op.add_column("colors", sa.Column("line_key", sa.Text()))
    op.add_column("promotions", sa.Column("line_key", sa.Text()))

    op.create_table(
        "vehicle_sections",
        sa.Column("row_id", sa.Text(), primary_key=True),
        sa.Column("batch_id", sa.Text(), sa.ForeignKey("fact_batches.batch_id"), nullable=False),
        sa.Column("doc_id", sa.Text(), sa.ForeignKey("documents.doc_id"), nullable=False),
        sa.Column("source_locator", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("from_image", sa.Boolean(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("line_key", sa.Text()),
        sa.Column("section", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint("section IN ('overview','exterior','interior','safety','performance')"),
        sa.CheckConstraint("seq >= 0"),
    )
    op.create_index("ix_vehicle_sections_batch", "vehicle_sections", ["batch_id"])
    op.create_index("ix_vehicle_sections_model", "vehicle_sections", ["model", "section"])


def downgrade() -> None:
    op.drop_table("vehicle_sections")
    op.drop_column("promotions", "line_key")
    op.drop_column("colors", "line_key")
    op.drop_constraint("ck_vehicle_versions_line", "vehicle_versions", type_="check")
    op.drop_column("vehicle_versions", "line_name")
    op.drop_column("vehicle_versions", "line_key")
