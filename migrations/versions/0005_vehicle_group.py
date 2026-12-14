"""Thêm nhóm xe vào documents để lọc theo CUV, SEDAN, SUV..."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("vehicle_group", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "vehicle_group")
