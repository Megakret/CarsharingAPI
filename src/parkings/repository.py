from abc import ABC, abstractmethod

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BoundingBox, Coordinates, Parking


class ParkingsRepository(ABC):
    @abstractmethod
    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        name: str | None,
        limit: int,
        offset: int,
    ) -> list[Parking]:
        """Вернуть парковки в области по возрастанию расстояния до её центра."""

    @abstractmethod
    async def get_by_id(self, tx: AsyncConnection, parking_id: int) -> Parking | None:
        """Вернуть парковку по идентификатору."""

    @abstractmethod
    async def is_boundary_valid(
        self, tx: AsyncConnection, boundary: list[Coordinates]
    ) -> bool:
        """Проверить, что углы образуют корректный многоугольник (ST_IsValid)."""

    @abstractmethod
    async def create(self, tx: AsyncConnection, parking: Parking) -> Parking:
        """Создать парковку и вернуть её с присвоенным идентификатором."""

    @abstractmethod
    async def update(
        self, tx: AsyncConnection, parking_id: int, parking: Parking
    ) -> bool:
        """Обновить парковку. Возвращает False, если парковка не найдена."""

    @abstractmethod
    async def delete(self, tx: AsyncConnection, parking_id: int) -> bool:
        """Удалить парковку. Возвращает False, если парковка не найдена."""
