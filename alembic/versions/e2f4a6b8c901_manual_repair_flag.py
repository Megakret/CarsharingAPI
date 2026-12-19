"""Отделить ручной признак ремонта от планового ТО.

Revision ID: e2f4a6b8c901
Revises: d8e2f6a1b903
"""

from alembic import op
from sqlalchemy import inspect

revision: str = "e2f4a6b8c901"
down_revision: str | None = "d8e2f6a1b903"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("vehicles")}
    if "require_repair" not in columns:
        op.alter_column("vehicles", "needs_maintenance", new_column_name="require_repair")
        # Старые значения вычислялись автоматически и не означают экстренный ремонт.
        op.execute("UPDATE vehicles SET require_repair = false")
    elif "needs_maintenance" in columns:
        # Начальная миграция создает таблицы из актуального metadata.
        op.drop_column("vehicles", "needs_maintenance")


def downgrade() -> None:
    op.alter_column("vehicles", "require_repair", new_column_name="needs_maintenance")
