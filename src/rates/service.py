from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import (
    BillingUnit,
    Rate,
    Rate1,
    RatesGetResponse,
    RatesPostResponse,
)
from src.rates.repository import InvalidRateError, RatesRepository


class RateNotFoundError(Exception):
    def __init__(self, rate_id: int) -> None:
        self.rate_id = rate_id
        super().__init__(f"Rate {rate_id} not found")


class RatesService:
    def __init__(self, repository: RatesRepository) -> None:
        self._repository = repository

    async def get_rates(
        self,
        tx: AsyncConnection,
        *,
        rate_name: str | None = None,
        billing_unit: BillingUnit | None = None,
    ) -> RatesGetResponse:
        rates = await self._repository.get_all(
            tx,
            rate_name=rate_name,
            billing_unit=billing_unit,
        )
        return RatesGetResponse(
            rates=[
                Rate1(id=rate.id, rate=rate)
                for rate in rates
                if rate.id is not None
            ]
        )

    async def get_rate(self, tx: AsyncConnection, rate_id: int) -> Rate:
        rate = await self._repository.get_by_id(tx, rate_id)
        if rate is None:
            raise RateNotFoundError(rate_id)
        return rate

    async def create_rate(self, tx: AsyncConnection, rate: Rate) -> RatesPostResponse:
        _validate_rate(rate)
        created = await self._repository.create(
            tx,
            rate.model_copy(update={"id": None}),
        )
        return RatesPostResponse(id=created.id, rate=created)

    async def update_rate(self, tx: AsyncConnection, rate_id: int, rate: Rate) -> None:
        _validate_rate(rate)
        updated = await self._repository.update(
            tx,
            rate_id,
            rate.model_copy(update={"id": float(rate_id)}),
        )
        if not updated:
            raise RateNotFoundError(rate_id)

    async def delete_rate(self, tx: AsyncConnection, rate_id: int) -> None:
        deleted = await self._repository.delete(tx, rate_id)
        if not deleted:
            raise RateNotFoundError(rate_id)


def _validate_rate(rate: Rate) -> None:
    if len(rate.name) > 255 or "\x00" in rate.name:
        raise InvalidRateError("Некорректное название тарифа")
    if not 0 <= rate.cost_per_unit <= 99_999_999.99:
        raise InvalidRateError("Стоимость должна быть от 0 до 99 999 999,99 копейки")
