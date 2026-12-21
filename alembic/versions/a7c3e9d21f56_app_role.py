"""Отдельная роль приложения с минимальными привилегиями.

Создаёт роль carsharing_app (пароль берётся из APP_DB_PASSWORD / настройки
app_db_password, в коде не хранится) и выдаёт только те права, которые нужны
API: SELECT/INSERT/UPDATE/DELETE по конкретным таблицам, USAGE/SELECT по
последовательностям, SELECT по VIEW/MV, INSERT в audit-таблицы для триггеров.
Владельцем materialized view роль делается потому, что REFRESH MATERIALIZED
VIEW CONCURRENTLY требует владения представлением.

Revision ID: a7c3e9d21f56
Revises: f6c1d2e83a47
"""

import sqlalchemy as sa

from alembic import op
from src.config.config import SETTINGS

revision: str = "a7c3e9d21f56"
down_revision: str | None = "f6c1d2e83a47"
branch_labels: str | None = None
depends_on: str | None = None

ROLE = "carsharing_app"

# Минимально необходимые права (по фактическим операциям репозиториев).
_TABLE_GRANTS = (
    "GRANT SELECT, INSERT ON users TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON passports, driver_licenses TO carsharing_app",
    "GRANT SELECT ON models TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON rates TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON vehicles TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON vehicle_states TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON rent_sessions TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE, DELETE ON parking_lots TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON sensor_keys, maintenance_keys TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON vehicle_commands TO carsharing_app",
    "GRANT SELECT, INSERT, UPDATE ON vehicle_status_history TO carsharing_app",
    # Заполняются триггерами аудита в той же транзакции.
    "GRANT INSERT ON vehicle_audit, parking_audit TO carsharing_app",
    "GRANT SELECT ON active_rents_view, vehicle_status_view TO carsharing_app",
    "GRANT SELECT ON cars_requiring_maintenance_mv TO carsharing_app",
)

_FUNCTION_GRANTS = (
    "GRANT EXECUTE ON FUNCTION calculate_rent_cost(BIGINT) TO carsharing_app",
    (
        "GRANT EXECUTE ON FUNCTION find_available_cars_in_bbox("
        "DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION,"
        " TEXT) TO carsharing_app"
    ),
)


def _create_role_if_missing() -> bool:
    bind = op.get_bind()
    exists = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :role)"),
        {"role": ROLE},
    ).scalar_one()
    if not exists:
        op.execute(f"CREATE ROLE {ROLE} LOGIN")
        return False
    return True


def _set_password() -> None:
    password = SETTINGS.app_db_password
    if not password:
        return
    bind = op.get_bind()
    # Пароль передаётся bind-параметром в set_config и экранируется %L внутри DO.
    bind.execute(
        sa.text(
            "SELECT set_config('app.temp_role_password', :pw, true)"
        ),
        {"pw": password},
    )
    op.execute(
        f"""
        DO $$
        DECLARE
            pw text := current_setting('app.temp_role_password');
        BEGIN
            EXECUTE format('ALTER ROLE {ROLE} WITH LOGIN PASSWORD %L', pw);
        END;
        $$;
        """
    )
    bind.execute(
        sa.text("SELECT set_config('app.temp_role_password', '', true)")
    )


def upgrade() -> None:
    existed = _create_role_if_missing()
    if not existed and not SETTINGS.app_db_password:
        raise RuntimeError(
            "Не задан APP_DB_PASSWORD: укажите пароль роли carsharing_app "
            "в окружении/.env перед применением миграции"
        )
    _set_password()

    op.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
    op.execute(
        "DO $$ BEGIN"
        f" EXECUTE format('GRANT CONNECT ON DATABASE %I TO {ROLE}',"
        " current_database());"
        " END $$"
    )
    for statement in _TABLE_GRANTS:
        op.execute(statement)
    for statement in _FUNCTION_GRANTS:
        op.execute(statement)

    # REFRESH MATERIALIZED VIEW CONCURRENTLY требует владения MV.
    op.execute(
        f"ALTER MATERIALIZED VIEW cars_requiring_maintenance_mv OWNER TO {ROLE}"
    )

    op.execute(
        f"""
        DO $$
        DECLARE
            seq record;
        BEGIN
            FOR seq IN
                SELECT sequence_schema, sequence_name
                FROM information_schema.sequences
                WHERE sequence_schema = 'public'
            LOOP
                EXECUTE format(
                    'GRANT USAGE, SELECT ON SEQUENCE %I.%I TO {ROLE}',
                    seq.sequence_schema,
                    seq.sequence_name
                );
            END LOOP;
        END;
        $$;
        """
    )


def downgrade() -> None:
    # Вернуть владение MV до DROP OWNED BY, иначе роль утащит представление.
    op.execute(
        "ALTER MATERIALIZED VIEW cars_requiring_maintenance_mv OWNER TO CURRENT_USER"
    )
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
                EXECUTE format(
                    'REVOKE ALL ON DATABASE %I FROM {ROLE}',
                    current_database()
                );
                EXECUTE 'DROP OWNED BY {ROLE}';
                EXECUTE 'DROP ROLE {ROLE}';
            END IF;
        END;
        $$;
        """
    )
