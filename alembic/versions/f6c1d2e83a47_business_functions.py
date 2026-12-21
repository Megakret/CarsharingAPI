"""Бизнес-функции БД: расчёт стоимости аренды и поиск доступных авто в bbox.

Revision ID: f6c1d2e83a47
Revises: e5b9c3d71a42
"""

from alembic import op

revision: str = "f6c1d2e83a47"
down_revision: str | None = "e5b9c3d71a42"
branch_labels: str | None = None
depends_on: str | None = None

_FN_CALCULATE_RENT_COST = """
CREATE OR REPLACE FUNCTION calculate_rent_cost(p_rent_id BIGINT)
RETURNS NUMERIC
LANGUAGE sql
STABLE
AS $$
    SELECT ROUND(
        r.default_price
        + rt.cost_per_unit
          * EXTRACT(EPOCH FROM (COALESCE(r.end_time, statement_timestamp()) - r.start_time))
          / CASE WHEN rt.billing_unit = 'minute' THEN 60 ELSE 3600 END,
        2
    )
    FROM rent_sessions r
    JOIN rates rt ON rt.id = r.rate_id
    WHERE r.id = p_rent_id;
$$;
"""

_FN_FIND_AVAILABLE_CARS_IN_BBOX = """
CREATE OR REPLACE FUNCTION find_available_cars_in_bbox(
    p_min_latitude DOUBLE PRECISION,
    p_min_longitude DOUBLE PRECISION,
    p_max_latitude DOUBLE PRECISION,
    p_max_longitude DOUBLE PRECISION,
    p_model_name TEXT DEFAULT NULL
)
RETURNS TABLE (
    car_id INTEGER,
    brand TEXT,
    model_name TEXT,
    start_cost NUMERIC,
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    distance_m DOUBLE PRECISION
)
LANGUAGE sql
STABLE
AS $$
    SELECT
        v.id::integer,
        m.brand::text,
        m.name::text,
        m.base_price::numeric,
        ST_Y(s.location::geometry),
        ST_X(s.location::geometry),
        ST_Distance(
            s.location,
            ST_SetSRID(
                ST_MakePoint(
                    (p_min_longitude + p_max_longitude) / 2.0,
                    (p_min_latitude + p_max_latitude) / 2.0
                ),
                4326
            )::geography
        )
    FROM vehicles v
    JOIN models m ON m.id = v.model_id
    JOIN vehicle_states s ON s.vehicle_id = v.id
    WHERE v.deleted_at IS NULL
      AND ST_Intersects(
          s.location,
          ST_MakeEnvelope(
              p_min_longitude,
              p_min_latitude,
              p_max_longitude,
              p_max_latitude,
              4326
          )::geography
      )
      AND (p_model_name IS NULL OR m.name ILIKE '%' || p_model_name || '%')
      AND EXISTS (
          SELECT 1
          FROM vehicle_status_history h
          WHERE h.vehicle_id = v.id
            AND h.status = 'available'
            AND h.active_to IS NULL
            AND h.active_from <= statement_timestamp()
      )
      AND NOT EXISTS (
          SELECT 1
          FROM rent_sessions r
          WHERE r.vehicle_id = v.id
            AND r.end_time IS NULL
      )
    ORDER BY 7, v.id;
$$;
"""


def upgrade() -> None:
    op.execute(_FN_CALCULATE_RENT_COST)
    op.execute(_FN_FIND_AVAILABLE_CARS_IN_BBOX)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS find_available_cars_in_bbox("
               "DOUBLE PRECISION, DOUBLE PRECISION, DOUBLE PRECISION,"
               " DOUBLE PRECISION, TEXT)")
    op.execute("DROP FUNCTION IF EXISTS calculate_rent_cost(BIGINT)")
