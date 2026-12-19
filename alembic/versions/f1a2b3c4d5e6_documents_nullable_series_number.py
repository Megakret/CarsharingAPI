"""Сделать серию и номер документов необязательными.

Паспорт и водительское удостоверение получают серию/номер только после того,
как админ подтвердит документ. Отклонённый документ хранит статус rejected без
серии/номера, поэтому колонки становятся NULL-able. UNIQUE(series, number)
продолжает запрещать повторную регистрацию одного документа: в PostgreSQL
NULL-значения в UNIQUE-ограничении не конфликтуют между собой.

Revision ID: f1a2b3c4d5e6
Revises: e2f4a6b8c901
"""

from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | None = "e2f4a6b8c901"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.alter_column("passports", "series", nullable=True)
    op.alter_column("passports", "number", nullable=True)
    op.alter_column("driver_licenses", "series", nullable=True)
    op.alter_column("driver_licenses", "number", nullable=True)


def downgrade() -> None:
    op.alter_column("passports", "series", nullable=False)
    op.alter_column("passports", "number", nullable=False)
    op.alter_column("driver_licenses", "series", nullable=False)
    op.alter_column("driver_licenses", "number", nullable=False)
