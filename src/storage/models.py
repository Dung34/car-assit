"""PostgreSQL tables; names follow data contract v1.0."""

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    Date,
    DateTime,
    Double,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from src.domain.documents import DocType, Language, SourceFormat, VehicleGroup

metadata = MetaData()

SLUG_CHECK = "~ '^[a-z0-9]+(-[a-z0-9]+)*$'"


def _in(column: str, values) -> str:
    return f"{column} IN ({','.join(repr(str(v)) for v in values)})"


locations = Table(
    "locations",
    metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("source", Text, nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("address", Text),
    Column("type_codes", ARRAY(Text), nullable=False),
    Column("latitude", Double),
    Column("longitude", Double),
    Column("hotline", Text),
    Column("service_hotline", Text),
    Column("is_active", Boolean),
    Column("hours", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("attributes", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("source_admin_codes", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("source_url", Text, nullable=False),
    Column("source_updated_at", DateTime(timezone=True)),
    Column("retrieved_at", DateTime(timezone=True), nullable=False),
    Column("content_hash", CHAR(64), nullable=False),
    Column("needs_review", Boolean, nullable=False, server_default=text("false")),
    Column("quality_issues", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    # Tên + địa chỉ không dấu (hàm vn_search_key, migration 0012) để tìm theo khu vực
    Column(
        "search_text",
        Text,
        Computed("vn_search_key(name || ' ' || coalesce(address, ''))", persisted=True),
    ),
    UniqueConstraint("source", "entity_id", name="uq_locations_source_entity"),
    CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_locations_latitude"),
    CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_locations_longitude"),
    CheckConstraint(
        "(latitude IS NULL) = (longitude IS NULL)", name="ck_locations_coordinate_pair"
    ),
)
Index("ix_locations_type_codes", locations.c.type_codes, postgresql_using="gin")

documents = Table(
    "documents",
    metadata,
    Column("doc_id", Text, primary_key=True),
    Column("title", Text, nullable=False),
    Column("source_uri", Text, nullable=False),
    Column("format", Text, nullable=False),
    Column("doc_type", Text, nullable=False),
    Column("brand", Text, nullable=False, server_default="VinFast"),
    Column("model", Text),
    Column("model_year", Integer),
    Column("vehicle_group", Text),
    Column("trim", Text),
    Column("market", Text, nullable=False, server_default="VN"),
    Column("language", Text, nullable=False, server_default="vi"),
    Column("effective_date", Date),
    Column("version", Text),
    Column("checksum_sha256", CHAR(64), nullable=False, unique=True),
    Column("retrieved_at", DateTime(timezone=True), nullable=False),
    Column("license_note", Text, nullable=False, server_default=""),
    # Cột quản lý phiên bản (migration 0016); không thuộc hợp đồng Document
    Column(
        "doc_family",
        Text,
        ForeignKey(
            "document_families.doc_family", name="documents_doc_family_fkey", onupdate="CASCADE"
        ),
    ),
    Column("status", Text, nullable=False, server_default="draft"),
    Column("effective_date_note", Text),
    Column("published_date", Date),
    Column("bytes", BigInteger),
    Column("created_by", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(
        "status IN ('draft','approved','retired','rejected')", name="ck_documents_status"
    ),
    CheckConstraint(_in("doc_type", DocType), name="ck_documents_doc_type"),
    CheckConstraint(_in("format", SourceFormat), name="ck_documents_format"),
    CheckConstraint(_in("language", Language), name="ck_documents_language"),
    Index("ix_documents_family_effective", "doc_family", "effective_date"),
)

vehicle_models = Table(
    "vehicle_models",
    metadata,
    Column("model_key", Text, primary_key=True),
    Column("name", Text, nullable=False, unique=True),
    Column("brand", Text, nullable=False, server_default="VinFast"),
    Column("vehicle_group", Text, nullable=False),
    Column("aliases", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("status", Text, nullable=False, server_default="on_sale"),
    CheckConstraint(f"model_key {SLUG_CHECK}", name="ck_vehicle_models_key"),
    CheckConstraint(_in("vehicle_group", VehicleGroup), name="ck_vehicle_models_group"),
    CheckConstraint("status IN ('on_sale','discontinued')", name="ck_vehicle_models_status"),
)

vehicle_model_years = Table(
    "vehicle_model_years",
    metadata,
    Column(
        "model_key",
        Text,
        ForeignKey("vehicle_models.model_key", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    ),
    Column("model_year", Integer, primary_key=True),
    Column("generation", Text),
    CheckConstraint("model_year BETWEEN 2018 AND 2100", name="ck_vehicle_model_years_year"),
)

document_families = Table(
    "document_families",
    metadata,
    Column("doc_family", Text, primary_key=True),
    Column("doc_type", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("language", Text, nullable=False, server_default="vi"),
    Column("publisher", Text, nullable=False, server_default="VinFast"),
    Column("source_tier", Text, nullable=False, server_default="official"),
    Column("scope", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(f"doc_family {SLUG_CHECK}", name="ck_document_families_key"),
    CheckConstraint(_in("doc_type", DocType), name="ck_document_families_doc_type"),
    CheckConstraint(_in("language", Language), name="ck_document_families_language"),
    # dealer: trang phân phối (vinfastvn.vn), không phải kênh chính hãng (docs/ARCHITECTURE.md D2)
    CheckConstraint(
        "source_tier IN ('official','dealer','synthetic','generated')",
        name="ck_document_families_tier",
    ),
    CheckConstraint(
        "scope IN ('vehicle','shared','regulation')", name="ck_document_families_scope"
    ),
)

# Applicability: phiên bản áp dụng cho xe/đời xe nào; family scope shared/regulation không cần dòng
document_vehicles = Table(
    "document_vehicles",
    metadata,
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    ),
    Column(
        "model_key",
        Text,
        ForeignKey("vehicle_models.model_key", onupdate="CASCADE"),
        primary_key=True,
    ),
    Column("model_year_from", Integer),
    Column("model_year_to", Integer),
    Column("trims", ARRAY(Text)),
    CheckConstraint(
        "model_year_from IS NULL OR model_year_to IS NULL OR model_year_from <= model_year_to",
        name="ck_document_vehicles_years",
    ),
    Index("ix_document_vehicles_model", "model_key"),
)

# doc_id cũ → mới, để resolve citation/trace/eval trước khi đổi tên
document_aliases = Table(
    "document_aliases",
    metadata,
    Column("old_doc_id", Text, primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("old_doc_id <> doc_id", name="ck_document_aliases_distinct"),
)

# File nguồn (blob theo sha256) và artifact dẫn xuất (processed/<doc_id>/) của một phiên bản
document_files = Table(
    "document_files",
    metadata,
    Column("file_id", BigInteger, Identity(always=True), primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("role", Text, nullable=False),
    Column("relpath", Text, nullable=False),
    Column("sha256", CHAR(64), nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("media_type", Text),
    Column("location", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("doc_id", "role", "relpath", name="uq_document_files_path"),
    CheckConstraint(
        "role IN ('source','render','text','layout','figure','extract','report')",
        name="ck_document_files_role",
    ),
    CheckConstraint("location IN ('blob','processed')", name="ck_document_files_location"),
    CheckConstraint("bytes >= 0", name="ck_document_files_bytes"),
    Index("ix_document_files_sha256", "sha256"),
)

# Lịch sử xử lý một phiên bản và từng bước (migration 0017); flow trên UI đọc từ đây
pipeline_runs = Table(
    "pipeline_runs",
    metadata,
    Column("run_id", Text, primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("trigger", Text, nullable=False),
    Column("requested_by", Text),
    Column("config", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("code_version", Text),
    Column("status", Text, nullable=False),
    Column("queued_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("error", Text),
    CheckConstraint("trigger IN ('ui','cli','backfill')", name="ck_pipeline_runs_trigger"),
    CheckConstraint(
        "status IN ('queued','running','succeeded','failed')", name="ck_pipeline_runs_status"
    ),
    Index("ix_pipeline_runs_doc", "doc_id", "queued_at"),
    Index("ix_pipeline_runs_status", "status", "queued_at"),
)

pipeline_steps = Table(
    "pipeline_steps",
    metadata,
    Column("step_id", Text, primary_key=True),
    Column("run_id", Text, ForeignKey("pipeline_runs.run_id", ondelete="CASCADE"), nullable=False),
    Column("stage", Text, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("stats", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("error", Text),
    UniqueConstraint("run_id", "stage", name="uq_pipeline_steps_stage"),
    CheckConstraint(
        "status IN ('pending','running','succeeded','failed','skipped','reused')",
        name="ck_pipeline_steps_status",
    ),
)

# Mỗi bộ chunk của (doc_id, config); bộ được phục vụ xem CURRENT_SET (tool_models.py)
chunk_sets = Table(
    "chunk_sets",
    metadata,
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    ),
    Column("set_key", CHAR(8), primary_key=True),
    Column("chunk_config_hash", CHAR(8), nullable=False),
    Column("revision", BigInteger, Identity(), nullable=False, unique=True),
    Column("step_id", Text, ForeignKey("pipeline_steps.step_id", ondelete="SET NULL")),
    Column("num_chunks", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_chunk_sets_config", "doc_id", "chunk_config_hash", "revision"),
)

chunks = Table(
    "chunks",
    metadata,
    Column("chunk_id", Text, primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("seq", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("page_start", Integer),
    Column("page_end", Integer),
    Column("section_path", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("section_id", Text),
    Column("chunker", Text, nullable=False),
    Column("chunk_config_hash", CHAR(8), nullable=False),
    Column("doc_type", Text, nullable=False),
    Column("model", Text),
    Column("model_year", Integer),
    Column("language", Text, nullable=False),
    Column("set_key", CHAR(8), nullable=False),
    Column("text_sha256", CHAR(64), nullable=False),
    ForeignKeyConstraint(
        ["doc_id", "set_key"],
        ["chunk_sets.doc_id", "chunk_sets.set_key"],
        name="chunks_chunk_set_fkey",
        ondelete="CASCADE",
        onupdate="CASCADE",
    ),
    UniqueConstraint("doc_id", "set_key", "seq", name="uq_chunks_set_seq"),
    Index("ix_chunks_text_sha256", "text_sha256"),
    Index("ix_chunks_config", "chunk_config_hash"),
)

# Số chiều cột `embedding`, khớp migration 0002; đổi model khác chiều cần migration mới.
# Lưu halfvec (16 bit, migration 0021): nửa dung lượng, xếp hạng cosine gần như không đổi.
EMBEDDING_DIM = 1536

# Retrieval sở hữu bảng này; vector join với `chunks` theo chunk_id
chunk_embeddings = Table(
    "chunk_embeddings",
    metadata,
    Column("chunk_id", Text, ForeignKey("chunks.chunk_id", ondelete="CASCADE", onupdate="CASCADE")),
    Column("embedding_model", Text),
    Column("embedding", HALFVEC(EMBEDDING_DIM), nullable=False),
    PrimaryKeyConstraint("chunk_id", "embedding_model", name="pk_chunk_embeddings"),
    # HNSW (migration 0022): trên CPU chia sẻ của cloud, quét tuần tự ~20k vector mất vài giây
    Index(
        "ix_chunk_embeddings_hnsw",
        "embedding",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "halfvec_cosine_ops"},
    ),
)

# Hình của tài liệu; không phụ thuộc chunk config. Cũng là cache VLM (xem migration 0003)
figures = Table(
    "figures",
    metadata,
    Column("figure_id", Text, primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("pdf_page", Integer),  # Hình PDF; hình sách HTML dùng section_id
    Column("bbox", ARRAY(Float)),
    Column("section_id", Text),
    Column("image_path", Text, nullable=False),
    Column("image_sha256", CHAR(64), nullable=False),
    Column("callouts", JSONB, nullable=False),
    Column("callout_issues", JSONB, nullable=False),
    Column("description", JSONB, nullable=False),
    Column("status", Text, nullable=False, server_default="draft"),
    Column("vlm_model", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    # Chunk riêng của hình theo lần ingest gần nhất; không FK vì chunk đổi theo config
    Column("chunk_id", Text),
    Index("ix_figures_description_cache", "image_sha256", "prompt_version", "vlm_model"),
)

# Từ điển icon của tài liệu; tên và mô tả lấy từ bảng trong tài liệu, không qua VLM
icons = Table(
    "icons",
    metadata,
    Column("icon_id", Text, primary_key=True),
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    ),
    Column("phash", Text, nullable=False),
    Column("image_path", Text, nullable=False),
    Column("name_vi", Text, nullable=False),
    Column("description_vi", Text, nullable=False),
    Column("occurrences", JSONB, nullable=False),
    Column("callout_refs", JSONB, nullable=False),
)


# Khoảng hiệu lực văn bản ghi (migration 0019); nạp từ reviewed/validity/<doc_id>.yaml
validity_periods = Table(
    "validity_periods",
    metadata,
    # period_id sinh từ nội dung: cùng điều khoản ở hai thông báo trùng id → khóa theo văn bản
    Column(
        "doc_id",
        Text,
        ForeignKey("documents.doc_id", ondelete="CASCADE", onupdate="CASCADE"),
        primary_key=True,
    ),
    Column("period_id", Text, primary_key=True),
    Column("section", Text, nullable=False),
    Column("page", Integer),
    Column("valid_from", Date),
    Column("valid_to", Date),
    Column("end_condition", Text),
    Column("date_basis", Text, nullable=False),
    Column("date_precision", Text),
    Column("model_keys", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    Column("evidence", Text, nullable=False),
    Column("review_notes", Text),
    CheckConstraint(
        "valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to",
        name="ck_validity_periods_range",
    ),
)
