"""Bảng fact màu xe và khuyến mại; cùng khuôn với các bảng fact ở 0006 (pin theo batch)."""

import sqlalchemy as sa
from alembic import op

revision = "0009_colors_promotions"
down_revision = "0008_figure_chunk"
branch_labels = None
depends_on = None


def _source_columns():
    return [
        sa.Column("row_id", sa.Text(), primary_key=True),
        sa.Column("batch_id", sa.Text(), sa.ForeignKey("fact_batches.batch_id"), nullable=False),
        sa.Column("doc_id", sa.Text(), sa.ForeignKey("documents.doc_id"), nullable=False),
        sa.Column("source_locator", sa.Text(), nullable=False),
        sa.Column("source_quote", sa.Text(), nullable=False),
        sa.Column("from_image", sa.Boolean(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "colors",
        *_source_columns(),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("version_key", sa.Text()),
        sa.Column("color_group", sa.Text(), nullable=False),
        sa.Column("color_name", sa.Text()),
        sa.Column("hex", sa.Text()),
        sa.Column("swatch_uri", sa.Text()),
        sa.Column("image_uri", sa.Text()),
        sa.Column("surcharge_vnd", sa.BigInteger()),
        sa.CheckConstraint("color_group IN ('basic','advanced')"),
        sa.CheckConstraint("surcharge_vnd IS NULL OR surcharge_vnd >= 0"),
        sa.CheckConstraint("num_nonnulls(color_name, hex, swatch_uri) >= 1"),
    )
    op.create_index("ix_colors_batch", "colors", ["batch_id"])
    op.create_index("ix_colors_model", "colors", ["model"])

    op.create_table(
        "promotions",
        *_source_columns(),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("version_key", sa.Text()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("benefit_type", sa.Text(), nullable=False),
        sa.Column("percent", sa.Numeric()),
        sa.Column("amount_vnd", sa.BigInteger()),
        sa.Column("up_to", sa.Boolean(), nullable=False),
        sa.Column("eligibility", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date()),
        sa.CheckConstraint(
            "benefit_type IN ('discount_percent','discount_vnd','fee_waiver',"
            "'free_service','gift','other')"
        ),
        sa.CheckConstraint("percent IS NULL OR (percent > 0 AND percent <= 100)"),
        sa.CheckConstraint("amount_vnd IS NULL OR amount_vnd > 0"),
        sa.CheckConstraint("percent IS NULL OR amount_vnd IS NULL"),
        sa.CheckConstraint("benefit_type <> 'discount_percent' OR percent IS NOT NULL"),
        sa.CheckConstraint("benefit_type <> 'discount_vnd' OR amount_vnd IS NOT NULL"),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from"),
    )
    op.create_index("ix_promotions_batch", "promotions", ["batch_id"])
    op.create_index("ix_promotions_model", "promotions", ["model"])


def downgrade() -> None:
    op.drop_table("promotions")
    op.drop_table("colors")
