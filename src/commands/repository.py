"""Интерфейс доступа к данным команд автомобилей.

Все методы принимают `tx` — соединение с уже открытой транзакцией. Управление
транзакцией остаётся на стороне вызывающего кода (HTTP-слой или сервис).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import CarCommand
from src.tables.tables import CommandStatus, CommandType


class CommandNotFoundError(Exception):
    """Команда не найдена или принадлежит другому автомобилю."""

    def __init__(self, command_id: int) -> None:
        self.command_id = command_id
        super().__init__(f"Команда {command_id} не найдена")


@dataclass(frozen=True)
class CommandRecord:
    """Запись команды из БД (внутренняя модель слоя доступа к данным)."""

    id: int
    vehicle_id: int
    status: CommandStatus


class CommandsRepository(ABC):
    """Интерфейс доступа к командам автомобилей."""

    @abstractmethod
    async def supersede_pending(
        self, tx: AsyncConnection, car_id: int, changed_at: datetime
    ) -> None:
        """Отменить ожидающие команды перед отправкой нового состояния замка."""

    @abstractmethod
    async def get_latest_pending(
        self, tx: AsyncConnection, car_id: int
    ) -> CarCommand | None:
        """Вернуть новейшую невыполненную (pending) команду автомобиля.

        Команда определяется по `created_at` (тай-брейк — по `id`); просроченные
        команды не возвращаются.
        """

    @abstractmethod
    async def get_by_id(
        self, tx: AsyncConnection, command_id: int
    ) -> CommandRecord | None:
        """Вернуть команду по идентификатору."""

    @abstractmethod
    async def mark_acked(
        self, tx: AsyncConnection, command_id: int, status: CommandStatus
    ) -> None:
        """Перевести pending-команду в финальный статус и проставить время ack."""

    @abstractmethod
    async def create_command(
        self,
        tx: AsyncConnection,
        *,
        vehicle_id: int,
        type: CommandType,
        created_at: datetime,
        expires_at: datetime | None,
    ) -> int:
        """Создать pending-команду и вернуть её идентификатор."""
