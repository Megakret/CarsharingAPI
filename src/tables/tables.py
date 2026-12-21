"""Таблицы базы данных (SQLAlchemy Core).

Общий объект :data:`metadata` используется и в коде (select/insert/update/delete),
и в Alembic-миграциях. ORM-модели в проекте не используются — только Core-таблицы.

Значения enum-типов должны совпадать с перечислениями из `src.generated.schemas`
(они описывают один и тот же предмет области, но на разных слоях).
"""

import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    Sequence,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)

from src.tables.geo import POINT_GEOGRAPHY, POLYGON_GEOGRAPHY

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UserRole(str, enum.Enum):
    user = "user"
    admin = "admin"


class ApiKeyRole(str, enum.Enum):
    maintenance = "maintenance"
    sensor = "sensor"


class DocumentStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class BillingUnit(str, enum.Enum):
    hour = "hour"
    minute = "minute"


class CommandType(str, enum.Enum):
    unlock = "unlock"
    lock = "lock"


class CommandStatus(str, enum.Enum):
    pending = "pending"
    executed = "executed"
    failed = "failed"


class VehicleStatus(str, enum.Enum):
    available = "available"
    on_maintenance = "on_maintenance"


class EnergyType(str, enum.Enum):
    electric = "electric"
    fuel = "fuel"
    hybrid = "hybrid"


class FuelType(str, enum.Enum):
    petrol = "petrol"
    diesel = "diesel"
    gas = "gas"


def _enum_values(enum_class: type[enum.Enum]) -> list[str]:
    return [member.value for member in enum_class]


user_role = Enum(UserRole, name="user_role", values_callable=_enum_values)
document_status = Enum(
    DocumentStatus, name="document_status", values_callable=_enum_values
)
billing_unit = Enum(BillingUnit, name="billing_unit", values_callable=_enum_values)
command_type = Enum(CommandType, name="command_type", values_callable=_enum_values)
command_status = Enum(
    CommandStatus, name="command_status", values_callable=_enum_values
)
vehicle_status = Enum(
    VehicleStatus, name="vehicle_status", values_callable=_enum_values
)
energy_type = Enum(EnergyType, name="energy_type", values_callable=_enum_values)
fuel_type = Enum(FuelType, name="fuel_type", values_callable=_enum_values)


users = Table(
    "users",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("email", Text, nullable=False, unique=True),
    Column("offer_acceptance_date", DateTime(timezone=True), nullable=True),
    Column("password_hash", Text, nullable=False),
    Column("role", user_role, nullable=False, server_default="user"),
)

passports = Table(
    "passports",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("series", String(4), nullable=True),
    Column("number", String(6), nullable=True),
    Column("status", document_status, nullable=False, server_default="pending"),
    Column("confirmed_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "(status = 'pending' AND confirmed_at IS NULL)"
        " OR (status IN ('approved', 'rejected') AND confirmed_at IS NOT NULL)",
        name="confirmed_at_consistency",
    ),
    UniqueConstraint("series", "number", name="uq_passports_series_number"),
)

driver_licenses = Table(
    "driver_licenses",
    metadata,
    Column(
        "user_id",
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("series", String(4), nullable=True),
    Column("number", String(6), nullable=True),
    Column("status", document_status, nullable=False, server_default="pending"),
    Column("confirmed_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "(status = 'pending' AND confirmed_at IS NULL)"
        " OR (status IN ('approved', 'rejected') AND confirmed_at IS NOT NULL)",
        name="confirmed_at_consistency",
    ),
    UniqueConstraint("series", "number", name="uq_driver_licenses_series_number"),
)

technical_classes = Table(
    "technical_classes",
    metadata,
    Column("id", SmallInteger, primary_key=True),
    Column("code", String(10), nullable=False, unique=True),
    Column("name", String(100), nullable=False),
)

models = Table(
    "models",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "technical_class_id",
        SmallInteger,
        ForeignKey("technical_classes.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("brand", String(50), nullable=False),
    Column("body_type", String(50), nullable=False),
    Column("energy_type", energy_type, nullable=False),
    Column("fuel_type", fuel_type, nullable=True),
    Column("engine_power", SmallInteger, nullable=False),
    Column("engine_displacement", Integer, nullable=True),
    Column("transmission_type", String(25), nullable=False),
    Column("seat_count", SmallInteger, nullable=False),
    Column("base_price", Numeric(10, 2), nullable=False),
    Column("name", String(50), nullable=False),
    CheckConstraint("engine_power >= 0", name="engine_power_nonnegative"),
    CheckConstraint(
        "engine_displacement IS NULL OR engine_displacement > 0",
        name="engine_displacement_positive",
    ),
    CheckConstraint(
        "(energy_type = 'electric' AND fuel_type IS NULL"
        " AND engine_displacement IS NULL)"
        " OR (energy_type IN ('fuel', 'hybrid') AND fuel_type IS NOT NULL"
        " AND engine_displacement IS NOT NULL)",
        name="powertrain_consistency",
    ),
    CheckConstraint("seat_count > 0", name="seat_count_positive"),
    CheckConstraint("base_price >= 0", name="base_price_nonnegative"),
)

# Частичный UNIQUE по имени среди активных тарифов — в миграции
# alembic/versions/c4b1a9e2d7f3_init.py.
rates = Table(
    "rates",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(255), nullable=False),
    Column("billing_unit", billing_unit, nullable=False),
    Column("cost_per_unit", Numeric(10, 2), nullable=False),
    Column("active_from", DateTime(timezone=True), nullable=False),
    Column("active_to", DateTime(timezone=True), nullable=True),
    CheckConstraint("cost_per_unit >= 0", name="cost_per_unit_nonnegative"),
    CheckConstraint(
        "active_to IS NULL OR active_from IS NULL OR active_to >= active_from",
        name="active_period",
    ),
)

vehicles = Table(
    "vehicles",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("registration_number", String(9), nullable=False, unique=True),
    Column("require_repair", Boolean, nullable=False, server_default=false()),
    Column("deleted_at", DateTime(timezone=True), nullable=True),
    Column(
        "model_id",
        Integer,
        ForeignKey("models.id", ondelete="RESTRICT"),
        nullable=False,
    ),
)

vehicle_states = Table(
    "vehicle_states",
    metadata,
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    # Координаты автомобиля в PostGIS geography (WGS84).
    Column("location", POINT_GEOGRAPHY, nullable=False),
    Column("mileage", Integer, nullable=False),
    Column("fuel_level", SmallInteger, nullable=True),
    Column("battery_level", SmallInteger, nullable=True),
    CheckConstraint("mileage >= 0", name="mileage_nonnegative"),
    CheckConstraint(
        "fuel_level IS NULL OR (fuel_level >= 0 AND fuel_level <= 100)",
        name="fuel_level_range",
    ),
    CheckConstraint(
        "battery_level IS NULL OR (battery_level >= 0 AND battery_level <= 100)",
        name="battery_level_range",
    ),
)

vehicle_passports = Table(
    "vehicle_passports",
    metadata,
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("vin", String(17), nullable=False, unique=True),
    Column("series", String(4), nullable=False),
    Column("number", String(6), nullable=False),
    Column("issue_date", Date, nullable=False),
    Column("manufacture_year", SmallInteger, nullable=False),
    Column("color", Text, nullable=False),
    Column("technical_category", String(2), nullable=False),
    UniqueConstraint("series", "number", name="uq_vehicle_passports_series_number"),
)

# Частичные UNIQUE-индексы (одна активная аренда на пользователя/авто) и
# EXCLUDE-constraint по непересечению интервалов задаются в миграции
# alembic/versions/c4b1a9e2d7f3_init.py.
rent_sessions = Table(
    "rent_sessions",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("start_time", DateTime(timezone=True), nullable=False),
    Column("end_time", DateTime(timezone=True), nullable=True),
    Column("default_price", Numeric(10, 2), nullable=False),
    Column(
        "user_id",
        BigInteger,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "rate_id",
        Integer,
        ForeignKey("rates.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    CheckConstraint(
        "default_price >= 0",
        name="default_price_nonnegative",
    ),
    CheckConstraint(
        "end_time IS NULL OR end_time >= start_time",
        name="end_after_start",
    ),
)

parking_lots = Table(
    "parking_lots",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("name", String(255), nullable=False),
    Column("address", Text, nullable=True),
    # Координаты парковки в PostGIS geography (WGS84); центроид boundary.
    Column("location", POINT_GEOGRAPHY, nullable=False),
    # Границы парковки; NULL у старых парковок, которые не участвуют в проверке.
    Column("boundary", POLYGON_GEOGRAPHY, nullable=True),
)

api_key_id_seq = Sequence("api_key_id_seq", metadata=metadata)

sensor_keys = Table(
    "sensor_keys",
    metadata,
    Column("id", BigInteger, api_key_id_seq, primary_key=True),
    Column("key_hash", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False),
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="RESTRICT"),
        nullable=True,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=True),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "expires_at IS NULL OR expires_at >= created_at",
        name="expires_after_created",
    ),
    CheckConstraint(
        "revoked_at IS NULL OR revoked_at >= created_at",
        name="revoked_after_created",
    ),
    CheckConstraint(
        "revoked_at IS NULL OR expires_at IS NULL OR revoked_at <= expires_at",
        name="revoked_before_expires",
    ),
    CheckConstraint(
        "vehicle_id IS NOT NULL OR revoked_at IS NOT NULL",
        name="vehicle_or_revoked",
    ),
)

maintenance_keys = Table(
    "maintenance_keys",
    metadata,
    Column("id", BigInteger, api_key_id_seq, primary_key=True),
    Column("key_hash", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=True),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "expires_at IS NULL OR expires_at >= created_at",
        name="expires_after_created",
    ),
    CheckConstraint(
        "revoked_at IS NULL OR revoked_at >= created_at",
        name="revoked_after_created",
    ),
    CheckConstraint(
        "revoked_at IS NULL OR expires_at IS NULL OR revoked_at <= expires_at",
        name="revoked_before_expires",
    ),
)

vehicle_commands = Table(
    "vehicle_commands",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("type", command_type, nullable=False),
    Column("status", command_status, nullable=False, server_default="pending"),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=True),
    Column("acknowledged_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "expires_at IS NULL OR expires_at >= created_at",
        name="expires_after_created",
    ),
    CheckConstraint(
        "(status = 'pending' AND acknowledged_at IS NULL)"
        " OR (status IN ('executed', 'failed') AND acknowledged_at IS NOT NULL)",
        name="acknowledged_at_consistency",
    ),
)

# Дополнительные ограничения целостности (непересечение интервалов статуса и
# запрет перевода арендованного ТС в on_maintenance) задаются в миграции
# alembic/versions/c4b1a9e2d7f3_init.py — они требуют триггера и EXCLUDE-constraint,
# которые нельзя выразить декларативно в SQLAlchemy Core.
vehicle_status_history = Table(
    "vehicle_status_history",
    metadata,
    Column(
        "vehicle_id",
        Integer,
        ForeignKey("vehicles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("status", vehicle_status, nullable=False),
    Column("active_from", DateTime(timezone=True), primary_key=True, nullable=False),
    Column("active_to", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "active_to IS NULL OR active_to >= active_from",
        name="active_after_from",
    ),
)

# Типизированный аудит изменений vehicles и parking_lots (без FK: запись
# аудита сохраняется и после удаления объекта).
vehicle_audit = Table(
    "vehicle_audit",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("vehicle_id", Integer, nullable=False),
    Column("op", String(10), nullable=False),
    Column(
        "changed_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    Column("changed_by", Text, nullable=False, server_default=text("CURRENT_USER")),
    Column("old_registration_number", String(9), nullable=True),
    Column("new_registration_number", String(9), nullable=True),
    Column("old_model_id", Integer, nullable=True),
    Column("new_model_id", Integer, nullable=True),
    Column("old_require_repair", Boolean, nullable=True),
    Column("new_require_repair", Boolean, nullable=True),
    Column("old_deleted_at", DateTime(timezone=True), nullable=True),
    Column("new_deleted_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "op IN ('INSERT', 'UPDATE', 'DELETE')",
        name="op_valid",
    ),
)

parking_audit = Table(
    "parking_audit",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("parking_id", BigInteger, nullable=False),
    Column("op", String(10), nullable=False),
    Column(
        "changed_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    ),
    Column("changed_by", Text, nullable=False, server_default=text("CURRENT_USER")),
    Column("old_name", String(255), nullable=True),
    Column("new_name", String(255), nullable=True),
    Column("old_address", Text, nullable=True),
    Column("new_address", Text, nullable=True),
    Column("old_boundary", POLYGON_GEOGRAPHY, nullable=True),
    Column("new_boundary", POLYGON_GEOGRAPHY, nullable=True),
    CheckConstraint(
        "op IN ('INSERT', 'UPDATE', 'DELETE')",
        name="op_valid",
    ),
)

# Материализованное представление и прочие отчёты живут в отдельной metadata,
# чтобы alembic/env.py (target_metadata = metadata) не пытался создать их как
# обычные таблицы при create_all.
report_metadata = MetaData()

cars_requiring_maintenance_mv = Table(
    "cars_requiring_maintenance_mv",
    report_metadata,
    Column("id", Integer),
    Column("start_cost", Numeric(10, 2)),
    Column("brand", String(50)),
    Column("model_name", String(50)),
    Column("require_repair", Boolean),
    Column("reason", String(32)),
    Column("is_rented", Boolean),
)
