"""Bảng ảnh xe (màu, ngoại thất, nội thất) đã tải về máy; pin theo batch như các bảng fact khác."""

import sqlalchemy as sa
from alembic import op

revision = "0011_vehicle_images"
down_revision = "0010_vehicle_lines_sections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "vehicle_images",
        sa.Column("row_id", sa.Text(), primary_key=True),
        sa.Column("batch_id", sa.Text(), sa.ForeignKey("fact_batches.batch_id"), nullable=False),
        sa.Column("doc_id", sa.Text(), sa.ForeignKey("documents.doc_id"), nullable=False),
        sa.Column("source_locator", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("from_image", sa.Boolean(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("line_key", sa.Text()),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=False),
        sa.Column("checksum_sha256", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.CheckConstraint("context IN ('color','exterior','interior')"),
        sa.CheckConstraint("seq >= 0"),
    )
    op.create_index("ix_vehicle_images_batch", "vehicle_images", ["batch_id"])
    op.create_index("ix_vehicle_images_model", "vehicle_images", ["model", "context"])
    op.create_index("ix_vehicle_images_checksum", "vehicle_images", ["checksum_sha256"])


def downgrade() -> None:
    op.drop_table("vehicle_images")
