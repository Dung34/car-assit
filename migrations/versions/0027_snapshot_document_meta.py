"""Snapshot ghim metadata tài liệu (cột `documents`, xe áp dụng) lúc tạo.

Sửa ngày hiệu lực hay xe áp dụng sau khi phát hành chỉ có tác dụng ở snapshot sau; rollback trả lại
đúng metadata cũ. Snapshot tạo trước migration này để null và vẫn đọc bảng `documents`.
"""

from alembic import op

revision = "0027_snapshot_document_meta"
down_revision = "0026_fact_sheet_kinds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE snapshot_documents ADD COLUMN document JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE snapshot_documents DROP COLUMN document")
