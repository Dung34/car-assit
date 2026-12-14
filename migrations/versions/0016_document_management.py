"""Quản lý tài liệu theo xe và phiên bản (docs/DATA.md).

Thêm danh mục xe/đời xe, family, applicability, alias doc_id và danh sách file của phiên bản;
thêm cột quản lý cho `documents` (chưa bỏ cột cũ). Mọi FK tới `documents.doc_id` và
`chunks.chunk_id` chuyển sang ON UPDATE CASCADE để đổi doc_id trong một transaction.
Giá trị CHECK chép từ enum trong `src/domain/documents.py` tại thời điểm viết migration.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0016_document_management"
down_revision = "0015_merge_heads"
branch_labels = None
depends_on = None

_SLUG = "'^[a-z0-9]+(-[a-z0-9]+)*$'"
_GROUPS = "'CUV','SEDAN','SUV','MINICAR','E-BUS','MPV','VAN','PICKUP'"
# Gồm cả loại/định dạng của nhánh bảo dưỡng (0016_maintenance_rules) vì nhánh đó có thể đã chạy
# trước và có dữ liệu; 0024_merge_maintenance đặt lại cùng danh sách này.
_DOC_TYPES = (
    "'vehicle_profile','manual','warranty_policy','sales_policy','price_list','spec_sheet',"
    "'maintenance_schedule','faq','service_policy','fee_regulation','maintenance_table'"
)
_FORMATS = "'pdf','markdown','html','csv','png','jpeg'"

# (bảng, cột, bảng đích, cột đích, ON DELETE hiện tại)
_FKS = [
    ("chunks", "doc_id", "documents", "doc_id", "CASCADE"),
    ("document_processing", "doc_id", "documents", "doc_id", "CASCADE"),
    ("figures", "doc_id", "documents", "doc_id", "CASCADE"),
    ("icons", "doc_id", "documents", "doc_id", "CASCADE"),
    ("fact_batches", "doc_id", "documents", "doc_id", None),
    ("snapshot_documents", "doc_id", "documents", "doc_id", None),
    *(
        (table, "doc_id", "documents", "doc_id", None)
        for table in (
            "vehicle_versions",
            "prices",
            "specs",
            "warranty_rules",
            "warranty_exclusions",
            "maintenance_items",
            "fee_rules",
            "colors",
            "promotions",
            "vehicle_sections",
            "vehicle_images",
        )
    ),
    ("chunk_embeddings", "chunk_id", "chunks", "chunk_id", "CASCADE"),
]


def _recreate_fks(on_update: str | None) -> None:
    for table, column, target, target_column, on_delete in _FKS:
        name = f"{table}_{column}_fkey"
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(
            name, table, target, [column], [target_column], ondelete=on_delete, onupdate=on_update
        )


def upgrade() -> None:
    op.create_table(
        "vehicle_models",
        sa.Column("model_key", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column("brand", sa.Text(), nullable=False, server_default="VinFast"),
        sa.Column("vehicle_group", sa.Text(), nullable=False),
        sa.Column("aliases", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.Text(), nullable=False, server_default="on_sale"),
        sa.CheckConstraint(f"model_key ~ {_SLUG}", name="ck_vehicle_models_key"),
        sa.CheckConstraint(f"vehicle_group IN ({_GROUPS})", name="ck_vehicle_models_group"),
        sa.CheckConstraint("status IN ('on_sale','discontinued')", name="ck_vehicle_models_status"),
    )
    op.create_table(
        "vehicle_model_years",
        sa.Column(
            "model_key",
            sa.Text(),
            sa.ForeignKey("vehicle_models.model_key", ondelete="CASCADE", onupdate="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model_year", sa.Integer(), primary_key=True),
        sa.Column("generation", sa.Text()),
        sa.CheckConstraint("model_year BETWEEN 2018 AND 2100", name="ck_vehicle_model_years_year"),
    )
    op.create_table(
        "document_families",
        sa.Column("doc_family", sa.Text(), primary_key=True),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False, server_default="vi"),
        sa.Column("publisher", sa.Text(), nullable=False, server_default="VinFast"),
        sa.Column("source_tier", sa.Text(), nullable=False, server_default="official"),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(f"doc_family ~ {_SLUG}", name="ck_document_families_key"),
        sa.CheckConstraint(f"doc_type IN ({_DOC_TYPES})", name="ck_document_families_doc_type"),
        sa.CheckConstraint("language IN ('vi','en')", name="ck_document_families_language"),
        # dealer: trang phân phối (vinfastvn.vn), không phải kênh chính hãng (ARCHITECTURE.md D2)
        sa.CheckConstraint(
            "source_tier IN ('official','dealer','synthetic','generated')",
            name="ck_document_families_tier",
        ),
        sa.CheckConstraint(
            "scope IN ('vehicle','shared','regulation')", name="ck_document_families_scope"
        ),
    )

    op.add_column(
        "documents",
        sa.Column(
            "doc_family",
            sa.Text(),
            sa.ForeignKey(
                "document_families.doc_family",
                name="documents_doc_family_fkey",
                onupdate="CASCADE",
            ),
        ),
    )
    # Tài liệu đang có đều đang được dùng → approved; bản đăng ký mới mặc định draft
    op.add_column(
        "documents", sa.Column("status", sa.Text(), nullable=False, server_default="approved")
    )
    op.alter_column("documents", "status", server_default="draft")
    op.add_column("documents", sa.Column("effective_date_note", sa.Text()))
    op.add_column("documents", sa.Column("published_date", sa.Date()))
    op.add_column("documents", sa.Column("bytes", sa.BigInteger()))
    op.add_column("documents", sa.Column("created_by", sa.Text()))
    for column in ("created_at", "updated_at"):
        op.add_column(
            "documents",
            sa.Column(
                column, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
            ),
        )
    op.create_check_constraint(
        "ck_documents_status", "documents", "status IN ('draft','approved','retired')"
    )
    op.create_check_constraint("ck_documents_doc_type", "documents", f"doc_type IN ({_DOC_TYPES})")
    op.create_check_constraint("ck_documents_format", "documents", f"format IN ({_FORMATS})")
    op.create_check_constraint("ck_documents_language", "documents", "language IN ('vi','en')")
    op.create_index("ix_documents_family_effective", "documents", ["doc_family", "effective_date"])

    op.create_table(
        "document_vehicles",
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "model_key",
            sa.Text(),
            sa.ForeignKey("vehicle_models.model_key", onupdate="CASCADE"),
            primary_key=True,
        ),
        sa.Column("model_year_from", sa.Integer()),
        sa.Column("model_year_to", sa.Integer()),
        sa.Column("trims", ARRAY(sa.Text())),
        sa.CheckConstraint(
            "model_year_from IS NULL OR model_year_to IS NULL OR model_year_from <= model_year_to",
            name="ck_document_vehicles_years",
        ),
    )
    op.create_index("ix_document_vehicles_model", "document_vehicles", ["model_key"])
    op.create_table(
        "document_aliases",
        sa.Column("old_doc_id", sa.Text(), primary_key=True),
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("old_doc_id <> doc_id", name="ck_document_aliases_distinct"),
    )
    op.create_table(
        "document_files",
        sa.Column("file_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "doc_id",
            sa.Text(),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("relpath", sa.Text(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("media_type", sa.Text()),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("doc_id", "role", "relpath", name="uq_document_files_path"),
        sa.CheckConstraint(
            "role IN ('source','render','text','layout','figure','extract','report')",
            name="ck_document_files_role",
        ),
        sa.CheckConstraint("location IN ('blob','processed')", name="ck_document_files_location"),
        sa.CheckConstraint("bytes >= 0", name="ck_document_files_bytes"),
    )
    op.create_index("ix_document_files_sha256", "document_files", ["sha256"])

    _recreate_fks("CASCADE")


def downgrade() -> None:
    _recreate_fks(None)
    op.drop_table("document_files")
    op.drop_table("document_aliases")
    op.drop_table("document_vehicles")
    op.drop_index("ix_documents_family_effective", table_name="documents")
    for name in (
        "ck_documents_status",
        "ck_documents_doc_type",
        "ck_documents_format",
        "ck_documents_language",
    ):
        op.drop_constraint(name, "documents", type_="check")
    for column in (
        "updated_at",
        "created_at",
        "created_by",
        "bytes",
        "published_date",
        "effective_date_note",
        "status",
        "doc_family",
    ):
        op.drop_column("documents", column)
    op.drop_table("document_families")
    op.drop_table("vehicle_model_years")
    op.drop_table("vehicle_models")
