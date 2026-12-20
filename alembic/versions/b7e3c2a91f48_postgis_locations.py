"""Хранить локации автомобилей и парковок в PostGIS geography.

Координаты `latitude`/`longitude` в `vehicle_states` и `parking_lots`
заменяются одной колонкой `location geography(Point,4326)`.

Revision ID: b7e3c2a91f48
Revises: d7e9f1a3c5b2
"""

import sqlalchemy as sa
from alembic import op

revision: str = "b7e3c2a91f48"
down_revision: str | None = "d7e9f1a3c5b2"
branch_labels: str | None = None
depends_on: str | None = None

_TABLES = ("vehicle_states", "parking_lots")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    inspector = sa.inspect(op.get_bind())
    for table in _TABLES:
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "location" not in columns:
            op.execute(
                f"ALTER TABLE {table}"
                " ADD COLUMN location geography(Point,4326)"
            )
        if {"latitude", "longitude"} <= columns:
            # ST_MakePoint принимает (longitude, latitude).
            op.execute(
                f"UPDATE {table} SET location ="
                " ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography"
                " WHERE location IS NULL"
            )
            op.execute(
                f"ALTER TABLE {table} ALTER COLUMN location SET NOT NULL"
            )
            # CHECK-ограничения на latitude/longitude уходят вместе с колонками.
            op.execute(f"ALTER TABLE {table} DROP COLUMN latitude")
            op.execute(f"ALTER TABLE {table} DROP COLUMN longitude")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in _TABLES:
        columns = {column["name"] for column in inspector.get_columns(table)}
        if "location" not in columns:
            continue
        if not {"latitude", "longitude"} <= columns:
            op.execute(
                f"ALTER TABLE {table} ADD COLUMN latitude DOUBLE PRECISION"
            )
            op.execute(
                f"ALTER TABLE {table} ADD COLUMN longitude DOUBLE PRECISION"
            )
            op.execute(
                f"UPDATE {table} SET"
                " latitude = ST_Y(location::geometry),"
                " longitude = ST_X(location::geometry)"
                " WHERE location IS NOT NULL"
            )
            op.execute(
                f"ALTER TABLE {table} ALTER COLUMN latitude SET NOT NULL"
            )
            op.execute(
                f"ALTER TABLE {table} ALTER COLUMN longitude SET NOT NULL"
            )
            op.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_latitude_range"
                " CHECK (latitude >= -90 AND latitude <= 90)"
            )
            op.execute(
                f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_longitude_range"
                " CHECK (longitude >= -180 AND longitude <= 180)"
            )
        op.execute(f"ALTER TABLE {table} DROP COLUMN location")
