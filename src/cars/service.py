from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import (
    CarConflictError,
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
)
from src.generated.schemas import (
    BoundingBox,
    CarDetails,
    CarPostResponse,
    CarState,
    CarWriteRequest,
    NearbyCarsResponse,
    State,
)
from src.maintenance.service import MaintenanceService
from src.tables.tables import EnergyType


class CarsService:
    def __init__(
        self, repository: CarsRepository, maintenance: MaintenanceService
    ) -> None:
        self._repository = repository
        self._maintenance = maintenance

    async def create_car(self, tx: AsyncConnection, car: CarWriteRequest) -> CarPostResponse:
        return CarPostResponse(id=await self._repository.create(tx, car))

    async def update_car(
        self, tx: AsyncConnection, car_id: int, car: CarWriteRequest
    ) -> None:
        if not await self._repository.update(tx, car_id, car):
            raise CarNotFoundError("Автомобиль не найден")

    async def delete_car(self, tx: AsyncConnection, car_id: int) -> None:
        vehicle = await self._repository.get_for_update(tx, car_id)
        if vehicle is None:
            raise CarNotFoundError("Автомобиль не найден")
        if vehicle.is_rented:
            raise CarConflictError("Арендованный автомобиль нельзя удалить")
        if vehicle.status is State.on_maintenance:
            raise CarConflictError("Автомобиль на ТО нельзя удалить")
        await self._repository.archive(tx, car_id)

    async def get_car(self, tx: AsyncConnection, car_id: int) -> CarDetails:
        record = await self._repository.get_details(tx, car_id)
        if record is None:
            raise CarNotFoundError("Автомобиль не найден")
        details = CarDetails(**record.car.model_dump(), mileage=record.mileage)
        if record.energy_type in (EnergyType.fuel, EnergyType.hybrid):
            details.fuel_reserve = record.fuel_reserve
        if record.energy_type in (EnergyType.electric, EnergyType.hybrid):
            details.battery_level = record.battery_level
        return details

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
            await self._maintenance.initialize_status(tx, car_id)
