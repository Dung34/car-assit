"""Join document management and conversation history / trace migrations.

Both branches must be applied before the application checks the unified head.
This revision adds no DDL; its ancestors own their tables and indexes.
"""

revision = "0023_merge_monitoring"
down_revision = ("0022_hnsw_embeddings", "w04_trace_reader")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
