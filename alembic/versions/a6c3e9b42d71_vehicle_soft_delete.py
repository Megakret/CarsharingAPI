"""Хранить удалённые автомобили для истории поездок.

Revision ID: a6c3e9b42d71
Revises: f1a2b3c4d5e6
"""

import sqlalchemy as sa
from alembic import op

revision: str = "a6c3e9b42d71"
down_revision: str | None = "f1a2b3c4d5e6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    # Начальная миграция создаёт таблицы из актуального metadata.
    if "deleted_at" not in {col["name"] for col in inspector.get_columns("vehicles")}:
        op.add_column(
            "vehicles", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM vehicles WHERE deleted_at IS NOT NULL)")
    ):
        raise RuntimeError("Откат миграции вернёт архивные автомобили в автопарк")
    op.drop_column("vehicles", "deleted_at")
