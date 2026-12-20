from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncConnection


class RentNotFoundError(Exception):
    pass


class RentAccessError(Exception):
    pass


class RentConflictError(Exception):
    pass


class InvalidRentError(ValueError):
    pass


@dataclass(frozen=True)
class RentRecord:
    id: int
    vehicle_id: int
    user_id: int
    rate_id: int
    default_price: Decimal
    start_time: datetime
    end_time: datetime | None


@dataclass(frozen=True)
class RentalRate:
    is_active: bool
    checked_at: datetime


class RentsRepository(ABC):
    @abstractmethod
    async def lock_user(self, tx: AsyncConnection, user_id: int) -> bool: ...

    @abstractmethod
    async def lock_documents(self, tx: AsyncConnection, user_id: int) -> None: ...

    @abstractmethod
    async def has_active_rent(self, tx: AsyncConnection, user_id: int) -> bool: ...

    @abstractmethod
    async def lock_rate(self, tx: AsyncConnection, rate_id: int) -> RentalRate | None:
        """Заблокировать тариф; вернуть его активность и время проверки либо None."""

    @abstractmethod
    async def is_car_on_parking(self, tx: AsyncConnection, car_id: int) -> bool:
        """Вернуть True, если текущая позиция авто внутри границы парковки."""

    @abstractmethod
    async def current_time(self, tx: AsyncConnection) -> datetime: ...

    @abstractmethod
    async def get_by_id(
        self, tx: AsyncConnection, rent_id: int
    ) -> RentRecord | None: ...

    @abstractmethod
    async def create(
        self,
        tx: AsyncConnection,
        *,
        car_id: int,
        user_id: int,
        rate_id: int,
        started_at: datetime,
    ) -> RentRecord: ...

    @abstractmethod
    async def finish(
        self, tx: AsyncConnection, rent_id: int, finished_at: datetime
    ) -> None: ...
