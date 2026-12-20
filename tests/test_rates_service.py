import unittest
from unittest.mock import create_autospec

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BillingUnit, Rate, Rate1
from src.rates.repository import InvalidRateError, RatesRepository
from src.rates.service import RateNotFoundError, RatesService


class RatesServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.repository = create_autospec(RatesRepository, instance=True)
        self.tx = create_autospec(AsyncConnection, instance=True)
        self.service = RatesService(self.repository)
        self.rate = Rate(
            id=7,
            name="Городской",
            billing_unit=BillingUnit.minute,
            cost_per_unit=150,
            is_active=True,
        )

    def tearDown(self) -> None:
        self.tx.begin.assert_not_called()
        self.tx.commit.assert_not_called()

    async def test_list_passes_filters_and_wraps_rates(self) -> None:
        self.repository.get_all.return_value = [self.rate]

        result = await self.service.get_rates(
            self.tx, rate_name="Городской", billing_unit=BillingUnit.minute
        )

        self.assertEqual(result.rates, [Rate1(id=7, rate=self.rate)])
        self.repository.get_all.assert_awaited_once_with(
            self.tx, rate_name="Городской", billing_unit=BillingUnit.minute
        )

    async def test_get_returns_rate(self) -> None:
        self.repository.get_by_id.return_value = self.rate

        self.assertEqual(await self.service.get_rate(self.tx, 7), self.rate)
        self.repository.get_by_id.assert_awaited_once_with(self.tx, 7)

    async def test_create_returns_id_assigned_by_repository(self) -> None:
        self.repository.create.return_value = self.rate
        request = self.rate.model_copy(update={"id": 99})

        result = await self.service.create_rate(self.tx, request)

        self.assertEqual(result.id, 7)
        self.assertEqual(result.rate, self.rate)
        self.repository.create.assert_awaited_once_with(
            self.tx, request.model_copy(update={"id": None})
        )

    async def test_update_uses_path_id(self) -> None:
        self.repository.update.return_value = True
        request = self.rate.model_copy(update={"id": 99})

        await self.service.update_rate(self.tx, 7, request)

        self.repository.update.assert_awaited_once_with(self.tx, 7, self.rate)

    async def test_delete_uses_path_id(self) -> None:
        self.repository.delete.return_value = True

        await self.service.delete_rate(self.tx, 7)

        self.repository.delete.assert_awaited_once_with(self.tx, 7)

    async def test_missing_rate_raises_not_found(self) -> None:
        self.repository.get_by_id.return_value = None
        self.repository.update.return_value = False
        self.repository.delete.return_value = False

        with self.assertRaises(RateNotFoundError):
            await self.service.get_rate(self.tx, 7)
        with self.assertRaises(RateNotFoundError):
            await self.service.update_rate(self.tx, 7, self.rate)
        with self.assertRaises(RateNotFoundError):
            await self.service.delete_rate(self.tx, 7)

    async def test_invalid_rate_is_rejected_before_writing(self) -> None:
        invalid_rates = (
            self.rate.model_copy(update={"cost_per_unit": -1}),
            self.rate.model_copy(update={"cost_per_unit": 100_000_000}),
            self.rate.model_copy(update={"name": "a" * 256}),
            self.rate.model_copy(update={"name": "a\x00b"}),
        )
        for rate in invalid_rates:
            with self.subTest(rate=rate):
                with self.assertRaises(InvalidRateError):
                    await self.service.create_rate(self.tx, rate)
                with self.assertRaises(InvalidRateError):
                    await self.service.update_rate(self.tx, 7, rate)

        self.repository.create.assert_not_awaited()
        self.repository.update.assert_not_awaited()
