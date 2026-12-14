"""Bản nháp lịch bảo dưỡng chờ duyệt: nguồn upload, sheet và từng lần sửa."""

from alembic import op

revision = "0017_maintenance_staging"
down_revision = "0016_maintenance_rules"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE maintenance_sources (
    source_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    local_path TEXT NOT NULL,
    checksum_sha256 CHAR(64) NOT NULL,
    content_type TEXT NOT NULL,
    source_uri TEXT NOT NULL,
    doc_id TEXT,
    uploaded_by TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (source_id),
    CHECK (kind IN ('html','image')),
    UNIQUE (checksum_sha256),
    FOREIGN KEY(doc_id) REFERENCES documents (doc_id)
);

CREATE TABLE maintenance_sheets (
    sheet_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    popup TEXT NOT NULL,
    models TEXT[] NOT NULL,
    state TEXT NOT NULL,
    current_rev INTEGER NOT NULL,
    version INTEGER NOT NULL,
    extraction JSONB NOT NULL,
    batch_id TEXT,
    decided_by TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (sheet_id),
    CHECK (state IN ('draft','approved','rejected','superseded')),
    CHECK (cardinality(models) > 0),
    CHECK (state <> 'approved' OR batch_id IS NOT NULL),
    FOREIGN KEY(source_id) REFERENCES maintenance_sources (source_id),
    FOREIGN KEY(batch_id) REFERENCES fact_batches (batch_id)
);
CREATE INDEX ix_maintenance_sheets_state ON maintenance_sheets (state);

CREATE TABLE maintenance_sheet_revisions (
    sheet_id TEXT NOT NULL,
    rev INTEGER NOT NULL,
    sheet JSONB NOT NULL,
    origin TEXT NOT NULL,
    extractor_version TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (sheet_id, rev),
    CHECK (origin IN ('extractor','reviewer')),
    FOREIGN KEY(sheet_id) REFERENCES maintenance_sheets (sheet_id)
);
"""


def upgrade() -> None:
    op.execute(TABLES)


def downgrade() -> None:
    op.execute("DROP TABLE maintenance_sheet_revisions")
    op.execute("DROP TABLE maintenance_sheets")
    op.execute("DROP TABLE maintenance_sources")
