"""Hội thoại và hồ sơ có dẫn chứng."""

from pathlib import Path

from alembic import op

revision = "w04_history"
down_revision = "0015_merge_heads"
branch_labels = None
depends_on = None


TABLES = (
    "conversations",
    "conversation_messages",
    "profile_event_types",
    "profile_extraction_runs",
    "conversation_profile_events",
    "profile_event_evidence",
)


def upgrade():
    bind = op.get_bind()
    existing = [
        name for name in TABLES if bind.exec_driver_sql("SELECT to_regclass(%s)", (name,)).scalar()
    ]
    # DB từng chạy chuỗi history_migrations (đã bỏ) có sẵn đủ bảng.
    if len(existing) == len(TABLES):
        return
    if existing:
        raise RuntimeError(
            "History tables already exist without a complete w04_history migration. "
            "Inspect schema before upgrading."
        )
    sql = Path(__file__).resolve().parents[1] / "sql" / "history_v1.sql"
    bind.exec_driver_sql(sql.read_text(), execution_options={"no_parameters": True})


def downgrade():
    for view in (
        "conversation_profile_json",
        "conversation_profile_current",
        "conversation_profile_event_log",
    ):
        op.execute(f"DROP VIEW {view}")
    for table in (
        "profile_event_evidence",
        "conversation_profile_events",
        "profile_extraction_runs",
        "profile_event_types",
        "conversation_messages",
        "conversations",
    ):
        op.execute(f"DROP TABLE {table} CASCADE")
    op.execute(
        "DROP FUNCTION IF EXISTS publish_profile_run(uuid), protect_published_profile_data()"
    )
