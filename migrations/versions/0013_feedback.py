"""Lưu phản hồi người dùng gắn với trace."""

from alembic import op

revision = "0013_feedback"
down_revision = "0012_location_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE feedback (
            id text PRIMARY KEY,
            trace_id text NOT NULL UNIQUE REFERENCES traces(trace_id) ON DELETE CASCADE,
            rating smallint NOT NULL CHECK (rating IN (-1, 1)),
            comment text CHECK (comment IS NULL OR char_length(comment) <= 1000),
            created_at timestamptz NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE feedback")
