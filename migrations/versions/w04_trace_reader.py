"""Indexes for admin trace pagination and session drill-down."""

from alembic import op

revision = "w04_trace_reader"
down_revision = "w04_history"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE INDEX ix_traces_at_id ON traces (at DESC, trace_id DESC)")
    op.execute(
        "CREATE INDEX ix_traces_session_at_id " "ON traces ((payload->>'session_id'), at, trace_id)"
    )


def downgrade():
    op.drop_index("ix_traces_session_at_id", table_name="traces")
    op.drop_index("ix_traces_at_id", table_name="traces")
