from psycopg.errors import ForeignKeyViolation, RestrictViolation, UniqueViolation
from sqlalchemy import and_, case, delete, func, insert, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BillingUnit, Rate
from src.money import kopecks_to_rubles, rubles_to_kopecks
from src.rates.repository import InvalidRateError, RatesRepository
from src.tables.tables import rates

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
        statement = select(*_rate_fields).where(rates.c.id > 0).order_by(rates.c.id)
        if rate_name is not None:
            statement = statement.where(rates.c.name == rate_name)
        if billing_unit is not None:
            statement = statement.where(rates.c.billing_unit == billing_unit.value)
        rows = (await tx.execute(statement)).mappings()
        return [_rate_from_row(row) for row in rows]

    async def get_by_id(self, tx: AsyncConnection, rate_id: int) -> Rate | None:
        statement = select(*_rate_fields).where(rates.c.id == rate_id)
        row = (await tx.execute(statement)).mappings().one_or_none()
        return _rate_from_row(row) if row is not None else None

    async def create(self, tx: AsyncConnection, rate: Rate) -> Rate:
        statement = (
            insert(rates)
            .values(
                name=rate.name,
                billing_unit=rate.billing_unit.value,
                # API присылает копейки, в БД храним рубли с точностью до копейки.
                cost_per_unit=kopecks_to_rubles(rate.cost_per_unit),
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
        return _rate_from_row(row)

    async def update(self, tx: AsyncConnection, rate_id: int, rate: Rate) -> bool:
        statement = (
            update(rates)
            .where(rates.c.id == rate_id)
            .values(
                name=rate.name,
                billing_unit=rate.billing_unit.value,
                cost_per_unit=kopecks_to_rubles(rate.cost_per_unit),
            )
            .returning(rates.c.id)
        )
        if rate.is_active:
            statement = statement.values(
                active_from=case((_is_active, rates.c.active_from), else_=func.now()),
                active_to=None,
            )
        else:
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
        statement = delete(rates).where(rates.c.id == rate_id).returning(rates.c.id)
        try:
            result = await tx.execute(statement)
        except IntegrityError as exc:
            if isinstance(exc.orig, (ForeignKeyViolation, RestrictViolation)):
                raise InvalidRateError("Тариф используется в аренде") from exc
            raise
        return result.scalar_one_or_none() is not None


def _rate_from_row(row: RowMapping) -> Rate:
    data = dict(row)
    data["cost_per_unit"] = rubles_to_kopecks(row["cost_per_unit"])
    return Rate.model_validate(data)


def _is_active_name_conflict(exc: IntegrityError) -> bool:
    return (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.constraint_name == "uq_rates_name_active"
    )
