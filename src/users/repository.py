from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BillingUnit, RentHistoryCar
from src.tables.tables import DocumentStatus, UserRole


@dataclass(frozen=True)
class UserRecord:
    """Запись пользователя из БД (внутренняя модель слоя доступа к данным)."""

    id: int
    email: str
    password_hash: str
    role: UserRole


@dataclass(frozen=True)
class CompletedRentRecord:
    rent_id: int
    start_time: datetime
    end_time: datetime
    default_price: Decimal
    rate_id: int
    rate_name: str
    billing_unit: BillingUnit
    cost_per_unit: Decimal
    car: RentHistoryCar


class UsersRepository(ABC):
    """Интерфейс доступа к пользователям, документам и истории поездок.

    Все методы принимают `tx` — соединение с уже открытой транзакцией.
    Управление транзакцией остаётся на стороне вызывающего кода.
    """

    @abstractmethod
    async def get_completed_rents(
        self, tx: AsyncConnection, user_id: int, *, limit: int, offset: int
    ) -> list[CompletedRentRecord]:
        """Вернуть страницу завершённых поездок пользователя, начиная с новых."""

    @abstractmethod
    async def get_by_email(self, tx: AsyncConnection, email: str) -> UserRecord | None:
        """Вернуть пользователя по почте или None, если он не найден."""

    @abstractmethod
    async def create(
        self,
        tx: AsyncConnection,
        *,
        email: str,
        password_hash: str,
        role: UserRole,
        offer_acceptance_date: datetime,
    ) -> int:
        """Создать пользователя и вернуть его идентификатор."""

    @abstractmethod
    async def exists(self, tx: AsyncConnection, user_id: int) -> bool:
        """Проверить, существует ли пользователь."""

    @abstractmethod
    async def get_passport_status(
        self, tx: AsyncConnection, user_id: int
    ) -> DocumentStatus | None:
        """Вернуть статус проверки паспорта или None, если записи нет."""

    @abstractmethod
    async def get_driver_license_status(
        self, tx: AsyncConnection, user_id: int
    ) -> DocumentStatus | None:
        """Вернуть статус проверки водительского удостоверения или None."""

    @abstractmethod
    async def upsert_passport(
        self,
        tx: AsyncConnection,
        *,
        user_id: int,
        series: str | None,
        number: str | None,
        status: DocumentStatus,
    ) -> None:
        """Создать/обновить паспорт и проставить статус проверки."""

    @abstractmethod
    async def upsert_driver_license(
        self,
        tx: AsyncConnection,
        *,
        user_id: int,
        series: str | None,
        number: str | None,
        status: DocumentStatus,
    ) -> None:
        """Создать/обновить водительское удостоверение и проставить статус."""
