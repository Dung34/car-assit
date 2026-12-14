"""Lịch bảo dưỡng theo rule: maintenance_schedules mới, maintenance_items đổi schema.

Bảng cũ chỉ có mốc + hành động, không giữ được chu kỳ, lần đầu, lặp lại. Đổi tại chỗ vì chưa có dữ
liệu; upgrade dừng nếu còn dòng. Downgrade xóa bảng như các migration khác.
"""

from alembic import op

revision = "0016_maintenance_rules"
down_revision = "0015_merge_heads"
branch_labels = None
depends_on = None


def _require_empty(table: str) -> None:
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM {table}) THEN
                RAISE EXCEPTION '{table} còn dữ liệu: chuyển dữ liệu trước khi đổi schema';
            END IF;
        END $$
    """)


NEW = """
CREATE TABLE maintenance_schedules (
    row_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    source_quote TEXT NOT NULL,
    from_image BOOLEAN NOT NULL,
    model TEXT NOT NULL,
    schedule_key TEXT NOT NULL,
    powertrain TEXT NOT NULL,
    columns JSONB NOT NULL,
    repeat_km INTEGER,
    repeat_months INTEGER,
    repeat_raw TEXT,
    PRIMARY KEY (row_id),
    CHECK (powertrain IN ('ev','ice')),
    CHECK (repeat_km IS NULL OR repeat_km > 0),
    CHECK (repeat_months IS NULL OR repeat_months > 0),
    FOREIGN KEY(batch_id) REFERENCES fact_batches (batch_id),
    FOREIGN KEY(doc_id) REFERENCES documents (doc_id)
);
CREATE INDEX ix_maintenance_schedules_batch ON maintenance_schedules (batch_id);
CREATE INDEX ix_maintenance_schedules_model ON maintenance_schedules (model);

CREATE TABLE maintenance_items (
    row_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    source_quote TEXT NOT NULL,
    from_image BOOLEAN NOT NULL,
    model TEXT NOT NULL,
    schedule_key TEXT NOT NULL,
    item TEXT NOT NULL,
    item_group TEXT,
    equipped_only BOOLEAN NOT NULL,
    rule_kind TEXT NOT NULL,
    action TEXT NOT NULL,
    condition TEXT NOT NULL,
    milestone_km INTEGER,
    milestone_months INTEGER,
    every_km INTEGER,
    every_months INTEGER,
    first_km INTEGER,
    first_months INTEGER,
    at_km INTEGER,
    at_months INTEGER,
    raw_value TEXT NOT NULL,
    PRIMARY KEY (row_id),
    CHECK (rule_kind IN ('milestone','interval','once','note')),
    CHECK (action IN ('inspect','replace','note')),
    CHECK (condition IN ('normal','severe')),
    CHECK ((action = 'note') = (rule_kind = 'note')),
    CHECK (rule_kind = 'milestone' OR (milestone_km IS NULL AND milestone_months IS NULL)),
    CHECK (rule_kind = 'interval' OR (every_km IS NULL AND every_months IS NULL
        AND first_km IS NULL AND first_months IS NULL)),
    CHECK (rule_kind = 'once' OR (at_km IS NULL AND at_months IS NULL)),
    CHECK (rule_kind <> 'milestone' OR milestone_km IS NOT NULL OR milestone_months IS NOT NULL),
    CHECK (rule_kind <> 'interval' OR every_km IS NOT NULL OR every_months IS NOT NULL),
    CHECK (rule_kind <> 'once' OR at_km IS NOT NULL OR at_months IS NOT NULL),
    CHECK (COALESCE(milestone_km, 0) >= 0 AND COALESCE(milestone_months, 0) >= 0
        AND COALESCE(every_km, 1) > 0 AND COALESCE(every_months, 1) > 0
        AND COALESCE(first_km, 1) > 0 AND COALESCE(first_months, 1) > 0
        AND COALESCE(at_km, 1) > 0 AND COALESCE(at_months, 1) > 0),
    FOREIGN KEY(batch_id) REFERENCES fact_batches (batch_id),
    FOREIGN KEY(doc_id) REFERENCES documents (doc_id)
);
CREATE INDEX ix_maintenance_items_batch ON maintenance_items (batch_id);
CREATE INDEX ix_maintenance_items_model ON maintenance_items (model, schedule_key)
"""

OLD = """
CREATE TABLE maintenance_items (
    row_id TEXT NOT NULL,
    batch_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    source_locator TEXT NOT NULL,
    source_quote TEXT NOT NULL,
    from_image BOOLEAN NOT NULL,
    model TEXT NOT NULL,
    item TEXT NOT NULL,
    milestone_km INTEGER,
    milestone_months INTEGER,
    action TEXT NOT NULL,
    raw_value TEXT NOT NULL,
    PRIMARY KEY (row_id),
    CHECK (action IN ('inspect','replace','note')),
    CHECK (milestone_km IS NULL OR milestone_km >= 0),
    CHECK (milestone_months IS NULL OR milestone_months >= 0),
    CHECK (action = 'note' OR milestone_km IS NOT NULL OR milestone_months IS NOT NULL),
    FOREIGN KEY(batch_id) REFERENCES fact_batches (batch_id),
    FOREIGN KEY(doc_id) REFERENCES documents (doc_id)
);
CREATE INDEX ix_maintenance_items_batch ON maintenance_items (batch_id)
"""


def upgrade() -> None:
    _require_empty("maintenance_items")
    op.execute("DROP TABLE maintenance_items")
    op.execute(NEW)


def downgrade() -> None:
    op.execute("DROP TABLE maintenance_items")
    op.execute("DROP TABLE maintenance_schedules")
    op.execute(OLD)
