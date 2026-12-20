from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import CarNotFoundError, CarsRepository
from src.commands.service import CommandsService
from src.generated.schemas import (
    Rent,
    RentFinishResponse,
    RentStartResponse,
    State,
    Type,
)
from src.maintenance.repository import MaintenanceRepository
from src.maintenance.service import MAINTENANCE_INTERVAL
from src.rates.service import RateNotFoundError
from src.rents.repository import (
    InvalidRentError,
    RentAccessError,
    RentConflictError,
    RentNotFoundError,
    RentRecord,
    RentsRepository,
)
from src.tables.tables import DocumentStatus
from src.users.repository import UsersRepository


class RentsService:
    def __init__(
        self,
        repository: RentsRepository,
        cars: CarsRepository,
        users: UsersRepository,
        maintenance: MaintenanceRepository,
        commands: CommandsService,
    ) -> None:
        self._repository = repository
        self._cars = cars
        self._users = users
        self._maintenance = maintenance
        self._commands = commands

    async def start_rent(
        self, tx: AsyncConnection, car_id: int, user_id: int, rate_id: int
    ) -> RentStartResponse:
        if not await self._repository.lock_user(tx, user_id):
            raise RentAccessError("Пользователь не найден")
        await self._repository.lock_documents(tx, user_id)
        passport = await self._users.get_passport_status(tx, user_id)
        license_status = await self._users.get_driver_license_status(tx, user_id)
        if (
            passport is not DocumentStatus.approved
            or license_status is not DocumentStatus.approved
        ):
            raise RentAccessError(
                "Паспорт и водительское удостоверение должны быть проверены"
            )
        if await self._repository.has_active_rent(tx, user_id):
            raise RentConflictError("У пользователя уже есть активная аренда")

        vehicle = await self._cars.get_for_update(tx, car_id)
        car = await self._cars.get_by_id(tx, car_id) if vehicle is not None else None
        if vehicle is None or car is None:
            raise CarNotFoundError("Автомобиль не найден")
        if (
            vehicle.is_rented
            or vehicle.status is not State.available
            or vehicle.mileage is None
            or car.require_repair
        ):
            raise RentConflictError("Автомобиль недоступен для аренды")
        rate = await self._repository.lock_rate(tx, rate_id)
        if rate is None:
            raise RateNotFoundError(rate_id)
        if not rate.is_active:
            raise InvalidRentError("Тариф неактивен")
        started_at = rate.checked_at
        if await self._maintenance.is_due(
            tx, car_id, due_before=started_at - MAINTENANCE_INTERVAL
        ):
            raise RentConflictError("Автомобилю требуется плановое ТО")
        record = await self._repository.create(
            tx, car_id=car_id, user_id=user_id, rate_id=rate_id, started_at=started_at
        )
        await self._commands.create_command(
            tx,
            vehicle_id=car_id,
            type=Type.unlock,
            created_at=started_at,
            supersede_pending=True,
        )
        return RentStartResponse(rent=_rent(record))

    async def get_rent(
        self, tx: AsyncConnection, car_id: int, rent_id: int, user_id: int
    ) -> Rent:
        record = await self._owned_rent(tx, car_id, rent_id, user_id)
        if record.end_time is not None:
            raise RentConflictError("Аренда уже завершена")
        return _rent(record)

    async def finish_rent(
        self, tx: AsyncConnection, car_id: int, rent_id: int, user_id: int
    ) -> RentFinishResponse:
        record = await self._owned_rent(tx, car_id, rent_id, user_id)
        if record.end_time is not None:
            return RentFinishResponse()
        if not await self._repository.lock_user(tx, user_id):
            raise RentAccessError("Пользователь не найден")
        if await self._cars.get_for_update(tx, car_id) is None:
            raise CarNotFoundError("Автомобиль не найден")
        record = await self._owned_rent(tx, car_id, rent_id, user_id)
        if record.end_time is not None:
            return RentFinishResponse()
        if not await self._repository.is_car_on_parking(tx, car_id):
            raise RentConflictError("Автомобиль должен находиться на парковке")
        finished_at = max(await self._repository.current_time(tx), record.start_time)
        await self._repository.finish(tx, rent_id, finished_at)
        await self._commands.create_command(
            tx,
            vehicle_id=car_id,
            type=Type.lock,
            created_at=finished_at,
            supersede_pending=True,
        )
        return RentFinishResponse()

    async def _owned_rent(
        self, tx: AsyncConnection, car_id: int, rent_id: int, user_id: int
    ) -> RentRecord:
        record = await self._repository.get_by_id(tx, rent_id)
        if record is None or record.vehicle_id != car_id:
            raise RentNotFoundError("Аренда для этого автомобиля не найдена")
        if record.user_id != user_id:
            raise RentAccessError("Нет доступа к этой аренде")
        return record


def _rent(record: RentRecord) -> Rent:
    return Rent(start_time=record.start_time, rent_id=record.id, rate_id=record.rate_id)
