"""Аналитические представления и мат. представление машин на ТО.

Создаёт два VIEW (active_rents_view, vehicle_status_view), материализованное
представление cars_requiring_maintenance_mv и настраивает pg_cron для его
периодического обновления (два раза в сутки).

Revision ID: a1d5c7e9f2b3
Revises: c3f8d6b21a94
"""

from alembic import op

revision: str = "a1d5c7e9f2b3"
down_revision: str | None = "c3f8d6b21a94"
branch_labels: str | None = None
depends_on: str | None = None

# Пороги и интервал совпадают с src/maintenance/service.py
# (FUEL_THRESHOLD_LITRES=10, BATTERY_THRESHOLD_PERCENT=10, MAINTENANCE_INTERVAL=365д).
_MAINTENANCE_MV = """
CREATE MATERIALIZED VIEW cars_requiring_maintenance_mv AS
SELECT
    v.id,
    m.base_price AS start_cost,
    m.brand,
    m.name AS model_name,
    v.require_repair,
    CASE
        WHEN v.require_repair
             OR (
                COALESCE(
                    (SELECT MAX(h.active_to)
                       FROM vehicle_status_history h
                      WHERE h.vehicle_id = v.id
                        AND h.status = 'on_maintenance'
                        AND h.active_to IS NOT NULL
                        AND h.active_to <= statement_timestamp()),
                    (SELECT MIN(h2.active_from)
                       FROM vehicle_status_history h2
                      WHERE h2.vehicle_id = v.id)
                ) <= (statement_timestamp() - INTERVAL '365 days')
             )
        THEN 'maintenance'
        ELSE 'refuel'
    END AS reason,
    EXISTS (
        SELECT 1
        FROM rent_sessions r
        WHERE r.vehicle_id = v.id
          AND r.end_time IS NULL
    ) AS is_rented
FROM vehicles v
JOIN models m ON m.id = v.model_id
LEFT JOIN vehicle_states s ON s.vehicle_id = v.id
WHERE v.deleted_at IS NULL
  AND (
      v.require_repair
      OR COALESCE(
            (SELECT MAX(h.active_to)
               FROM vehicle_status_history h
              WHERE h.vehicle_id = v.id
                AND h.status = 'on_maintenance'
                AND h.active_to IS NOT NULL
                AND h.active_to <= statement_timestamp()),
            (SELECT MIN(h2.active_from)
               FROM vehicle_status_history h2
              WHERE h2.vehicle_id = v.id)
         ) <= (statement_timestamp() - INTERVAL '365 days')
      OR s.fuel_level <= 10
      OR s.battery_level <= 10
  )
"""

_ACTIVE_RENTS_VIEW = """
CREATE VIEW active_rents_view AS
SELECT
    r.id AS rent_id,
    r.vehicle_id,
    r.user_id,
    u.email,
    r.rate_id,
    rt.name AS rate_name,
    r.start_time,
    r.default_price
FROM rent_sessions r
JOIN users u ON u.id = r.user_id
JOIN rates rt ON rt.id = r.rate_id
WHERE r.end_time IS NULL
"""

_VEHICLE_STATUS_VIEW = """
CREATE VIEW vehicle_status_view AS
SELECT
    v.id AS vehicle_id,
    v.registration_number,
    m.brand,
    m.name AS model_name,
    COALESCE(h.status::text, 'unknown') AS status,
    s.mileage,
    s.fuel_level,
    s.battery_level,
    ST_Y(s.location::geometry) AS latitude,
    ST_X(s.location::geometry) AS longitude
FROM vehicles v
JOIN models m ON m.id = v.model_id
LEFT JOIN vehicle_states s ON s.vehicle_id = v.id
LEFT JOIN LATERAL (
    SELECT h2.status
    FROM vehicle_status_history h2
    WHERE h2.vehicle_id = v.id
      AND h2.active_to IS NULL
      AND h2.active_from <= statement_timestamp()
    ORDER BY h2.active_from DESC
    LIMIT 1
) h ON true
WHERE v.deleted_at IS NULL
"""

_REFRESH_JOB = "refresh-cars-maintenance-mv"
_REFRESH_SCHEDULE = "0 */12 * * *"  # дважды в сутки: 00:00 и 12:00


def upgrade() -> None:
    op.execute(_MAINTENANCE_MV)
    # UNIQUE нужен для REFRESH MATERIALIZED VIEW CONCURRENTLY.
    op.execute(
        "CREATE UNIQUE INDEX uq_cars_requiring_maintenance_mv_id"
        " ON cars_requiring_maintenance_mv (id)"
    )
    op.execute(_ACTIVE_RENTS_VIEW)
    op.execute(_VEHICLE_STATUS_VIEW)

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_cron")
    op.execute(
        f"SELECT cron.schedule('{_REFRESH_JOB}', '{_REFRESH_SCHEDULE}',"
        " $$REFRESH MATERIALIZED VIEW CONCURRENTLY"
        " cars_requiring_maintenance_mv$$)"
    )


def downgrade() -> None:
    op.execute(f"SELECT cron.unschedule('{_REFRESH_JOB}')")
    op.execute("DROP VIEW IF EXISTS vehicle_status_view")
    op.execute("DROP VIEW IF EXISTS active_rents_view")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS cars_requiring_maintenance_mv")
    op.execute("DROP EXTENSION IF EXISTS pg_cron")
