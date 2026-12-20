"""Разбить api_keys на sensor_keys и maintenance_keys.

Revision ID: d7e9f1a3c5b2
Revises: b2d7f4a91c63
"""

import sqlalchemy as sa
from alembic import op

revision: str = "d7e9f1a3c5b2"
down_revision: str | None = "b2d7f4a91c63"
branch_labels: str | None = None
depends_on: str | None = None

_SEQUENCE = "api_key_id_seq"

# Общая последовательность id нужна, чтобы id ключей оставались сквозными
# (однозначный DELETE /api-keys/{id}), хотя ключи лежат в двух таблицах.
_CREATE_SENSOR_KEYS = f"""
CREATE TABLE sensor_keys (
    id BIGINT PRIMARY KEY DEFAULT nextval('{_SEQUENCE}'),
    key_hash TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    CONSTRAINT ck_sensor_keys_expires_after_created
        CHECK (expires_at IS NULL OR expires_at >= created_at),
    CONSTRAINT ck_sensor_keys_revoked_after_created
        CHECK (revoked_at IS NULL OR revoked_at >= created_at),
    CONSTRAINT ck_sensor_keys_revoked_before_expires
        CHECK (revoked_at IS NULL OR expires_at IS NULL OR revoked_at <= expires_at),
    CONSTRAINT ck_sensor_keys_vehicle_or_revoked
        CHECK (vehicle_id IS NOT NULL OR revoked_at IS NOT NULL)
)
"""

_CREATE_MAINTENANCE_KEYS = f"""
CREATE TABLE maintenance_keys (
    id BIGINT PRIMARY KEY DEFAULT nextval('{_SEQUENCE}'),
    key_hash TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    CONSTRAINT ck_maintenance_keys_expires_after_created
        CHECK (expires_at IS NULL OR expires_at >= created_at),
    CONSTRAINT ck_maintenance_keys_revoked_after_created
        CHECK (revoked_at IS NULL OR revoked_at >= created_at),
    CONSTRAINT ck_maintenance_keys_revoked_before_expires
        CHECK (revoked_at IS NULL OR expires_at IS NULL OR revoked_at <= expires_at)
)
"""


def _create_unrevoke_triggers() -> None:
    op.execute(
        "CREATE TRIGGER trg_prevent_api_key_unrevoke"
        " BEFORE UPDATE OF revoked_at ON sensor_keys"
        " FOR EACH ROW EXECUTE FUNCTION prevent_api_key_unrevoke()"
    )
    op.execute(
        "CREATE TRIGGER trg_prevent_api_key_unrevoke"
        " BEFORE UPDATE OF revoked_at ON maintenance_keys"
        " FOR EACH ROW EXECUTE FUNCTION prevent_api_key_unrevoke()"
    )


def _drop_unrevoke_triggers() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_prevent_api_key_unrevoke ON sensor_keys")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_prevent_api_key_unrevoke ON maintenance_keys"
    )


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "api_keys" not in inspector.get_table_names():
        # Свежая БД: начальная миграция уже создала sensor_keys/maintenance_keys
        # из актуального metadata — разбивать нечего.
        return

    op.execute(f"CREATE SEQUENCE IF NOT EXISTS {_SEQUENCE}")
    op.execute(
        f"SELECT setval('{_SEQUENCE}',"
        " COALESCE((SELECT max(id) FROM api_keys), 1))"
    )

    op.execute(_CREATE_SENSOR_KEYS)
    op.execute(_CREATE_MAINTENANCE_KEYS)

    # Переносим все ключи датчиков, включая легаси-ключи без привязки к машине:
    # предыдущая миграция (b2d7f4a91c63) их отозвала, поэтому vehicle_id может
    # быть NULL, а revoked_at — заполнен.
    op.execute(
        """
        INSERT INTO sensor_keys
            (id, key_hash, name, vehicle_id, created_at, expires_at, revoked_at)
        SELECT id, key_hash, name, vehicle_id, created_at, expires_at, revoked_at
        FROM api_keys
        WHERE role = 'sensor'
        """
    )
    op.execute(
        """
        INSERT INTO maintenance_keys
            (id, key_hash, name, created_at, expires_at, revoked_at)
        SELECT id, key_hash, name, created_at, expires_at, revoked_at
        FROM api_keys
        WHERE role = 'maintenance'
        """
    )

    _create_unrevoke_triggers()

    op.execute("DROP TABLE api_keys")
    op.execute("DROP TYPE IF EXISTS api_key_role")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "api_keys" in inspector.get_table_names():
        # Таблица уже восстановлена — откатывать нечего.
        return

    op.execute("CREATE TYPE api_key_role AS ENUM ('maintenance', 'sensor')")
    op.execute(
        """
        CREATE TABLE api_keys (
            id BIGINT PRIMARY KEY,
            key_hash TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            role api_key_role NOT NULL,
            vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL,
            expires_at TIMESTAMPTZ,
            revoked_at TIMESTAMPTZ,
            CONSTRAINT ck_api_keys_expires_after_created
                CHECK (expires_at IS NULL OR expires_at >= created_at),
            CONSTRAINT ck_api_keys_revoked_after_created
                CHECK (revoked_at IS NULL OR revoked_at >= created_at),
            CONSTRAINT ck_api_keys_revoked_before_expires
                CHECK (revoked_at IS NULL OR expires_at IS NULL OR revoked_at <= expires_at),
            CONSTRAINT ck_api_keys_role_vehicle
                CHECK ((role = 'maintenance' AND vehicle_id IS NULL)
                    OR (role = 'sensor'
                        AND (vehicle_id IS NOT NULL OR revoked_at IS NOT NULL)))
        )
        """
    )

    op.execute(
        """
        INSERT INTO api_keys
            (id, key_hash, name, role, vehicle_id, created_at, expires_at, revoked_at)
        SELECT id, key_hash, name, 'sensor'::api_key_role, vehicle_id,
               created_at, expires_at, revoked_at
        FROM sensor_keys
        """
    )
    op.execute(
        """
        INSERT INTO api_keys
            (id, key_hash, name, role, vehicle_id, created_at, expires_at, revoked_at)
        SELECT id, key_hash, name, 'maintenance'::api_key_role, NULL,
               created_at, expires_at, revoked_at
        FROM maintenance_keys
        """
    )

    op.execute(
        "CREATE TRIGGER trg_prevent_api_key_unrevoke"
        " BEFORE UPDATE OF revoked_at ON api_keys"
        " FOR EACH ROW EXECUTE FUNCTION prevent_api_key_unrevoke()"
    )

    _drop_unrevoke_triggers()
    op.execute("DROP TABLE sensor_keys")
    op.execute("DROP TABLE maintenance_keys")
    op.execute(f"DROP SEQUENCE IF EXISTS {_SEQUENCE}")
