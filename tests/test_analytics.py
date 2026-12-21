import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.tables.geo import geopoint
from src.tables.tables import (
    models,
    rates,
    rent_sessions,
    technical_classes,
    users,
    vehicle_states,
    vehicle_status_history,
    vehicles,
)

ANALYTICS_DIR = Path(__file__).resolve().parents[1] / "scripts" / "analytics"


class AnalyticsQueriesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)

        # Контрольный набор данных: чистим таблицы внутри транзакции,
        # в конце теста rollback вернёт исходные данные БД.
        await self.tx.execute(
            text(
                "TRUNCATE TABLE vehicle_status_history, vehicle_commands,"
                " sensor_keys, maintenance_keys, parking_lots, rent_sessions,"
                " vehicle_passports, vehicle_states, vehicles, rates, models,"
                " technical_classes, driver_licenses, passports, users"
                " RESTART IDENTITY CASCADE"
            )
        )
        await self.tx.execute(
            insert(technical_classes).values(id=1, code="A", name="Тестовый класс")
        )
        await self.tx.execute(
            insert(models).values(
                id=1,
                technical_class_id=1,
                brand="TestBrand",
                name="ModelA",
                body_type="sedan",
                energy_type="fuel",
                fuel_type="petrol",
                engine_power=100,
                engine_displacement=1600,
                transmission_type="automatic",
                seat_count=5,
                base_price=Decimal("100.00"),
            )
        )
        await self.tx.execute(
            insert(users),
            [
                {"id": 1, "email": "analytics-1@example.test", "password_hash": "x"},
                {"id": 2, "email": "analytics-2@example.test", "password_hash": "x"},
            ],
        )
        await self.tx.execute(
            insert(rates).values(
                id=1,
                name="Analytics rate",
                billing_unit="minute",
                cost_per_unit=Decimal("10.00"),
                active_from=datetime(2025, 1, 1, tzinfo=timezone.utc),
            )
        )
        await self.tx.execute(
            insert(vehicles),
            [
                {"id": 1, "registration_number": "AAA001", "model_id": 1},
                {"id": 2, "registration_number": "AAA002", "model_id": 1},
                {"id": 3, "registration_number": "AAA003", "model_id": 1},
                {"id": 4, "registration_number": "AAA004", "model_id": 1},
            ],
        )
        # SQL-выражение geopoint() нельзя передать в multi-VALUES списком
        # (SQLAlchemy оставит его bind-параметром) — вставляем по одной строке.
        for vehicle_id in (1, 2, 3, 4):
            await self.tx.execute(
                insert(vehicle_states).values(
                    vehicle_id=vehicle_id,
                    location=geopoint(55, 37),
                    mileage=100,
                    fuel_level=50,
                    battery_level=None,
                )
            )
        await self.tx.execute(
            insert(vehicle_status_history).values(
                vehicle_id=4,
                status="on_maintenance",
                active_from=datetime(2024, 1, 1, tzinfo=timezone.utc),
            )
        )
        await self.tx.execute(
            insert(rent_sessions),
            [
                {
                    "vehicle_id": 1,
                    "user_id": 1,
                    "rate_id": 1,
                    "default_price": Decimal("100.00"),
                    "start_time": datetime(2025, 1, 10, 10, tzinfo=timezone.utc),
                    "end_time": datetime(2025, 1, 10, 11, tzinfo=timezone.utc),
                },
                {
                    "vehicle_id": 1,
                    "user_id": 1,
                    "rate_id": 1,
                    "default_price": Decimal("100.00"),
                    "start_time": datetime(2025, 2, 5, 10, tzinfo=timezone.utc),
                    "end_time": datetime(2025, 2, 5, 13, tzinfo=timezone.utc),
                },
                {
                    "vehicle_id": 2,
                    "user_id": 2,
                    "rate_id": 1,
                    "default_price": Decimal("100.00"),
                    "start_time": datetime(2025, 1, 20, 10, tzinfo=timezone.utc),
                    "end_time": datetime(2025, 1, 20, 12, tzinfo=timezone.utc),
                },
                {
                    "vehicle_id": 2,
                    "user_id": 2,
                    "rate_id": 1,
                    "default_price": Decimal("100.00"),
                    "start_time": datetime(2025, 3, 1, 10, tzinfo=timezone.utc),
                    "end_time": None,
                },
            ],
        )

    async def _run_query(self, filename: str) -> list[dict[str, object]]:
        sql = (ANALYTICS_DIR / filename).read_text(encoding="utf-8")
        result = await self.tx.execute(text(sql))
        return [dict(row) for row in result.mappings()]

    async def test_vehicle_usage_stats(self) -> None:
        rows = await self._run_query("02_vehicle_usage_stats.sql")

        self.assertEqual([row["vehicle_id"] for row in rows], [1, 2])
        first, second = rows
        self.assertEqual(first["completed_rents"], 2)
        self.assertEqual(first["total_hours"], Decimal("4.00"))
        self.assertEqual(first["avg_hours"], Decimal("2.00"))
        self.assertEqual(first["max_hours"], Decimal("3.00"))
        self.assertIs(first["has_active_rent"], False)
        self.assertEqual(first["usage_rank"], 1)
        self.assertEqual(first["row_no"], 1)
        self.assertEqual(second["completed_rents"], 1)
        self.assertEqual(second["total_hours"], Decimal("2.00"))
        self.assertIs(second["has_active_rent"], True)
        self.assertEqual(second["usage_rank"], 2)
        self.assertEqual(second["row_no"], 2)

    async def test_idle_vehicles(self) -> None:
        rows = await self._run_query("04_idle_vehicles.sql")

        # Авто 1 и 2 имеют аренды, авто 4 на ТО -> остаётся только авто 3.
        self.assertEqual([row["vehicle_id"] for row in rows], [3])

    async def test_monthly_revenue_report(self) -> None:
        rows = await self._run_query("07_monthly_revenue_report.sql")

        self.assertEqual(len(rows), 2)
        january, february = rows
        self.assertEqual((january["month"].year, january["month"].month), (2025, 1))
        self.assertEqual(january["completed_rents"], 2)
        self.assertEqual(january["unique_users"], 2)
        self.assertEqual(january["revenue"], Decimal("2000.00"))
        self.assertEqual(january["cumulative_revenue"], Decimal("2000.00"))
        self.assertIsNone(january["prev_month_revenue"])
        self.assertIsNone(january["revenue_delta"])
        self.assertEqual((february["month"].year, february["month"].month), (2025, 2))
        self.assertEqual(february["completed_rents"], 1)
        self.assertEqual(february["unique_users"], 1)
        self.assertEqual(february["revenue"], Decimal("1900.00"))
        self.assertEqual(february["cumulative_revenue"], Decimal("3900.00"))
        self.assertEqual(february["prev_month_revenue"], Decimal("2000.00"))
        self.assertEqual(february["revenue_delta"], Decimal("-100.00"))
