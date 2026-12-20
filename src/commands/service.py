"""Бизнес-логика команд автомобилей.

Сервис не открывает и не коммитит транзакции — граница транзакции принадлежит
HTTP-слою. Принимает `tx: AsyncConnection` и прокидывает его в репозитории.
"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import CarNotFoundError, CarsRepository
from src.commands.repository import CommandNotFoundError, CommandsRepository
from src.generated.schemas import CarCommandsResponse, Status2, Type
from src.tables.tables import CommandStatus, CommandType


class CommandsService:
    def __init__(
        self, repository: CommandsRepository, cars_repository: CarsRepository
    ) -> None:
        self._repository = repository
        self._cars_repository = cars_repository

    async def get_commands(
        self, tx: AsyncConnection, car_id: int
    ) -> CarCommandsResponse:
        if await self._cars_repository.get_by_id(tx, car_id) is None:
            raise CarNotFoundError("Автомобиль не найден")
        command = await self._repository.get_latest_pending(tx, car_id)
        return CarCommandsResponse(commands=[] if command is None else [command])

    async def ack_command(
        self, tx: AsyncConnection, car_id: int, command_id: int, status: Status2
    ) -> None:
        record = await self._repository.get_by_id(tx, command_id)
        if record is None or record.vehicle_id != car_id:
            raise CommandNotFoundError(command_id)
        if await self._cars_repository.get_for_update(tx, car_id) is None:
            raise CommandNotFoundError(command_id)
        if record.status != CommandStatus.pending:
            # Идемпотентность: повторный ack уже завершённой команды — no-op.
            return
        await self._repository.mark_acked(tx, command_id, CommandStatus(status.value))

    async def create_command(
        self,
        tx: AsyncConnection,
        *,
        vehicle_id: int,
        type: Type,
        created_at: datetime,
        expires_at: datetime | None = None,
        supersede_pending: bool = False,
    ) -> int:
        if await self._cars_repository.get_for_update(tx, vehicle_id) is None:
            raise CarNotFoundError("Автомобиль не найден")
        if supersede_pending:
            await self._repository.supersede_pending(tx, vehicle_id, created_at)
        return await self._repository.create_command(
            tx,
            vehicle_id=vehicle_id,
            type=CommandType(type.value),
            created_at=created_at,
            expires_at=expires_at,
        )
