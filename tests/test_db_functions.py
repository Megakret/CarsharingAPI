import unittest
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, insert, select, text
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


class DbFunctionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)

        self.technical_class_id = (
            await self.tx.execute(
                insert(technical_classes)
                .values(code=uuid4().hex[:10], name="Functions test")
                .returning(technical_classes.c.id)
            )
        ).scalar_one()
        self.model_id = await self._model("FModel")
        self.other_model_id = await self._model("OModel")
        self.user_id = (
            await self.tx.execute(
                insert(users)
                .values(
                    email=f"func-{uuid4().hex}@example.test",
                    password_hash="x",
                )
                .returning(users.c.id)
            )
        ).scalar_one()
        self.rate_id = (
            await self.tx.execute(
                insert(rates)
                .values(
                    name=f"Func rate {uuid4().hex}",
                    billing_unit="minute",
                    cost_per_unit=Decimal("15.00"),
                    active_from=datetime(2024, 1, 1, tzinfo=timezone.utc),
                )
                .returning(rates.c.id)
            )
        ).scalar_one()

    async def _model(self, prefix: str) -> int:
        return (
            await self.tx.execute(
                insert(models)
                .values(
                    technical_class_id=self.technical_class_id,
                    brand="FuncBrand",
                    name=f"{prefix}-{uuid4().hex[:8]}",
                    body_type="sedan",
                    energy_type="fuel",
                    fuel_type="petrol",
                    engine_power=100,
                    engine_displacement=1600,
                    transmission_type="automatic",
                    seat_count=5,
                    base_price=Decimal("100.00"),
                )
                .returning(models.c.id)
            )
        ).scalar_one()

    async def _car(
        self,
        model_id: int,
        *,
        latitude: float,
        longitude: float,
        status: str = "available",
    ) -> int:
        vehicle_id = (
            await self.tx.execute(
                insert(vehicles)
                .values(
                    registration_number="F" + uuid4().hex[:8],
                    model_id=model_id,
                )
                .returning(vehicles.c.id)
            )
        ).scalar_one()
        await self.tx.execute(
            insert(vehicle_states).values(
                vehicle_id=vehicle_id,
                location=geopoint(latitude, longitude),
                mileage=100,
                fuel_level=50,
                battery_level=None,
            )
        )
        await self.tx.execute(
            insert(vehicle_status_history).values(
                vehicle_id=vehicle_id,
                status=status,
                active_from=datetime(2024, 1, 1, tzinfo=timezone.utc),
            )
        )
        return vehicle_id

    async def test_calculate_rent_cost(self) -> None:
        vehicle_id = await self._car(self.model_id, latitude=40.0, longitude=50.0)
        rent_id = (
            await self.tx.execute(
                insert(rent_sessions)
                .values(
                    vehicle_id=vehicle_id,
                    user_id=self.user_id,
                    rate_id=self.rate_id,
                    default_price=Decimal("100.00"),
                    start_time=datetime(2025, 1, 1, 10, tzinfo=timezone.utc),
                    end_time=datetime(2025, 1, 1, 11, 30, tzinfo=timezone.utc),
                )
                .returning(rent_sessions.c.id)
            )
        ).scalar_one()

        cost = (
            await self.tx.execute(select(func.calculate_rent_cost(rent_id)))
        ).scalar_one()
        self.assertEqual(cost, Decimal("1450.00"))
        missing = (
            await self.tx.execute(select(func.calculate_rent_cost(2**63 - 1)))
        ).scalar_one()
        self.assertIsNone(missing)

    async def test_find_available_cars_in_bbox(self) -> None:
        near = await self._car(self.model_id, latitude=40.005, longitude=50.005)
        far = await self._car(self.model_id, latitude=40.001, longitude=50.001)
        other_model = await self._car(
            self.other_model_id, latitude=40.003, longitude=50.003
        )
        await self._car(
            self.model_id, latitude=40.002, longitude=50.002, status="on_maintenance"
        )
        rented = await self._car(self.model_id, latitude=40.006, longitude=50.006)
        await self.tx.execute(
            insert(rent_sessions).values(
                vehicle_id=rented,
                user_id=self.user_id,
                rate_id=self.rate_id,
                default_price=Decimal("100.00"),
                start_time=datetime(2025, 1, 1, 10, tzinfo=timezone.utc),
                end_time=None,
            )
        )
        await self._car(self.model_id, latitude=41.0, longitude=51.0)

        rows = (
            (
                await self.tx.execute(
                    text(
                        "SELECT car_id, model_name FROM find_available_cars_in_bbox("
                        ":min_lat, :min_lon, :max_lat, :max_lon)"
                    ),
                    {
                        "min_lat": 40.0,
                        "min_lon": 50.0,
                        "max_lat": 40.02,
                        "max_lon": 50.02,
                    },
                )
            )
            .mappings()
            .all()
        )
        self.assertEqual([row["car_id"] for row in rows], [near, other_model, far])

        model_name = (
            await self.tx.execute(
                select(models.c.name).where(models.c.id == self.model_id)
            )
        ).scalar_one()
        filtered = (
            (
                await self.tx.execute(
                    text(
                        "SELECT car_id FROM find_available_cars_in_bbox("
                        ":min_lat, :min_lon, :max_lat, :max_lon, :model_name)"
                    ),
                    {
                        "min_lat": 40.0,
                        "min_lon": 50.0,
                        "max_lat": 40.02,
                        "max_lon": 50.02,
                        "model_name": model_name,
                    },
                )
            )
            .scalars()
            .all()
        )
        self.assertEqual(filtered, [near, far])
