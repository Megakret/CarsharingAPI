"""Добавить границы парковок в виде PostGIS-полигона.

Revision ID: c3f8d6b21a94
Revises: b7e3c2a91f48
"""

from alembic import op

revision: str = "c3f8d6b21a94"
down_revision: str | None = "b7e3c2a91f48"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # NULL допустим: старые парковки без границ не участвуют в проверке
    # завершения аренды.
    op.execute(
        "ALTER TABLE parking_lots"
        " ADD COLUMN IF NOT EXISTS boundary geography(Polygon,4326)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE parking_lots DROP COLUMN IF EXISTS boundary")
