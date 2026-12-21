"""Загрузка масштабируемого набора данных для исследования производительности.

Скрипт полностью пересоздаёт операционное наполнение БД (TRUNCATE + загрузка)
и создаёт более 200 000 записей в основных таблицах. Набор детерминирован
(random seed) и предназначен для EXPLAIN (ANALYZE, BUFFERS) и оптимизации
запросов, а не для демонстрации через UI.

Данные загружаются через COPY ... FROM STDIN, чтобы 230k+ строк не гонялись
отдельными INSERT-запросами; ограничения и триггеры PostgreSQL при этом
продолжают работать.

Что создаётся:
    technical_classes          10
    models                     60
    rates                      10
    users                  20 000
    passports              20 000
    driver_licenses        20 000
    vehicles                5 000
    vehicle_states          5 000
    vehicle_passports       5 000
    vehicle_status_history ~15 000
    rent_sessions          ~85 000 (включая активные аренды)
    parking_lots              300
    sensor_keys             5 000
    maintenance_keys           20
    vehicle_commands       50 000

Запуск из корня проекта:
    uv run python scripts/load_100k.py
"""

import sys
from pathlib import Path

# При запуске скрипта напрямую (python scripts/load_100k.py) корень проекта
# не попадает в sys.path, поэтому добавляем его вручную для импорта src.*.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import asyncio
import hashlib
import logging
import random
import time
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from src.config.config import SETTINGS

logger = logging.getLogger(__name__)

Row = dict[str, Any]

RNG_SEED = 42

USERS_COUNT = 20_000
MODELS_COUNT = 60
VEHICLES_COUNT = 5_000
PARKINGS_COUNT = 300
COMMANDS_PER_VEHICLE = 10
ACTIVE_RENTS_COUNT = 150
ACTIVE_RATE_IDS = (1, 2, 3, 4, 7, 8, 9)

# Город, широта, долгота, доля автомобилей/парковок в городе.
CITIES = (
    (55.751244, 37.618423, 0.62),  # Москва
    (59.934280, 30.335099, 0.14),  # Санкт-Петербург
    (55.796127, 49.106405, 0.10),  # Казань
    (56.838011, 60.597474, 0.07),  # Екатеринбург
    (55.030204, 82.920430, 0.07),  # Новосибирск
)

BRANDS = (
    "Lada",
    "Kia",
    "Hyundai",
    "Volkswagen",
    "Skoda",
    "Toyota",
    "BMW",
    "Mercedes-Benz",
    "Audi",
    "Renault",
    "Nissan",
    "Mazda",
    "Tesla",
    "Haval",
    "Geely",
    "Chery",
)
BODY_TYPES = ("седан", "хэтчбек", "универсал", "кроссовер", "внедорожник", "лифтбек")
TRANSMISSIONS = ("механическая", "автоматическая", "роботизированная")
COLORS = ("белый", "чёрный", "серый", "серебристый", "синий", "красный")
TECHNICAL_CATEGORIES = ("B", "C", "D", "M")

TRUNCATE_SQL = """
TRUNCATE TABLE
    vehicle_status_history,
    vehicle_commands,
    sensor_keys,
    maintenance_keys,
    parking_lots,
    rent_sessions,
    vehicle_passports,
    vehicle_states,
    vehicles,
    rates,
    models,
    technical_classes,
    driver_licenses,
    passports,
    users,
    vehicle_audit,
    parking_audit
RESTART IDENTITY CASCADE
"""

RESET_SEQUENCES_SQL = (
    (
        "SELECT setval(pg_get_serial_sequence('technical_classes', 'id'),"
        " (SELECT max(id) FROM technical_classes))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('models', 'id'),"
        " (SELECT max(id) FROM models))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('rates', 'id'),"
        " (SELECT max(id) FROM rates))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('users', 'id'),"
        " (SELECT max(id) FROM users))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('vehicles', 'id'),"
        " (SELECT max(id) FROM vehicles))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('rent_sessions', 'id'),"
        " (SELECT max(id) FROM rent_sessions))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('parking_lots', 'id'),"
        " (SELECT max(id) FROM parking_lots))"
    ),
    (
        "SELECT setval('api_key_id_seq', GREATEST("
        " (SELECT COALESCE(max(id), 0) FROM sensor_keys),"
        " (SELECT COALESCE(max(id), 0) FROM maintenance_keys)))"
    ),
    (
        "SELECT setval(pg_get_serial_sequence('vehicle_commands', 'id'),"
        " (SELECT max(id) FROM vehicle_commands))"
    ),
)


def _pick_city(rng: random.Random) -> tuple[float, float]:
    value = rng.random()
    threshold = 0.0
    for latitude, longitude, weight in CITIES:
        threshold += weight
        if value <= threshold:
            return latitude, longitude
    return CITIES[-1][0], CITIES[-1][1]


def _polygon_wkt(
    latitude: float,
    longitude: float,
    half_latitude: float,
    half_longitude: float,
) -> str:
    min_lat = latitude - half_latitude
    max_lat = latitude + half_latitude
    min_lon = longitude - half_longitude
    max_lon = longitude + half_longitude
    return (
        f"POLYGON(({min_lon:.6f} {min_lat:.6f}, {max_lon:.6f} {min_lat:.6f},"
        f" {max_lon:.6f} {max_lat:.6f}, {min_lon:.6f} {max_lat:.6f},"
        f" {min_lon:.6f} {min_lat:.6f}))"
    )


def _point_ewkt(latitude: float, longitude: float) -> str:
    return f"SRID=4326;POINT({longitude:.6f} {latitude:.6f})"


def _build_parkings(rng: random.Random) -> list[Row]:
    parkings: list[Row] = []
    for parking_id in range(1, PARKINGS_COUNT + 1):
        base_lat, base_lon = _pick_city(rng)
        latitude = base_lat + rng.uniform(-0.12, 0.12)
        longitude = base_lon + rng.uniform(-0.18, 0.18)
        half_latitude = rng.uniform(0.0004, 0.0012)
        half_longitude = rng.uniform(0.0006, 0.0018)
        boundary = (
            None
            if parking_id % 20 == 0
            else "SRID=4326;"
            + _polygon_wkt(latitude, longitude, half_latitude, half_longitude)
        )
        parkings.append(
            {
                "id": parking_id,
                "name": f"Perf парковка №{parking_id}",
                "address": f"ул. Тестовая, д. {parking_id}",
                "location": _point_ewkt(latitude, longitude),
                "latitude": latitude,
                "longitude": longitude,
                "half_latitude": half_latitude,
                "half_longitude": half_longitude,
                "boundary": boundary,
            }
        )
    return parkings


def _build_models(rng: random.Random) -> list[Row]:
    models: list[Row] = []
    for model_id in range(1, MODELS_COUNT + 1):
        bucket = model_id % 20
        if bucket < 12:
            energy_type = "fuel"
        elif bucket < 17:
            energy_type = "electric"
        else:
            energy_type = "hybrid"

        if energy_type == "electric":
            fuel_type = None
            displacement = None
        else:
            fuel_type = rng.choice(("petrol", "diesel", "gas"))
            displacement = rng.randrange(1000, 3200, 100)

        models.append(
            {
                "id": model_id,
                "technical_class_id": rng.randint(1, 10),
                "brand": rng.choice(BRANDS),
                "body_type": rng.choice(BODY_TYPES),
                "energy_type": energy_type,
                "fuel_type": fuel_type,
                "engine_power": rng.randint(70, 300),
                "engine_displacement": displacement,
                "transmission_type": rng.choice(TRANSMISSIONS),
                "seat_count": rng.choice((4, 5, 5, 5, 7)),
                "base_price": Decimal(rng.randint(50, 200)),
                "name": f"Model-{model_id:02d}",
            }
        )
    return models


def _build_rates() -> list[Row]:
    active_from = datetime(2024, 1, 1, tzinfo=timezone.utc)
    return [
        {
            "id": 1,
            "name": "Поминутный",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("15.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 2,
            "name": "Почасовой",
            "billing_unit": "hour",
            "cost_per_unit": Decimal("700.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 3,
            "name": "Суточный",
            "billing_unit": "hour",
            "cost_per_unit": Decimal("1500.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 4,
            "name": "Бизнес",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("25.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 5,
            "name": "Эконом",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("10.00"),
            "active_from": active_from,
            "active_to": datetime(2024, 5, 31, 20, 59, 59, tzinfo=timezone.utc),
        },
        {
            "id": 6,
            "name": "Пилотный",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("5.00"),
            "active_from": datetime(2023, 1, 1, tzinfo=timezone.utc),
            "active_to": datetime(2023, 12, 31, 20, 59, 59, tzinfo=timezone.utc),
        },
        {
            "id": 7,
            "name": "Ночной",
            "billing_unit": "hour",
            "cost_per_unit": Decimal("500.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 8,
            "name": "Выходной",
            "billing_unit": "hour",
            "cost_per_unit": Decimal("800.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 9,
            "name": "Премиум",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("35.00"),
            "active_from": active_from,
            "active_to": None,
        },
        {
            "id": 10,
            "name": "Тестовый",
            "billing_unit": "minute",
            "cost_per_unit": Decimal("1.00"),
            "active_from": datetime(2023, 6, 1, tzinfo=timezone.utc),
            "active_to": datetime(2023, 11, 30, 20, 59, 59, tzinfo=timezone.utc),
        },
    ]


def _build_vehicles(
    rng: random.Random,
    models: list[Row],
    parkings: list[Row],
    now: datetime,
) -> list[Row]:
    usable_parkings = [p for p in parkings if p["boundary"] is not None]
    vehicles: list[Row] = []
    for vehicle_id in range(1, VEHICLES_COUNT + 1):
        model = models[rng.randrange(MODELS_COUNT)]
        if vehicle_id % 4 == 0 and vehicle_id % 2 == 0:
            # ~12.5% автомобилей стоят на парковке.
            parking = usable_parkings[rng.randrange(len(usable_parkings))]
            latitude = float(parking["latitude"]) + rng.uniform(
                -0.7, 0.7
            ) * float(parking["half_latitude"])
            longitude = float(parking["longitude"]) + rng.uniform(
                -0.7, 0.7
            ) * float(parking["half_longitude"])
        else:
            base_lat, base_lon = _pick_city(rng)
            latitude = base_lat + rng.uniform(-0.12, 0.12)
            longitude = base_lon + rng.uniform(-0.18, 0.18)

        deleted_at = (
            now - timedelta(days=rng.uniform(1, 180))
            if vehicle_id % 40 == 0
            else None
        )
        vehicles.append(
            {
                "id": vehicle_id,
                "registration_number": f"P{vehicle_id:08d}",
                "require_repair": vehicle_id % 25 == 0,
                "deleted_at": deleted_at,
                "model_id": int(model["id"]),
                "energy_type": model["energy_type"],
                "base_price": model["base_price"],
                "on_maintenance_now": vehicle_id % 100 == 0,
                "latitude": latitude,
                "longitude": longitude,
            }
        )
    return vehicles


async def _copy_rows(
    conn: psycopg.AsyncConnection[Any],
    table: str,
    columns: tuple[str, ...],
    rows: Iterable[Row],
) -> int:
    """Загрузить строки через COPY ... FROM STDIN (текстовый формат)."""
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table),
        sql.SQL(", ").join(sql.Identifier(column) for column in columns),
    )
    started = time.monotonic()
    total = 0
    async with conn.cursor() as cursor, cursor.copy(statement) as copy:
        for row in rows:
            await copy.write_row(tuple(row[column] for column in columns))
            total += 1
    logger.info(
        "  %-24s %7d строк  %.2f с",
        table,
        total,
        time.monotonic() - started,
    )
    return total


def _iter_users(rng: random.Random, now: datetime) -> Iterator[Row]:
    for user_id in range(1, USERS_COUNT + 1):
        yield {
            "id": user_id,
            "email": f"perf-user-{user_id}@example.com",
            "offer_acceptance_date": now - timedelta(days=rng.uniform(0, 500)),
            "password_hash": f"perf-hash-{user_id}",
            "role": "admin" if user_id == 1 else "user",
        }


def _iter_documents(now: datetime) -> Iterator[Row]:
    for user_id in range(1, USERS_COUNT + 1):
        bucket = user_id % 20
        if bucket < 17:
            status = "approved"
        elif bucket < 19:
            status = "pending"
        else:
            status = "rejected"
        confirmed_at = (
            None
            if status == "pending"
            else now - timedelta(days=1 + user_id % 60)
        )
        yield {
            "user_id": user_id,
            "series": f"{user_id % 10000:04d}",
            "number": f"{user_id:06d}",
            "status": status,
            "confirmed_at": confirmed_at,
        }


def _iter_vehicle_states(rng: random.Random, vehicles: list[Row]) -> Iterator[Row]:
    for vehicle in vehicles:
        energy_type = vehicle["energy_type"]
        low = int(vehicle["id"]) % 20 == 0
        if energy_type == "electric":
            fuel_level = None
            battery_level = rng.randint(0, 10) if low else rng.randint(20, 100)
        elif energy_type == "fuel":
            battery_level = None
            fuel_level = rng.randint(0, 10) if low else rng.randint(15, 100)
        else:
            battery_level = rng.randint(20, 100)
            fuel_level = rng.randint(0, 10) if low else rng.randint(15, 100)
        yield {
            "vehicle_id": int(vehicle["id"]),
            "location": _point_ewkt(
                float(vehicle["latitude"]), float(vehicle["longitude"])
            ),
            "mileage": rng.randrange(5_000, 250_000),
            "fuel_level": fuel_level,
            "battery_level": battery_level,
        }


def _iter_vehicle_passports(vehicles: list[Row]) -> Iterator[Row]:
    for vehicle in vehicles:
        vehicle_id = int(vehicle["id"])
        manufacture_year = 2015 + vehicle_id % 11
        yield {
            "vehicle_id": vehicle_id,
            "vin": f"PERF{vehicle_id:013d}",
            "series": f"{vehicle_id % 10000:04d}",
            "number": f"{vehicle_id:06d}",
            "issue_date": date(
                manufacture_year, 1 + vehicle_id % 12, 1 + vehicle_id % 28
            ),
            "manufacture_year": manufacture_year,
            "color": COLORS[vehicle_id % len(COLORS)],
            "technical_category": TECHNICAL_CATEGORIES[
                vehicle_id % len(TECHNICAL_CATEGORIES)
            ],
        }


def _iter_status_history(
    rng: random.Random, vehicles: list[Row], now: datetime
) -> Iterator[Row]:
    for vehicle in vehicles:
        vehicle_id = int(vehicle["id"])
        if vehicle["on_maintenance_now"]:
            maintenance_start = now - timedelta(days=rng.uniform(1, 5))
            initial_start = maintenance_start - timedelta(days=rng.uniform(120, 400))
            yield {
                "vehicle_id": vehicle_id,
                "status": "available",
                "active_from": initial_start,
                "active_to": maintenance_start,
            }
            yield {
                "vehicle_id": vehicle_id,
                "status": "on_maintenance",
                "active_from": maintenance_start,
                "active_to": None,
            }
            continue

        overdue = vehicle_id % 4 == 0
        if overdue:
            last_maintenance_end = now - timedelta(days=rng.uniform(370, 620))
        else:
            last_maintenance_end = now - timedelta(days=rng.uniform(3, 330))
        maintenance_start = last_maintenance_end - timedelta(days=rng.uniform(1, 5))
        initial_start = maintenance_start - timedelta(days=rng.uniform(60, 500))
        yield {
            "vehicle_id": vehicle_id,
            "status": "available",
            "active_from": initial_start,
            "active_to": maintenance_start,
        }
        yield {
            "vehicle_id": vehicle_id,
            "status": "on_maintenance",
            "active_from": maintenance_start,
            "active_to": last_maintenance_end,
        }
        yield {
            "vehicle_id": vehicle_id,
            "status": "available",
            "active_from": last_maintenance_end,
            "active_to": None,
        }


def _iter_rents(
    rng: random.Random,
    vehicles: list[Row],
    now: datetime,
) -> Iterator[Row]:
    active_candidates = [
        int(vehicle["id"])
        for vehicle in vehicles
        if vehicle["deleted_at"] is None
        and not vehicle["require_repair"]
        and not vehicle["on_maintenance_now"]
    ]
    active_ids = set(rng.sample(active_candidates, ACTIVE_RENTS_COUNT))
    active_start_by_vehicle = {
        vehicle_id: now - timedelta(hours=rng.uniform(0.5, 12))
        for vehicle_id in active_ids
    }

    rent_id = 0
    for vehicle in vehicles:
        vehicle_id = int(vehicle["id"])
        base_price = vehicle["base_price"]
        if vehicle_id in active_ids:
            latest_end = active_start_by_vehicle[vehicle_id] - timedelta(
                hours=rng.uniform(1, 48)
            )
        else:
            latest_end = now - timedelta(hours=rng.uniform(0.5, 72))

        cursor = latest_end
        count = 5 + rng.randrange(26)
        for _ in range(count):
            duration = timedelta(minutes=rng.randint(5, 240))
            end_time = cursor
            start_time = end_time - duration
            rent_id += 1
            yield {
                "id": rent_id,
                "start_time": start_time,
                "end_time": end_time,
                "default_price": base_price,
                "user_id": rng.randint(1, USERS_COUNT),
                "rate_id": rng.choice(ACTIVE_RATE_IDS),
                "vehicle_id": vehicle_id,
            }
            cursor = start_time - timedelta(hours=rng.uniform(6, 720))

    for index, vehicle_id in enumerate(sorted(active_ids)):
        rent_id += 1
        yield {
            "id": rent_id,
            "start_time": active_start_by_vehicle[vehicle_id],
            "end_time": None,
            "default_price": vehicles[vehicle_id - 1]["base_price"],
            "user_id": 1_000 + index,
            "rate_id": rng.choice(ACTIVE_RATE_IDS),
            "vehicle_id": vehicle_id,
        }


def _iter_sensor_keys(
    rng: random.Random, vehicles: list[Row], now: datetime
) -> Iterator[Row]:
    for index, vehicle in enumerate(vehicles, start=1):
        yield {
            "id": index,
            "key_hash": hashlib.sha256(f"perf-sensor-{index}".encode()).hexdigest(),
            "name": f"Perf датчик {index}",
            "vehicle_id": int(vehicle["id"]),
            "created_at": now - timedelta(days=rng.uniform(1, 365)),
            "expires_at": None,
            "revoked_at": None,
        }


def _iter_maintenance_keys(now: datetime) -> Iterator[Row]:
    for index in range(1, 21):
        yield {
            "id": VEHICLES_COUNT + index,
            "key_hash": hashlib.sha256(
                f"perf-maintenance-{index}".encode()
            ).hexdigest(),
            "name": f"Perf служба ТО {index}",
            "created_at": now - timedelta(days=index * 3),
            "expires_at": None,
            "revoked_at": None,
        }


def _iter_commands(
    rng: random.Random, vehicles: list[Row], now: datetime
) -> Iterator[Row]:
    command_id = 0
    for vehicle in vehicles:
        vehicle_id = int(vehicle["id"])
        for sequence in range(COMMANDS_PER_VEHICLE):
            command_id += 1
            command_type = "unlock" if command_id % 2 == 0 else "lock"
            if sequence == 0 and vehicle_id % 2 == 0:
                created_at = now - timedelta(minutes=rng.uniform(1, 10))
                yield {
                    "id": command_id,
                    "vehicle_id": vehicle_id,
                    "type": command_type,
                    "status": "pending",
                    "created_at": created_at,
                    "expires_at": now + timedelta(minutes=15),
                    "acknowledged_at": None,
                }
                continue
            if sequence == 1 and vehicle_id % 17 == 0:
                created_at = now - timedelta(days=rng.uniform(1, 5))
                yield {
                    "id": command_id,
                    "vehicle_id": vehicle_id,
                    "type": command_type,
                    "status": "pending",
                    "created_at": created_at,
                    "expires_at": created_at + timedelta(minutes=10),
                    "acknowledged_at": None,
                }
                continue
            status = "executed" if command_id % 5 != 0 else "failed"
            created_at = now - timedelta(
                days=rng.uniform(0, 45),
                minutes=rng.uniform(0, 1440),
            )
            yield {
                "id": command_id,
                "vehicle_id": vehicle_id,
                "type": command_type,
                "status": status,
                "created_at": created_at,
                "expires_at": None,
                "acknowledged_at": created_at
                + timedelta(seconds=rng.uniform(1, 120)),
            }


async def load() -> dict[str, int]:
    rng = random.Random(RNG_SEED)
    now = datetime.now(timezone.utc)
    started = time.monotonic()

    models = _build_models(rng)
    rates = _build_rates()
    parkings = _build_parkings(rng)
    vehicles = _build_vehicles(rng, models, parkings, now)

    technical_classes = [
        {"id": 1, "code": "A", "name": "Мини"},
        {"id": 2, "code": "B", "name": "Малый"},
        {"id": 3, "code": "C", "name": "Средний"},
        {"id": 4, "code": "D", "name": "Бизнес"},
        {"id": 5, "code": "E", "name": "Премиум"},
        {"id": 6, "code": "F", "name": "Внедорожник"},
        {"id": 7, "code": "S", "name": "Спорт"},
        {"id": 8, "code": "M", "name": "Минивэн"},
        {"id": 9, "code": "J", "name": "Кроссовер"},
        {"id": 10, "code": "L", "name": "Люкс"},
    ]

    dsn = (
        make_url(SETTINGS.migration_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )

    conn = await psycopg.AsyncConnection.connect(dsn)
    counts: dict[str, int] = {}
    try:
        logger.info("Очистка таблиц (TRUNCATE)...")
        async with conn.cursor() as cursor:
            await cursor.execute(TRUNCATE_SQL)
        logger.info("Загрузка таблиц (COPY)...")

        counts["technical_classes"] = await _copy_rows(
            conn,
            "technical_classes",
            ("id", "code", "name"),
            technical_classes,
        )
        counts["models"] = await _copy_rows(
            conn,
            "models",
            (
                "id",
                "technical_class_id",
                "brand",
                "body_type",
                "energy_type",
                "fuel_type",
                "engine_power",
                "engine_displacement",
                "transmission_type",
                "seat_count",
                "base_price",
                "name",
            ),
            models,
        )
        counts["rates"] = await _copy_rows(
            conn,
            "rates",
            (
                "id",
                "name",
                "billing_unit",
                "cost_per_unit",
                "active_from",
                "active_to",
            ),
            rates,
        )
        counts["users"] = await _copy_rows(
            conn,
            "users",
            (
                "id",
                "email",
                "offer_acceptance_date",
                "password_hash",
                "role",
            ),
            _iter_users(rng, now),
        )
        counts["passports"] = await _copy_rows(
            conn,
            "passports",
            ("user_id", "series", "number", "status", "confirmed_at"),
            _iter_documents(now),
        )
        counts["driver_licenses"] = await _copy_rows(
            conn,
            "driver_licenses",
            ("user_id", "series", "number", "status", "confirmed_at"),
            _iter_documents(now),
        )
        counts["parking_lots"] = await _copy_rows(
            conn,
            "parking_lots",
            ("id", "name", "address", "location", "boundary"),
            parkings,
        )
        counts["vehicles"] = await _copy_rows(
            conn,
            "vehicles",
            (
                "id",
                "registration_number",
                "require_repair",
                "deleted_at",
                "model_id",
            ),
            vehicles,
        )
        counts["vehicle_states"] = await _copy_rows(
            conn,
            "vehicle_states",
            (
                "vehicle_id",
                "location",
                "mileage",
                "fuel_level",
                "battery_level",
            ),
            _iter_vehicle_states(rng, vehicles),
        )
        counts["vehicle_passports"] = await _copy_rows(
            conn,
            "vehicle_passports",
            (
                "vehicle_id",
                "vin",
                "series",
                "number",
                "issue_date",
                "manufacture_year",
                "color",
                "technical_category",
            ),
            _iter_vehicle_passports(vehicles),
        )
        counts["vehicle_status_history"] = await _copy_rows(
            conn,
            "vehicle_status_history",
            ("vehicle_id", "status", "active_from", "active_to"),
            _iter_status_history(rng, vehicles, now),
        )
        counts["rent_sessions"] = await _copy_rows(
            conn,
            "rent_sessions",
            (
                "id",
                "start_time",
                "end_time",
                "default_price",
                "user_id",
                "rate_id",
                "vehicle_id",
            ),
            _iter_rents(rng, vehicles, now),
        )
        counts["sensor_keys"] = await _copy_rows(
            conn,
            "sensor_keys",
            (
                "id",
                "key_hash",
                "name",
                "vehicle_id",
                "created_at",
                "expires_at",
                "revoked_at",
            ),
            _iter_sensor_keys(rng, vehicles, now),
        )
        counts["maintenance_keys"] = await _copy_rows(
            conn,
            "maintenance_keys",
            (
                "id",
                "key_hash",
                "name",
                "created_at",
                "expires_at",
                "revoked_at",
            ),
            _iter_maintenance_keys(now),
        )
        counts["vehicle_commands"] = await _copy_rows(
            conn,
            "vehicle_commands",
            (
                "id",
                "vehicle_id",
                "type",
                "status",
                "created_at",
                "expires_at",
                "acknowledged_at",
            ),
            _iter_commands(rng, vehicles, now),
        )

        logger.info("Сброс последовательностей...")
        async with conn.cursor() as cursor:
            for statement in RESET_SEQUENCES_SQL:
                await cursor.execute(statement)

        await conn.commit()
        logger.info("Данные зафиксированы (COMMIT)")
    finally:
        await conn.close()

    async with (
        await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn,
        conn.cursor() as cursor,
    ):
        logger.info("ANALYZE...")
        await cursor.execute("ANALYZE")
        logger.info("Обновление материализованного представления...")
        await cursor.execute(
            "REFRESH MATERIALIZED VIEW CONCURRENTLY"
            " cars_requiring_maintenance_mv"
        )

    counts["total"] = sum(counts.values())
    logger.info(
        "Готово: %d записей за %.1f с",
        counts["total"],
        time.monotonic() - started,
    )
    return counts


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    await load()


if __name__ == "__main__":
    asyncio.run(main())
