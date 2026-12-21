"""Типизированный аудит изменений vehicles и parking_lots.

Отдельные audit-таблицы с предметными полями old_*/new_*, типом операции,
временем и автором изменения. Без FK: запись аудита живёт после удаления объекта.

Revision ID: e5b9c3d71a42
Revises: a1d5c7e9f2b3
"""

import sqlalchemy as sa
from alembic import op

revision: str = "e5b9c3d71a42"
down_revision: str | None = "a1d5c7e9f2b3"
branch_labels: str | None = None
depends_on: str | None = None

_CREATE_VEHICLE_AUDIT = """
CREATE TABLE IF NOT EXISTS vehicle_audit (
    id BIGSERIAL NOT NULL,
    vehicle_id INTEGER NOT NULL,
    op VARCHAR(10) NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by TEXT NOT NULL DEFAULT CURRENT_USER,
    old_registration_number VARCHAR(9),
    new_registration_number VARCHAR(9),
    old_model_id INTEGER,
    new_model_id INTEGER,
    old_require_repair BOOLEAN,
    new_require_repair BOOLEAN,
    old_deleted_at TIMESTAMPTZ,
    new_deleted_at TIMESTAMPTZ,
    CONSTRAINT pk_vehicle_audit PRIMARY KEY (id),
    CONSTRAINT ck_vehicle_audit_op_valid
        CHECK (op IN ('INSERT', 'UPDATE', 'DELETE'))
)
"""

_CREATE_PARKING_AUDIT = """
CREATE TABLE IF NOT EXISTS parking_audit (
    id BIGSERIAL NOT NULL,
    parking_id BIGINT NOT NULL,
    op VARCHAR(10) NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by TEXT NOT NULL DEFAULT CURRENT_USER,
    old_name VARCHAR(255),
    new_name VARCHAR(255),
    old_address TEXT,
    new_address TEXT,
    old_boundary geography(Polygon,4326),
    new_boundary geography(Polygon,4326),
    CONSTRAINT pk_parking_audit PRIMARY KEY (id),
    CONSTRAINT ck_parking_audit_op_valid
        CHECK (op IN ('INSERT', 'UPDATE', 'DELETE'))
)
"""

_FN_AUDIT_VEHICLE_CHANGE = """
CREATE OR REPLACE FUNCTION audit_vehicle_change()
RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO vehicle_audit (
            vehicle_id, op,
            new_registration_number, new_model_id,
            new_require_repair, new_deleted_at
        ) VALUES (
            NEW.id, 'INSERT',
            NEW.registration_number, NEW.model_id,
            NEW.require_repair, NEW.deleted_at
        );
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO vehicle_audit (
            vehicle_id, op,
            old_registration_number, new_registration_number,
            old_model_id, new_model_id,
            old_require_repair, new_require_repair,
            old_deleted_at, new_deleted_at
        ) VALUES (
            NEW.id, 'UPDATE',
            OLD.registration_number, NEW.registration_number,
            OLD.model_id, NEW.model_id,
            OLD.require_repair, NEW.require_repair,
            OLD.deleted_at, NEW.deleted_at
        );
        RETURN NEW;
    ELSE
        INSERT INTO vehicle_audit (
            vehicle_id, op,
            old_registration_number, old_model_id,
            old_require_repair, old_deleted_at
        ) VALUES (
            OLD.id, 'DELETE',
            OLD.registration_number, OLD.model_id,
            OLD.require_repair, OLD.deleted_at
        );
        RETURN OLD;
    END IF;
END;
$$ LANGUAGE plpgsql;
"""

_FN_AUDIT_PARKING_CHANGE = """
CREATE OR REPLACE FUNCTION audit_parking_change()
RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO parking_audit (
            parking_id, op, new_name, new_address, new_boundary
        ) VALUES (
            NEW.id, 'INSERT', NEW.name, NEW.address, NEW.boundary
        );
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO parking_audit (
            parking_id, op,
            old_name, new_name,
            old_address, new_address,
            old_boundary, new_boundary
        ) VALUES (
            NEW.id, 'UPDATE',
            OLD.name, NEW.name,
            OLD.address, NEW.address,
            OLD.boundary, NEW.boundary
        );
        RETURN NEW;
    ELSE
        INSERT INTO parking_audit (
            parking_id, op, old_name, old_address, old_boundary
        ) VALUES (
            OLD.id, 'DELETE', OLD.name, OLD.address, OLD.boundary
        );
        RETURN OLD;
    END IF;
END;
$$ LANGUAGE plpgsql;
"""


def _create_triggers() -> None:
    # UPDATE-триггер имеет WHEN: no-op обновление не порождает запись аудита.
    statements = (
        "DROP TRIGGER IF EXISTS trg_audit_vehicles_insert ON vehicles",
        "DROP TRIGGER IF EXISTS trg_audit_vehicles_update ON vehicles",
        "DROP TRIGGER IF EXISTS trg_audit_vehicles_delete ON vehicles",
        "CREATE TRIGGER trg_audit_vehicles_insert"
        " AFTER INSERT ON vehicles"
        " FOR EACH ROW EXECUTE FUNCTION audit_vehicle_change()",
        "CREATE TRIGGER trg_audit_vehicles_update"
        " AFTER UPDATE ON vehicles"
        " FOR EACH ROW"
        " WHEN ("
        " OLD.registration_number IS DISTINCT FROM NEW.registration_number"
        " OR OLD.model_id IS DISTINCT FROM NEW.model_id"
        " OR OLD.require_repair IS DISTINCT FROM NEW.require_repair"
        " OR OLD.deleted_at IS DISTINCT FROM NEW.deleted_at"
        " )"
        " EXECUTE FUNCTION audit_vehicle_change()",
        "CREATE TRIGGER trg_audit_vehicles_delete"
        " AFTER DELETE ON vehicles"
        " FOR EACH ROW EXECUTE FUNCTION audit_vehicle_change()",
        "DROP TRIGGER IF EXISTS trg_audit_parkings_insert ON parking_lots",
        "DROP TRIGGER IF EXISTS trg_audit_parkings_update ON parking_lots",
        "DROP TRIGGER IF EXISTS trg_audit_parkings_delete ON parking_lots",
        "CREATE TRIGGER trg_audit_parkings_insert"
        " AFTER INSERT ON parking_lots"
        " FOR EACH ROW EXECUTE FUNCTION audit_parking_change()",
        "CREATE TRIGGER trg_audit_parkings_update"
        " AFTER UPDATE ON parking_lots"
        " FOR EACH ROW"
        " WHEN ("
        " OLD.name IS DISTINCT FROM NEW.name"
        " OR OLD.address IS DISTINCT FROM NEW.address"
        " OR OLD.boundary::geometry IS DISTINCT FROM NEW.boundary::geometry"
        " )"
        " EXECUTE FUNCTION audit_parking_change()",
        "CREATE TRIGGER trg_audit_parkings_delete"
        " AFTER DELETE ON parking_lots"
        " FOR EACH ROW EXECUTE FUNCTION audit_parking_change()",
    )
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "vehicle_audit" not in tables:
        op.execute(_CREATE_VEHICLE_AUDIT)
    if "parking_audit" not in tables:
        op.execute(_CREATE_PARKING_AUDIT)
    op.execute(_FN_AUDIT_VEHICLE_CHANGE)
    op.execute(_FN_AUDIT_PARKING_CHANGE)
    _create_triggers()


def downgrade() -> None:
    for table in ("vehicles", "parking_lots"):
        prefix = "trg_audit_vehicles" if table == "vehicles" else "trg_audit_parkings"
        for suffix in ("insert", "update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS {prefix}_{suffix} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS audit_vehicle_change()")
    op.execute("DROP FUNCTION IF EXISTS audit_parking_change()")
    op.execute("DROP TABLE IF EXISTS parking_audit")
    op.execute("DROP TABLE IF EXISTS vehicle_audit")
