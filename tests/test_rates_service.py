import unittest
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.generated.schemas import BillingUnit, Rate, Rate1
from src.rates.postgres_repository import PostgresRatesRepository
from src.rates.repository import InvalidRateError
from src.rates.service import RateNotFoundError, RatesService
from src.tables.tables import rates


class RatesServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)
        self.service = RatesService(PostgresRatesRepository())
        self.rate = Rate(
            name=f"Тестовый тариф {uuid4().hex}",
            billing_unit=BillingUnit.minute,
            cost_per_unit=150,
            is_active=True,
        )

    async def test_list_filters_by_exact_name_and_billing_unit(self) -> None:
        created = await self.service.create_rate(self.tx, self.rate)
        assert created.id is not None and created.rate is not None
        await self.service.create_rate(
            self.tx,
            self.rate.model_copy(
                update={"billing_unit": BillingUnit.hour, "is_active": False}
            ),
        )
        await self.service.create_rate(
            self.tx, self.rate.model_copy(update={"name": f"{self.rate.name} 2"})
        )

        result = await self.service.get_rates(
            self.tx, rate_name=self.rate.name, billing_unit=BillingUnit.minute
        )

        self.assertEqual(result.rates, [Rate1(id=created.id, rate=created.rate)])

    async def test_cost_is_stored_in_rubles_and_returned_in_kopecks(self) -> None:
        rate = self.rate.model_copy(update={"cost_per_unit": 12345})

        created = await self.service.create_rate(self.tx, rate)
        assert created.id is not None and created.rate is not None

        stored = (
            await self.tx.execute(
                select(rates.c.cost_per_unit).where(rates.c.id == created.id)
            )
        ).scalar_one()
        self.assertEqual(stored, Decimal("123.45"))
        self.assertEqual(created.rate.cost_per_unit, 12345)
        persisted = await self.service.get_rate(self.tx, created.id)
        self.assertEqual(persisted.cost_per_unit, 12345)

    async def test_create_returns_rate_with_generated_id(self) -> None:
        request = self.rate.model_copy(update={"id": 2**31 - 1})

        created = await self.service.create_rate(self.tx, request)
        assert created.id is not None
        persisted = await self.service.get_rate(self.tx, created.id)

        self.assertNotEqual(created.id, request.id)
        self.assertEqual(created.rate, persisted)
        self.assertEqual(persisted, self.rate.model_copy(update={"id": created.id}))

    async def test_update_changes_rate_at_path_id(self) -> None:
        created = await self.service.create_rate(self.tx, self.rate)
        assert created.id is not None
        request = self.rate.model_copy(
            update={"id": 2**31 - 1, "cost_per_unit": 175, "is_active": False}
        )

        await self.service.update_rate(self.tx, created.id, request)

        persisted = await self.service.get_rate(self.tx, created.id)
        self.assertEqual(persisted, request.model_copy(update={"id": created.id}))

    async def test_delete_removes_rate(self) -> None:
        created = await self.service.create_rate(self.tx, self.rate)
        assert created.id is not None

        await self.service.delete_rate(self.tx, created.id)

        with self.assertRaises(RateNotFoundError):
            await self.service.get_rate(self.tx, created.id)
        with self.assertRaises(RateNotFoundError):
            await self.service.update_rate(self.tx, created.id, self.rate)
        with self.assertRaises(RateNotFoundError):
            await self.service.delete_rate(self.tx, created.id)

    async def test_invalid_rate_is_rejected_without_changing_data(self) -> None:
        created = await self.service.create_rate(self.tx, self.rate)
        assert created.id is not None and created.rate is not None
        invalid_rates = (
            self.rate.model_copy(update={"cost_per_unit": -1}),
            self.rate.model_copy(update={"cost_per_unit": 100_000_000}),
            self.rate.model_copy(update={"name": "a" * 256}),
        )

        for rate in invalid_rates:
            with self.subTest(rate=rate):
                with self.assertRaises(InvalidRateError):
                    await self.service.create_rate(self.tx, rate)
                with self.assertRaises(InvalidRateError):
                    await self.service.update_rate(self.tx, created.id, rate)

        result = await self.service.get_rates(self.tx, rate_name=self.rate.name)
        self.assertEqual(result.rates, [Rate1(id=created.id, rate=created.rate)])

    async def test_duplicate_active_rate_is_rejected(self) -> None:
        await self.service.create_rate(self.tx, self.rate)

        with self.assertRaises(InvalidRateError):
            await self.service.create_rate(self.tx, self.rate)
