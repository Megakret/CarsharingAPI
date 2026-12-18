from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BoundingBox, Car, CarModel, CarState, State


class CarNotFoundError(Exception):
    pass


class InvalidCarDataError(ValueError):
    pass


@dataclass(frozen=True)
class VehicleSnapshot:
    energy_type: str
    mileage: int | None
    status: State | None
    is_rented: bool


class CarsRepository(ABC):
    @abstractmethod
    async def get_by_id(self, tx: AsyncConnection, car_id: int) -> Car | None:
        ...

    @abstractmethod
    async def get_by_ids(
        self, tx: AsyncConnection, car_ids: list[int]
    ) -> list[Car]:
        ...

    @abstractmethod
    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        model_name: str | None,
        limit: int,
        offset: int,
    ) -> list[CarModel]:
        ...

    @abstractmethod
    async def get_for_update(
        self, tx: AsyncConnection, car_id: int
    ) -> VehicleSnapshot | None:
        ...

    @abstractmethod
    async def save_state(
        self, tx: AsyncConnection, car_id: int, state: CarState
    ) -> None:
        ...
