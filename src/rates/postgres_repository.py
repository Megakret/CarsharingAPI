from psycopg.errors import ForeignKeyViolation, RestrictViolation, UniqueViolation
from sqlalchemy import and_, case, delete, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BillingUnit, Rate
from src.rates.repository import InvalidRateError, RatesRepository
from src.tables.tables import rates

_RATE_IDS = range(1, 2**31)
_is_active = and_(
    rates.c.active_from <= func.now(),
    or_(rates.c.active_to.is_(None), rates.c.active_to > func.now()),
)
_rate_fields = (
    rates.c.id,
    rates.c.name,
    rates.c.billing_unit,
    rates.c.cost_per_unit,
    _is_active.label("is_active"),
)


class PostgresRatesRepository(RatesRepository):
    async def get_all(
        self,
        tx: AsyncConnection,
        *,
        rate_name: str | None = None,
        billing_unit: BillingUnit | None = None,
    ) -> list[Rate]:
        # PostgreSQL не хранит символ U+0000 в текстовых полях.
        # Такое имя не может совпасть ни с одним тарифом.
        if rate_name is not None and "\x00" in rate_name:
            return []

        statement = select(*_rate_fields).where(rates.c.id > 0).order_by(rates.c.id)
        if rate_name is not None:
            statement = statement.where(rates.c.name == rate_name)
        if billing_unit is not None:
            statement = statement.where(rates.c.billing_unit == billing_unit.value)
        rows = (await tx.execute(statement)).mappings()
        return [Rate.model_validate(row) for row in rows]

    async def get_by_id(self, tx: AsyncConnection, rate_id: int) -> Rate | None:
        if rate_id not in _RATE_IDS:
            return None
        statement = select(*_rate_fields).where(rates.c.id == rate_id)
        row = (await tx.execute(statement)).mappings().one_or_none()
        return Rate.model_validate(row) if row is not None else None

    async def create(self, tx: AsyncConnection, rate: Rate) -> Rate:
        statement = (
            insert(rates)
            .values(
                name=rate.name,
                billing_unit=rate.billing_unit.value,
                cost_per_unit=rate.cost_per_unit,
                active_from=func.now(),
                active_to=None if rate.is_active else func.now(),
            )
            .returning(*_rate_fields)
        )
        try:
            row = (await tx.execute(statement)).mappings().one()
        except IntegrityError as exc:
            if _is_active_name_conflict(exc):
                raise InvalidRateError(
                    "Активный тариф с таким названием уже есть"
                ) from exc
            raise
        return Rate.model_validate(row)

    async def update(self, tx: AsyncConnection, rate_id: int, rate: Rate) -> bool:
        if rate_id not in _RATE_IDS:
            return False
        statement = (
            update(rates)
            .where(rates.c.id == rate_id)
            .values(
                name=rate.name,
                billing_unit=rate.billing_unit.value,
                cost_per_unit=rate.cost_per_unit,
            )
            .returning(rates.c.id)
        )
        if rate.is_active:
            statement = statement.values(
                active_from=case((_is_active, rates.c.active_from), else_=func.now()),
                active_to=None,
            )
        else:
            # Сохраняем дату уже завершённого периода и учитываем будущую дату начала.
            statement = statement.values(
                active_to=func.least(
                    rates.c.active_to, func.greatest(rates.c.active_from, func.now())
                ),
            )
        try:
            result = await tx.execute(statement)
        except IntegrityError as exc:
            if _is_active_name_conflict(exc):
                raise InvalidRateError(
                    "Активный тариф с таким названием уже есть"
                ) from exc
            raise
        return result.scalar_one_or_none() is not None

    async def delete(self, tx: AsyncConnection, rate_id: int) -> bool:
        if rate_id not in _RATE_IDS:
            return False
        statement = delete(rates).where(rates.c.id == rate_id).returning(rates.c.id)
        try:
            result = await tx.execute(statement)
        except IntegrityError as exc:
            if isinstance(exc.orig, (ForeignKeyViolation, RestrictViolation)):
                raise InvalidRateError("Тариф используется в аренде") from exc
            raise
        return result.scalar_one_or_none() is not None


def _is_active_name_conflict(exc: IntegrityError) -> bool:
    return (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.constraint_name == "uq_rates_name_active"
    )
