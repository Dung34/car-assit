"""fee_rules: thêm loại inspection_certificate_fee (lệ phí cấp giấy chứng nhận kiểm định).

Đăng kiểm xe mới gồm hai khoản từ hai văn bản: giá dịch vụ (inspection_fee, QĐ 1838/QĐ-BXD,
chịu VAT) và lệ phí cấp giấy (TT 156/2025/TT-BTC, không VAT). Gộp một loại thì tool coi là xung đột.
"""

from alembic import op

revision = "0014_fee_inspection_certificate"
down_revision = "0013_feedback"
branch_labels = None
depends_on = None

_OLD = (
    "'registration_tax','plate_fee','road_maintenance_fee_1y','compulsory_insurance_1y',"
    "'inspection_fee'"
)


def upgrade() -> None:
    op.drop_constraint("fee_rules_fee_type_check", "fee_rules", type_="check")
    op.create_check_constraint(
        "fee_rules_fee_type_check",
        "fee_rules",
        f"fee_type IN ({_OLD},'inspection_certificate_fee')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM fee_rules WHERE fee_type = 'inspection_certificate_fee'")
    op.drop_constraint("fee_rules_fee_type_check", "fee_rules", type_="check")
    op.create_check_constraint("fee_rules_fee_type_check", "fee_rules", f"fee_type IN ({_OLD})")
