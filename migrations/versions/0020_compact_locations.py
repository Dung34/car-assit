"""Gọn bảng locations để DB vừa gói cloud nhỏ.

- Bỏ `raw_payload`: JSON gốc của locator chỉ dùng lúc chuẩn bị; file dump (có checksum trong
  provenance) đã giữ nguồn.
- Xoá điểm chỉ thuộc loại đổi pin / sạc xe máy điện (NOT_INGESTED_TYPES): ngoài phạm vi trợ lý ô
  tô; lần nạp sau cũng bỏ qua chúng.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020_compact_locations"
down_revision = "0019_validity_periods"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM locations WHERE type_codes <@ ARRAY['5841', '2445']::text[]")
    op.drop_column("locations", "raw_payload")


def downgrade() -> None:
    # JSON gốc không khôi phục được từ DB; nạp lại locator nếu cần
    op.add_column(
        "locations",
        sa.Column(
            "raw_payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
