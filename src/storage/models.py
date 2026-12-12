"""PostgreSQL tables; names follow data contract v1.0."""

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData()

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
    Column("raw_payload", JSONB, nullable=False),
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
    Column("trim", Text),
    Column("market", Text, nullable=False, server_default="VN"),
    Column("language", Text, nullable=False, server_default="vi"),
    Column("effective_date", Date),
    Column("version", Text),
    Column("checksum_sha256", CHAR(64), nullable=False, unique=True),
    Column("retrieved_at", DateTime(timezone=True), nullable=False),
    Column("license_note", Text, nullable=False, server_default=""),
)

chunks = Table(
    "chunks",
    metadata,
    Column("chunk_id", Text, primary_key=True),
    Column("doc_id", Text, ForeignKey("documents.doc_id", ondelete="CASCADE"), nullable=False),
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
    UniqueConstraint("doc_id", "chunk_config_hash", "seq", name="uq_chunks_document_config_seq"),
)

# Số chiều cột `embedding`, khớp migration 0002; đổi model khác chiều cần migration mới
EMBEDDING_DIM = 1536

# Retrieval sở hữu bảng này; vector join với `chunks` theo chunk_id
chunk_embeddings = Table(
    "chunk_embeddings",
    metadata,
    Column("chunk_id", Text, ForeignKey("chunks.chunk_id", ondelete="CASCADE")),
    Column("embedding_model", Text),
    Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
    PrimaryKeyConstraint("chunk_id", "embedding_model", name="pk_chunk_embeddings"),
)
