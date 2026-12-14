"""Join maintenance schedule and document management migrations.

0016_document_management whitelists doc types and formats before `maintenance_table`, `png`
and `jpeg` existed, and gives document FKs ON UPDATE CASCADE; 0016_maintenance_rules recreates
maintenance tables without it.
Either branch may run first: 0016_document_management already allows the new values so it
can run on top of maintenance data; this revision keeps the fix-up for databases created before.
"""

from alembic import op

revision = "0024_merge_maintenance"
down_revision = ("0023_merge_monitoring", "0017_maintenance_staging")
branch_labels = None
depends_on = None

_OLD_TYPES = (
    "'vehicle_profile','manual','warranty_policy','sales_policy','price_list','spec_sheet',"
    "'maintenance_schedule','faq','service_policy','fee_regulation'"
)
_NEW_TYPES = _OLD_TYPES + ",'maintenance_table'"
_OLD_FORMATS = "'pdf','markdown','html','csv'"
_NEW_FORMATS = _OLD_FORMATS + ",'png','jpeg'"
_CHECKS = [
    ("ck_documents_doc_type", "documents", "doc_type"),
    ("ck_document_families_doc_type", "document_families", "doc_type"),
    ("ck_documents_format", "documents", "format"),
]
_FK_TABLES = ("maintenance_schedules", "maintenance_items", "maintenance_sources")


def _set_checks(types: str, formats: str) -> None:
    values = {"doc_type": types, "format": formats}
    for name, table, column in _CHECKS:
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, f"{column} IN ({values[column]})")


def _set_fks(on_update: str | None) -> None:
    for table in _FK_TABLES:
        name = f"{table}_doc_id_fkey"
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, "documents", ["doc_id"], ["doc_id"], onupdate=on_update)


def upgrade() -> None:
    _set_checks(_NEW_TYPES, _NEW_FORMATS)
    _set_fks("CASCADE")


def downgrade() -> None:
    _set_fks(None)
    _set_checks(_OLD_TYPES, _OLD_FORMATS)
