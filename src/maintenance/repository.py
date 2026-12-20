from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import Reason, State


class MaintenanceConflictError(Exception):
    pass


@dataclass(frozen=True)
class MaintenanceCandidate:
    car_id: int
    reason: Reason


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
    async def get_maintenance(
        self,
        tx: AsyncConnection,
        *,
        due_before: datetime,
        fuel_threshold: int,
        battery_threshold: int,
        limit: int,
        offset: int,
    ) -> list[MaintenanceCandidate]:
        ...
