"""Добавить признак необходимости ТО автомобиля.

Revision ID: d8e2f6a1b903
Revises: c4b1a9e2d7f3
"""

from alembic import op

revision: str = "d8e2f6a1b903"
down_revision: str | None = "c4b1a9e2d7f3"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # При установке с нуля колонку уже создает начальная миграция.
    op.execute(
        "ALTER TABLE vehicles ADD COLUMN IF NOT EXISTS"
        " needs_maintenance boolean NOT NULL DEFAULT false"
    )
    op.execute(
        "UPDATE vehicles AS v SET needs_maintenance = true"
        " WHERE EXISTS (SELECT 1 FROM vehicle_status_history AS h"
        " WHERE h.vehicle_id = v.id AND h.status = 'on_maintenance'"
        " AND h.active_to IS NULL AND h.active_from <= CURRENT_TIMESTAMP)"
    )
    # Машинам без истории начинаем отсчет ТО с момента миграции.
    op.execute(
        "INSERT INTO vehicle_status_history (vehicle_id, status, active_from)"
        " SELECT v.id, 'available', CURRENT_TIMESTAMP FROM vehicles AS v"
        " WHERE NOT EXISTS (SELECT 1 FROM vehicle_status_history AS h"
        " WHERE h.vehicle_id = v.id)"
    )


def downgrade() -> None:
    op.drop_column("vehicles", "needs_maintenance")
