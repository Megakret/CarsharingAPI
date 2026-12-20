"""Создание всех таблиц из ER-схемы и дополнительных ограничений целостности.

Декларативная часть схемы (таблицы, enum-типы, CHECK/UNIQUE/FK) — в
`src/tables/tables.py`. Здесь задаются ограничения, которые нельзя выразить
декларативно в SQLAlchemy Core: частичные UNIQUE-индексы, EXCLUDE-constraint
и триггеры.

Revision ID: c4b1a9e2d7f3
Revises:
Create Date: 2026-12-18
"""

from alembic import op
from src.tables.tables import metadata

revision: str = "c4b1a9e2d7f3"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

# --- Триггерные функции ----------------------------------------------------

_FN_PREVENT_ON_MAINTENANCE_WHEN_RENTED = """
CREATE OR REPLACE FUNCTION prevent_on_maintenance_when_rented()
RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'on_maintenance' AND EXISTS (
        SELECT 1
        FROM rent_sessions
        WHERE rent_sessions.vehicle_id = NEW.vehicle_id
          AND rent_sessions.end_time IS NULL
    ) THEN
        RAISE EXCEPTION
            'Автомобиль % находится в аренде, перевод в on_maintenance запрещён',
            NEW.vehicle_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_FN_PREVENT_COMMAND_STATUS_ROLLBACK = """
CREATE OR REPLACE FUNCTION prevent_command_status_rollback()
RETURNS trigger AS $$
BEGIN
    IF OLD.status IN ('executed', 'failed') AND NEW.status = 'pending' THEN
        RAISE EXCEPTION
            'Команда % уже завершена, возврат в pending запрещён',
            OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_FN_PREVENT_API_KEY_UNREVOKE = """
CREATE OR REPLACE FUNCTION prevent_api_key_unrevoke()
RETURNS trigger AS $$
BEGIN
    IF OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS NULL THEN
        RAISE EXCEPTION
            'API-ключ % уже отозван, отзыв нельзя отменить',
            OLD.id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_FN_PREVENT_MILEAGE_DECREASE = """
CREATE OR REPLACE FUNCTION prevent_mileage_decrease()
RETURNS trigger AS $$
BEGIN
    IF NEW.mileage < OLD.mileage THEN
        RAISE EXCEPTION
            'Пробег автомобиля % не может уменьшаться',
            OLD.vehicle_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

_FN_CHECK_STATE_ENERGY_CONSISTENCY = """
CREATE OR REPLACE FUNCTION check_vehicle_state_energy_consistency()
RETURNS trigger AS $$
DECLARE
    v_energy_type text;
BEGIN
    SELECT m.energy_type::text INTO v_energy_type
    FROM vehicles AS v
    JOIN models AS m ON m.id = v.model_id
    WHERE v.id = NEW.vehicle_id;

    IF v_energy_type = 'electric' AND NEW.fuel_level IS NOT NULL THEN
        RAISE EXCEPTION
            'Электромобиль %: fuel_level должен быть NULL',
            NEW.vehicle_id;
    ELSIF v_energy_type = 'fuel' AND NEW.battery_level IS NOT NULL THEN
        RAISE EXCEPTION
            'Автомобиль % с ДВС: battery_level должен быть NULL',
            NEW.vehicle_id;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

# --- EXCLUDE-constraint (непересечение интервалов) -------------------------

_EXCL_STATUS_NO_OVERLAP = """
ALTER TABLE vehicle_status_history
ADD CONSTRAINT excl_vehicle_status_history_no_overlap
EXCLUDE USING gist (
    vehicle_id WITH =,
    tstzrange(active_from, COALESCE(active_to, 'infinity'::timestamptz), '[)') WITH &&
)
"""

_EXCL_RENT_NO_OVERLAP = """
ALTER TABLE rent_sessions
ADD CONSTRAINT excl_rent_sessions_no_overlap
EXCLUDE USING gist (
    vehicle_id WITH =,
    tstzrange(start_time, COALESCE(end_time, 'infinity'::timestamptz), '[)') WITH &&
)
"""


def upgrade() -> None:
    """Создать таблицы, enum-типы и ограничения целостности."""
    bind = op.get_bind()

    # Требуется для EXCLUDE-constraint по непересечению интервалов.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    # Требуется для колонок location типа geography(Point,4326).
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    metadata.create_all(bind=bind)

    # Общая последовательность id для sensor_keys/maintenance_keys.
    op.execute("CREATE SEQUENCE IF NOT EXISTS api_key_id_seq")

    # Частичные UNIQUE-индексы.
    op.execute(
        "CREATE UNIQUE INDEX uq_rent_sessions_active_user"
        " ON rent_sessions (user_id) WHERE end_time IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_rent_sessions_active_vehicle"
        " ON rent_sessions (vehicle_id) WHERE end_time IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_rates_name_active"
        " ON rates (name) WHERE active_to IS NULL"
    )

    # Непересечение интервалов (статусы ТС и аренды).
    op.execute(_EXCL_STATUS_NO_OVERLAP)
    op.execute(_EXCL_RENT_NO_OVERLAP)

    # Триггеры.
    op.execute(_FN_PREVENT_ON_MAINTENANCE_WHEN_RENTED)
    op.execute(
        "CREATE TRIGGER trg_prevent_on_maintenance_when_rented"
        " BEFORE INSERT OR UPDATE OF status ON vehicle_status_history"
        " FOR EACH ROW EXECUTE FUNCTION prevent_on_maintenance_when_rented()"
    )

    op.execute(_FN_PREVENT_COMMAND_STATUS_ROLLBACK)
    op.execute(
        "CREATE TRIGGER trg_prevent_command_status_rollback"
        " BEFORE UPDATE OF status ON vehicle_commands"
        " FOR EACH ROW EXECUTE FUNCTION prevent_command_status_rollback()"
    )

    op.execute(_FN_PREVENT_API_KEY_UNREVOKE)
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

    op.execute(_FN_PREVENT_MILEAGE_DECREASE)
    op.execute(
        "CREATE TRIGGER trg_prevent_mileage_decrease"
        " BEFORE UPDATE OF mileage ON vehicle_states"
        " FOR EACH ROW EXECUTE FUNCTION prevent_mileage_decrease()"
    )

    op.execute(_FN_CHECK_STATE_ENERGY_CONSISTENCY)
    op.execute(
        "CREATE TRIGGER trg_check_state_energy_consistency"
        " BEFORE INSERT OR UPDATE OF fuel_level, battery_level ON vehicle_states"
        " FOR EACH ROW EXECUTE FUNCTION check_vehicle_state_energy_consistency()"
    )


def downgrade() -> None:
    """Удалить ограничения целостности, таблицы и enum-типы."""
    bind = op.get_bind()

    # Триггеры, EXCLUDE-constraint и частичные индексы удаляются вместе
    # с таблицами (DROP TABLE), поэтому сносим только функции и расширение.
    metadata.drop_all(bind=bind)
    op.execute("DROP FUNCTION IF EXISTS prevent_on_maintenance_when_rented()")
    op.execute("DROP FUNCTION IF EXISTS prevent_command_status_rollback()")
    op.execute("DROP FUNCTION IF EXISTS prevent_api_key_unrevoke()")
    op.execute("DROP FUNCTION IF EXISTS prevent_mileage_decrease()")
    op.execute("DROP FUNCTION IF EXISTS check_vehicle_state_energy_consistency()")
    op.execute("DROP EXTENSION IF EXISTS postgis")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
