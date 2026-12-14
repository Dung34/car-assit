"""Trạng thái `rejected` cho phiên bản tài liệu: bản nháp bị từ chối, giữ lại làm hồ sơ quyết định.

Từ chối chỉ từ `draft`, cần lý do (audit_log); bản bị từ chối không duyệt lại, không vào snapshot.
"""

from alembic import op

revision = "0028_document_rejected"
down_revision = "0027_snapshot_document_meta"
branch_labels = None
depends_on = None


def _set_statuses(statuses: str) -> None:
    op.drop_constraint("ck_documents_status", "documents", type_="check")
    op.create_check_constraint("ck_documents_status", "documents", f"status IN ({statuses})")


def upgrade() -> None:
    _set_statuses("'draft','approved','retired','rejected'")


def downgrade() -> None:
    op.execute("UPDATE documents SET status = 'retired' WHERE status = 'rejected'")
    _set_statuses("'draft','approved','retired'")
