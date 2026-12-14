"""Ràng buộc bản nháp theo loại dữ kiện.

- Nguồn nhận thêm `pdf`, `json` (file upload) và `document` (văn bản đã đăng ký, dùng cho validity).
- Chỉ lịch bảo dưỡng bắt buộc có mẫu xe; phí, validity, địa điểm không gắn xe.
- Validity và địa điểm ghi thẳng vào bảng của chúng khi duyệt, không sinh fact_batch.
- Loại tài liệu `fact_table`: nguồn của bảng nhập trên trang admin, chỉ dùng cho tool (không chunk).
"""

from alembic import op

revision = "0026_fact_sheet_kinds"
down_revision = "0025_fact_sheets"
branch_labels = None
depends_on = None

FORMATS = "'html','image','pdf','json','document'"
_OLD_TYPES = (
    "'vehicle_profile','manual','warranty_policy','sales_policy','price_list','spec_sheet',"
    "'maintenance_schedule','faq','service_policy','fee_regulation','maintenance_table'"
)
_DOC_TYPE_CHECKS = (
    ("ck_documents_doc_type", "documents"),
    ("ck_document_families_doc_type", "document_families"),
)


def _set_doc_types(types: str) -> None:
    for name, table in _DOC_TYPE_CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"doc_type IN ({types})")


def upgrade() -> None:
    _set_doc_types(_OLD_TYPES + ",'fact_table'")
    op.execute("ALTER TABLE fact_sources DROP CONSTRAINT fact_sources_format_check")
    op.execute(
        f"ALTER TABLE fact_sources ADD CONSTRAINT fact_sources_format_check "
        f"CHECK (format IN ({FORMATS}))"
    )
    op.execute("ALTER TABLE fact_sheets DROP CONSTRAINT IF EXISTS maintenance_sheets_models_check")
    op.execute("ALTER TABLE fact_sheets DROP CONSTRAINT IF EXISTS maintenance_sheets_check")
    op.execute(
        "ALTER TABLE fact_sheets ADD CONSTRAINT fact_sheets_models_check "
        "CHECK (kind <> 'maintenance' OR cardinality(models) > 0)"
    )
    op.execute(
        "ALTER TABLE fact_sheets ADD CONSTRAINT fact_sheets_batch_check "
        "CHECK (state <> 'approved' OR batch_id IS NOT NULL OR kind IN ('validity','location'))"
    )


def downgrade() -> None:
    used = op.get_bind().exec_driver_sql(
        "SELECT 1 FROM documents WHERE doc_type = 'fact_table' LIMIT 1"
    )
    if used.first():
        raise RuntimeError("Còn tài liệu fact_table đã duyệt; gỡ các bảng đó trước khi downgrade")
    for table in ("fact_sheet_revisions", "fact_sheets", "fact_sources"):
        key = "sheet_id IN (SELECT sheet_id FROM fact_sheets WHERE kind <> 'maintenance')"
        op.execute(
            f"DELETE FROM {table} WHERE "
            + (key if table == "fact_sheet_revisions" else "kind <> 'maintenance'")
        )
    op.execute("ALTER TABLE fact_sheets DROP CONSTRAINT fact_sheets_batch_check")
    op.execute("ALTER TABLE fact_sheets DROP CONSTRAINT fact_sheets_models_check")
    op.execute(
        "ALTER TABLE fact_sheets ADD CONSTRAINT maintenance_sheets_check "
        "CHECK (state <> 'approved' OR batch_id IS NOT NULL)"
    )
    op.execute(
        "ALTER TABLE fact_sheets ADD CONSTRAINT maintenance_sheets_models_check "
        "CHECK (cardinality(models) > 0)"
    )
    op.execute("ALTER TABLE fact_sources DROP CONSTRAINT fact_sources_format_check")
    op.execute(
        "ALTER TABLE fact_sources ADD CONSTRAINT fact_sources_format_check "
        "CHECK (format IN ('html','image'))"
    )
    _set_doc_types(_OLD_TYPES)
