from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.tables.tables import ApiKeyRole


@dataclass(frozen=True)
class ApiKeyRecord:
    """Запись API-ключа из БД (внутренняя модель слоя доступа к данным)."""

    id: int
    name: str
    role: ApiKeyRole
    car_id: int | None
    is_active: bool
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeysRepository(ABC):
    """Интерфейс доступа к API-ключам.

    Все методы принимают `tx` — соединение с уже открытой транзакцией.
    Управление транзакцией остаётся на стороне вызывающего кода.
    """

    @abstractmethod
    async def create(
        self,
        tx: AsyncConnection,
        *,
        name: str,
        role: ApiKeyRole,
        car_id: int | None,
        key_hash: str,
        created_at: datetime,
        expires_at: datetime | None,
    ) -> int:
        """Создать ключ и вернуть его идентификатор."""

    @abstractmethod
    async def lock_car_for_key(self, tx: AsyncConnection, car_id: int) -> bool:
        """Проверить наличие автомобиля и удержать блокировку до выдачи ключа."""

    @abstractmethod
    async def list_keys(
        self,
        tx: AsyncConnection,
        *,
        name: str | None,
        role: ApiKeyRole | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> list[ApiKeyRecord]:
        """Вернуть ключи с фильтрацией и пагинацией."""

    @abstractmethod
    async def exists(self, tx: AsyncConnection, api_key_id: int) -> bool:
        """Проверить, существует ли ключ."""

    @abstractmethod
    async def revoke(self, tx: AsyncConnection, api_key_id: int) -> None:
        """Отозвать ключ (мягко — проставить `revoked_at`), если он ещё активен."""
