"""Hình của sách HTML gắn với mục (section_id), không có trang PDF hay bbox."""

import sqlalchemy as sa
from alembic import op

revision = "0007_figure_sections"
down_revision = "0006_agent_tools"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("figures", sa.Column("section_id", sa.Text(), nullable=True))
    op.alter_column("figures", "pdf_page", nullable=True)
    op.alter_column("figures", "bbox", nullable=True)
    op.create_check_constraint(
        "ck_figures_page_or_section",
        "figures",
        "(pdf_page IS NOT NULL) <> (section_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_figures_page_or_section", "figures", type_="check")
    op.execute("DELETE FROM figures WHERE pdf_page IS NULL")
    op.alter_column("figures", "bbox", nullable=False)
    op.alter_column("figures", "pdf_page", nullable=False)
    op.drop_column("figures", "section_id")
