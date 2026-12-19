from abc import ABC, abstractmethod

from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BillingUnit, Rate


class InvalidRateError(Exception):
    """Запрошенное изменение тарифа нарушает ограничения домена."""


class RatesRepository(ABC):
    """Интерфейс доступа к тарифам.

    Все методы принимают `tx` — соединение SQLAlchemy с уже открытой
    транзакцией. Управление транзакцией остаётся на стороне вызывающего кода.
    Изменения, нарушающие ограничения домена, вызывают InvalidRateError.
    """

    @abstractmethod
    async def get_all(
        self,
        tx: AsyncConnection,
        *,
        rate_name: str | None = None,
        billing_unit: BillingUnit | None = None,
    ) -> list[Rate]:
        """Вернуть тарифы с необязательной фильтрацией по названию и единице."""

    @abstractmethod
    async def get_by_id(self, tx: AsyncConnection, rate_id: int) -> Rate | None:
        """Вернуть тариф по идентификатору или None, если он не найден."""

    @abstractmethod
    async def create(self, tx: AsyncConnection, rate: Rate) -> Rate:
        """Создать тариф и вернуть его с присвоенным идентификатором."""

    @abstractmethod
    async def update(self, tx: AsyncConnection, rate_id: int, rate: Rate) -> bool:
        """Обновить тариф. Возвращает False, если тариф не найден."""

    @abstractmethod
    async def delete(self, tx: AsyncConnection, rate_id: int) -> bool:
        """Удалить тариф. Возвращает False, если тариф не найден."""
