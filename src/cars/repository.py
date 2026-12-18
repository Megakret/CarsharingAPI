from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BoundingBox, Car, Car1, CarModel, CarState, State


class CarNotFoundError(Exception):
    pass


class InvalidCarDataError(ValueError):
    pass


class CarConflictError(Exception):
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

    @abstractmethod
    async def save_status(
        self,
        tx: AsyncConnection,
        car_id: int,
        state: State,
        changed_at: datetime,
        *,
        needs_maintenance: bool | None,
    ) -> None:
        ...

    @abstractmethod
    async def refresh_maintenance_flags(
        self,
        tx: AsyncConnection,
        due_before: datetime,
        *,
        car_id: int | None = None,
    ) -> None:
        ...

    @abstractmethod
    async def get_maintenance(
        self,
        tx: AsyncConnection,
        *,
        fuel_threshold: int,
        battery_threshold: int,
        limit: int,
        offset: int,
    ) -> list[Car1]:
        ...
