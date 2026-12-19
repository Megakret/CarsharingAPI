from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import CarNotFoundError, CarsRepository
from src.generated.schemas import Car1, CarsMaintenanceResponse, State
from src.maintenance.repository import MaintenanceConflictError, MaintenanceRepository

FUEL_THRESHOLD_LITRES = 10
BATTERY_THRESHOLD_PERCENT = 10
MAINTENANCE_INTERVAL = timedelta(days=365)


class MaintenanceService:
    def __init__(
        self, repository: MaintenanceRepository, cars_repository: CarsRepository
    ) -> None:
        self._repository = repository
        self._cars_repository = cars_repository

    async def refresh_due(
        self, tx: AsyncConnection, car_id: int | None = None
    ) -> None:
        await self._repository.refresh_maintenance_flags(
            tx,
            datetime.now(timezone.utc) - MAINTENANCE_INTERVAL,
            car_id=car_id,
        )

    async def initialize_status(self, tx: AsyncConnection, car_id: int) -> None:
        await self._repository.save_status(
            tx,
            car_id,
            State.available,
            datetime.now(timezone.utc),
            needs_maintenance=None,
        )

    async def get_maintenance(
        self, tx: AsyncConnection, *, limit: int, offset: int
    ) -> CarsMaintenanceResponse:
        await self.refresh_due(tx)
        candidates = await self._repository.get_maintenance(
            tx,
            fuel_threshold=FUEL_THRESHOLD_LITRES,
            battery_threshold=BATTERY_THRESHOLD_PERCENT,
            limit=limit,
            offset=offset,
        )
        if not candidates:
            return CarsMaintenanceResponse(cars=[])
        cars = await self._cars_repository.get_by_ids(
            tx, [candidate.car_id for candidate in candidates]
        )
        cars_by_id = {car.id: car for car in cars}
        return CarsMaintenanceResponse(
            cars=[
                Car1(car=cars_by_id[candidate.car_id], reason=candidate.reason)
                for candidate in candidates
                if candidate.car_id in cars_by_id
            ]
        )

    async def update_maintenance(
        self, tx: AsyncConnection, car_id: int, state: State
    ) -> None:
        vehicle = await self._cars_repository.get_for_update(tx, car_id)
        if vehicle is None:
            raise CarNotFoundError("Автомобиль не найден")
        if state is State.on_maintenance and vehicle.is_rented:
            raise MaintenanceConflictError(
                "Арендованный автомобиль нельзя отправить на ТО"
            )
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
