"""Привязать ключи датчиков к автомобилям.

Revision ID: b2d7f4a91c63
Revises: a6c3e9b42d71
"""

import sqlalchemy as sa
from alembic import op

revision: str = "b2d7f4a91c63"
down_revision: str | None = "a6c3e9b42d71"
branch_labels: str | None = None
depends_on: str | None = None


def _revoke_sensor_keys() -> None:
    op.execute(
        """
        UPDATE api_keys
        SET revoked_at = LEAST(GREATEST(now(), created_at), expires_at)
        WHERE role = 'sensor' AND revoked_at IS NULL
        """
    )


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    # Начальная миграция создаёт таблицы из актуального metadata.
    if "api_keys" not in inspector.get_table_names():
        return
    columns = inspector.get_columns("api_keys")
    if "vehicle_id" in {column["name"] for column in columns}:
        return
    op.add_column("api_keys", sa.Column("vehicle_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_api_keys_vehicle_id_vehicles",
        "api_keys",
        "vehicles",
        ["vehicle_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    _revoke_sensor_keys()
    op.create_check_constraint(
        op.f("ck_api_keys_role_vehicle"),
        "api_keys",
        "(role = 'maintenance' AND vehicle_id IS NULL)"
        " OR (role = 'sensor' AND (vehicle_id IS NOT NULL OR revoked_at IS NOT NULL))",
    )


def downgrade() -> None:
    # После отката старое приложение снова проверяет только роль ключа.
    if "api_keys" not in sa.inspect(op.get_bind()).get_table_names():
        return
    _revoke_sensor_keys()
    op.drop_constraint(op.f("ck_api_keys_role_vehicle"), "api_keys", type_="check")
    op.drop_constraint("fk_api_keys_vehicle_id_vehicles", "api_keys", type_="foreignkey")
    op.drop_column("api_keys", "vehicle_id")
