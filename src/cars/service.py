from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import (
    CarConflictError,
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
)
from src.generated.schemas import (
    BoundingBox,
    Car,
    CarsMaintenanceResponse,
    CarState,
    NearbyCarsResponse,
    State,
)

FUEL_THRESHOLD_LITRES = 10
BATTERY_THRESHOLD_PERCENT = 10
MAINTENANCE_INTERVAL = timedelta(days=365)


class CarsService:
    def __init__(self, repository: CarsRepository) -> None:
        self._repository = repository

    async def _refresh_maintenance(
        self, tx: AsyncConnection, car_id: int | None = None
    ) -> None:
        await self._repository.refresh_maintenance_flags(
            tx,
            datetime.now(timezone.utc) - MAINTENANCE_INTERVAL,
            car_id=car_id,
        )

    async def get_car(self, tx: AsyncConnection, car_id: int) -> Car:
        await self._refresh_maintenance(tx, car_id)
        car = await self._repository.get_by_id(tx, car_id)
        if car is None:
            raise CarNotFoundError("Автомобиль не найден")
        return car

    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        model_name: str | None,
        limit: int,
        offset: int,
    ) -> NearbyCarsResponse:
        if (
            bounding_box.min_latitude > bounding_box.max_latitude
            or bounding_box.min_longitude > bounding_box.max_longitude
        ):
            raise InvalidCarDataError(
                "Минимальные координаты не должны превышать максимальные"
            )
        await self._refresh_maintenance(tx)
        cars = await self._repository.get_nearby(
            tx, bounding_box, model_name=model_name, limit=limit, offset=offset
        )
        return NearbyCarsResponse(cars=cars)

    async def update_state(
        self, tx: AsyncConnection, car_id: int, state: CarState
    ) -> None:
        vehicle = await self._repository.get_for_update(tx, car_id)
        if vehicle is None:
            raise CarNotFoundError("Автомобиль не найден")
        if vehicle.mileage is not None and state.mileage < vehicle.mileage:
            raise InvalidCarDataError("Пробег автомобиля не может уменьшаться")
        if vehicle.energy_type == "electric" and state.fuel_reserve is not None:
            raise InvalidCarDataError("У электромобиля нельзя указать запас топлива")
        if vehicle.energy_type == "fuel" and state.battery_level is not None:
            raise InvalidCarDataError("У автомобиля с ДВС нельзя указать заряд батареи")
        await self._repository.save_state(tx, car_id, state)
        if vehicle.status is None:
            await self._repository.save_status(
                tx,
                car_id,
                State.available,
                datetime.now(timezone.utc),
                needs_maintenance=None,
            )
        await self._refresh_maintenance(tx, car_id)

    async def get_maintenance(
        self, tx: AsyncConnection, *, limit: int, offset: int
    ) -> CarsMaintenanceResponse:
        await self._refresh_maintenance(tx)
        cars = await self._repository.get_maintenance(
            tx,
            fuel_threshold=FUEL_THRESHOLD_LITRES,
            battery_threshold=BATTERY_THRESHOLD_PERCENT,
            limit=limit,
            offset=offset,
        )
        return CarsMaintenanceResponse(cars=cars)

    async def update_maintenance(
        self, tx: AsyncConnection, car_id: int, state: State
    ) -> None:
        vehicle = await self._repository.get_for_update(tx, car_id)
        if vehicle is None:
            raise CarNotFoundError("Автомобиль не найден")
        if state is State.on_maintenance and vehicle.is_rented:
            raise CarConflictError("Арендованный автомобиль нельзя отправить на ТО")
        if vehicle.status is state:
            return
        needs_maintenance = None
        if state is State.on_maintenance:
            needs_maintenance = True
        elif vehicle.status is State.on_maintenance:
            needs_maintenance = False
        await self._repository.save_status(
            tx,
            car_id,
            state,
            datetime.now(timezone.utc),
            needs_maintenance=needs_maintenance,
        )
