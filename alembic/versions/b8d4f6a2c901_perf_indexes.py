"""Индексы для характерных запросов: ближайшие авто, polling команд, история аренд.

- vehicle_states_location_idx: GiST по geography `vehicle_states.location`
  для поиска автомобилей в bounding box (`POST /cars/nearby`);
- idx_vehicle_commands_pending_poll: частичный btree по pending-командам
  для polling датчика (`GET /cars/{car_id}/commands`);
- idx_rent_sessions_user_history: частичный btree по завершённым арендам
  для истории пользователя (`GET /users/{user_id}/rents/history`).

Revision ID: b8d4f6a2c901
Revises: a7c3e9d21f56
"""

from alembic import op

revision: str = "b8d4f6a2c901"
down_revision: str | None = "a7c3e9d21f56"
branch_labels: str | None = None
depends_on: str | None = None

_INDEXES = (
    (
        "vehicle_states_location_idx",
        "CREATE INDEX IF NOT EXISTS vehicle_states_location_idx"
        " ON vehicle_states USING gist (location)",
    ),
    (
        "idx_vehicle_commands_pending_poll",
        "CREATE INDEX IF NOT EXISTS idx_vehicle_commands_pending_poll"
        " ON vehicle_commands USING btree"
        " (vehicle_id, created_at DESC, id DESC)"
        " WHERE status = 'pending'",
    ),
    (
        "idx_rent_sessions_user_history",
        "CREATE INDEX IF NOT EXISTS idx_rent_sessions_user_history"
        " ON rent_sessions USING btree"
        " (user_id, end_time DESC, id DESC)"
        " WHERE end_time IS NOT NULL",
    ),
)


def upgrade() -> None:
    for _, statement in _INDEXES:
        op.execute(statement)


def downgrade() -> None:
    for index_name, _ in _INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {index_name}")
