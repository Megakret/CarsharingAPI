from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import Car1, Reason, State


class MaintenanceConflictError(Exception):
    pass


class MaintenanceRepository(ABC):
    @abstractmethod
    async def is_due(
        self, tx: AsyncConnection, car_id: int, *, due_before: datetime
    ) -> bool:
        ...

    @abstractmethod
    async def save_status(
        self,
        tx: AsyncConnection,
        car_id: int,
        state: State,
        changed_at: datetime,
    ) -> None:
        ...

    @abstractmethod
    async def set_repair_requirement(
        self, tx: AsyncConnection, car_id: int, require_repair: bool
    ) -> None:
        ...

    @abstractmethod
    async def refresh_maintenance_view(self, tx: AsyncConnection) -> None:
        """Пересчитать MV списка ТО (CONCURRENTLY, на autocommit-соединении)."""

    @abstractmethod
    async def get_maintenance(
        self,
        tx: AsyncConnection,
        *,
        due_before: datetime,
        fuel_threshold: int,
        battery_threshold: int,
        is_rented: bool | None,
        model_name: str | None,
        reason: Reason | None,
        limit: int,
        offset: int,
    ) -> list[Car1]:
        ...
