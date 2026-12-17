from sqlalchemy.ext.asyncio import AsyncEngine

from src.generated.schemas import (
    BillingUnit,
    Rate,
    Rate1,
    RatesGetResponse,
    RatesPostResponse,
)
from src.rates.repository import RatesRepository


class RateNotFoundError(Exception):
    def __init__(self, rate_id: int) -> None:
        self.rate_id = rate_id
        super().__init__(f"Rate {rate_id} not found")


class RatesService:
    def __init__(self, repository: RatesRepository, engine: AsyncEngine) -> None:
        self._repository = repository
        self._engine = engine

    async def get_rates(
        self,
        *,
        rate_name: str | None = None,
        billing_unit: BillingUnit | None = None,
    ) -> RatesGetResponse:
        async with self._engine.begin() as tx:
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

    async def get_rate(self, rate_id: int) -> Rate:
        async with self._engine.begin() as tx:
            rate = await self._repository.get_by_id(tx, rate_id)

        if rate is None:
            raise RateNotFoundError(rate_id)
        return rate

    async def create_rate(self, rate: Rate) -> RatesPostResponse:
        async with self._engine.begin() as tx:
            created = await self._repository.create(
                tx,
                rate.model_copy(update={"id": None}),
            )

        return RatesPostResponse(id=created.id, rate=created)

    async def update_rate(self, rate_id: int, rate: Rate) -> None:
        async with self._engine.begin() as tx:
            updated = await self._repository.update(
                tx,
                rate_id,
                rate.model_copy(update={"id": float(rate_id)}),
            )

        if not updated:
            raise RateNotFoundError(rate_id)

    async def delete_rate(self, rate_id: int) -> None:
        async with self._engine.begin() as tx:
            deleted = await self._repository.delete(tx, rate_id)

        if not deleted:
            raise RateNotFoundError(rate_id)
