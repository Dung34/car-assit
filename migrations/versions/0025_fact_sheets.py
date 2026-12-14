"""Bản nháp dữ kiện dùng chung cho mọi loại: maintenance_* → fact_*, thêm cột `kind`.

`maintenance_sources.kind` (html/image) đổi tên thành `format`; `kind` mới là loại dữ kiện. Dữ liệu
cũ là lịch bảo dưỡng nên nhận `kind='maintenance'`.
"""

from alembic import op

revision = "0025_fact_sheets"
down_revision = "0024_merge_maintenance"
branch_labels = None
depends_on = None

KINDS = "'maintenance','price','color','promotion','spec','fee','validity','location'"


def upgrade() -> None:
    op.execute("ALTER TABLE maintenance_sources RENAME TO fact_sources")
    op.execute("ALTER TABLE maintenance_sheets RENAME TO fact_sheets")
    op.execute("ALTER TABLE maintenance_sheet_revisions RENAME TO fact_sheet_revisions")
    op.execute("ALTER INDEX IF EXISTS ix_maintenance_sheets_state RENAME TO ix_fact_sheets_state")
    op.execute("ALTER TABLE fact_sources DROP CONSTRAINT IF EXISTS maintenance_sources_kind_check")
    op.execute("ALTER TABLE fact_sources RENAME COLUMN kind TO format")
    op.execute(
        "ALTER TABLE fact_sources ADD CONSTRAINT fact_sources_format_check "
        "CHECK (format IN ('html','image'))"
    )
    for table in ("fact_sources", "fact_sheets"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN kind TEXT NOT NULL DEFAULT 'maintenance'")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN kind DROP DEFAULT")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {table}_kind_check CHECK (kind IN ({KINDS}))"
        )


def downgrade() -> None:
    # Bản nháp loại khác không có chỗ trong bảng cũ
    op.execute(
        "DELETE FROM fact_sheet_revisions WHERE sheet_id IN "
        "(SELECT sheet_id FROM fact_sheets WHERE kind <> 'maintenance')"
    )
    op.execute("DELETE FROM fact_sheets WHERE kind <> 'maintenance'")
    op.execute("DELETE FROM fact_sources WHERE kind <> 'maintenance'")
    for table in ("fact_sheets", "fact_sources"):
        op.execute(f"ALTER TABLE {table} DROP COLUMN kind")
    op.execute("ALTER TABLE fact_sources DROP CONSTRAINT fact_sources_format_check")
    op.execute("ALTER TABLE fact_sources RENAME COLUMN format TO kind")
    op.execute(
        "ALTER TABLE fact_sources ADD CONSTRAINT maintenance_sources_kind_check "
        "CHECK (kind IN ('html','image'))"
    )
    op.execute("ALTER INDEX ix_fact_sheets_state RENAME TO ix_maintenance_sheets_state")
    op.execute("ALTER TABLE fact_sheet_revisions RENAME TO maintenance_sheet_revisions")
    op.execute("ALTER TABLE fact_sheets RENAME TO maintenance_sheets")
    op.execute("ALTER TABLE fact_sources RENAME TO maintenance_sources")
