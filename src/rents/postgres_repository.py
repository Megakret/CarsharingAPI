from datetime import datetime

from sqlalchemy import exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.rents.repository import (
    RentalRate,
    RentConflictError,
    RentRecord,
    RentsRepository,
)
from src.tables.geo import Geometry
from src.tables.tables import (
    driver_licenses,
    models,
    parking_lots,
    passports,
    rates,
    rent_sessions,
    users,
    vehicles,
    vehicle_states,
)


class PostgresRentsRepository(RentsRepository):
    async def lock_user(self, tx: AsyncConnection, user_id: int) -> bool:
        # NO KEY UPDATE сериализует аренды и не блокирует проверки внешних ключей.
        result = await tx.execute(
            select(users.c.id)
            .where(users.c.id == user_id)
            .with_for_update(key_share=True)
        )
        return result.scalar_one_or_none() is not None

    async def lock_documents(self, tx: AsyncConnection, user_id: int) -> None:
        for document in (passports, driver_licenses):
            await tx.execute(
                select(document.c.user_id)
                .where(document.c.user_id == user_id)
                .with_for_update(read=True)
            )

    async def is_car_on_parking(self, tx: AsyncConnection, car_id: int) -> bool:
        result = await tx.execute(
            select(
                exists().where(
                    vehicle_states.c.vehicle_id == car_id,
                    parking_lots.c.boundary.is_not(None),
                    func.ST_Covers(
                        parking_lots.c.boundary.cast(Geometry()),
                        vehicle_states.c.location.cast(Geometry()),
                    ),
                )
            )
        )
        return bool(result.scalar_one())

    async def current_time(self, tx: AsyncConnection) -> datetime:
        result = await tx.execute(select(func.statement_timestamp()))
        return result.scalar_one()

    async def has_active_rent(self, tx: AsyncConnection, user_id: int) -> bool:
        result = await tx.execute(
            select(
                exists().where(
                    rent_sessions.c.user_id == user_id,
                    rent_sessions.c.end_time.is_(None),
                )
            )
        )
        return bool(result.scalar_one())

    async def lock_rate(self, tx: AsyncConnection, rate_id: int) -> RentalRate | None:
        result = await tx.execute(
            select(rates.c.id).where(rates.c.id == rate_id).with_for_update(read=True)
        )
        if result.scalar_one_or_none() is None:
            return None
        result = await tx.execute(
            select(
                (
                    (rates.c.active_from <= func.statement_timestamp())
                    & or_(
                        rates.c.active_to.is_(None),
                        rates.c.active_to > func.statement_timestamp(),
                    )
                ).label("is_active"),
                func.statement_timestamp().label("checked_at"),
            ).where(rates.c.id == rate_id)
        )
        row = result.mappings().one()
        return RentalRate(is_active=row["is_active"], checked_at=row["checked_at"])

    async def get_by_id(self, tx: AsyncConnection, rent_id: int) -> RentRecord | None:
        result = await tx.execute(
            select(rent_sessions).where(rent_sessions.c.id == rent_id)
        )
        row = result.mappings().one_or_none()
        return RentRecord(**row) if row is not None else None

    async def create(
        self,
        tx: AsyncConnection,
        *,
        car_id: int,
        user_id: int,
        rate_id: int,
        started_at: datetime,
    ) -> RentRecord:
        start_price = (
            select(models.c.base_price)
            .join(vehicles, vehicles.c.model_id == models.c.id)
            .where(vehicles.c.id == car_id)
            .scalar_subquery()
        )
        try:
            result = await tx.execute(
                insert(rent_sessions)
                .values(
                    vehicle_id=car_id,
                    user_id=user_id,
                    rate_id=rate_id,
                    default_price=start_price,
                    start_time=started_at,
                )
                .returning(rent_sessions)
            )
        except IntegrityError as exc:
            constraint = getattr(
                getattr(exc.orig, "diag", None), "constraint_name", None
            )
            if constraint in {
                "uq_rent_sessions_active_user",
                "uq_rent_sessions_active_vehicle",
                "excl_rent_sessions_no_overlap",
            }:
                raise RentConflictError(
                    "Автомобиль или пользователь уже в аренде"
                ) from exc
            raise
        return RentRecord(**result.mappings().one())

    async def finish(
        self, tx: AsyncConnection, rent_id: int, finished_at: datetime
    ) -> None:
        await tx.execute(
            update(rent_sessions)
            .where(rent_sessions.c.id == rent_id, rent_sessions.c.end_time.is_(None))
            .values(end_time=finished_at)
        )
