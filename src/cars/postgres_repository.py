from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import case, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select
from sqlalchemy.sql.selectable import Exists, ScalarSelect

from src.cars.repository import (
    CarConflictError,
    CarsRepository,
    InvalidCarDataError,
    VehicleSnapshot,
)
from src.generated.schemas import (
    BoundingBox,
    Car,
    Car1,
    CarModel,
    CarState,
    Coordinates,
    Reason,
    State,
)
from src.tables.tables import (
    models,
    rent_sessions,
    vehicles,
    vehicle_states,
    vehicle_status_history,
)


def _current_status() -> ScalarSelect[Any]:
    return (
        select(vehicle_status_history.c.status)
        .where(
            vehicle_status_history.c.vehicle_id == vehicles.c.id,
            vehicle_status_history.c.active_to.is_(None),
            vehicle_status_history.c.active_from <= func.statement_timestamp(),
        )
        .order_by(vehicle_status_history.c.active_from.desc())
        .limit(1)
        .correlate(vehicles)
        .scalar_subquery()
    )


def _active_rent() -> Exists:
    return exists().where(
        rent_sessions.c.vehicle_id == vehicles.c.id,
        rent_sessions.c.end_time.is_(None),
    )


def _car_query() -> Select[Any]:
    return select(
        vehicles.c.id,
        models.c.base_price.label("start_cost"),
        models.c.brand,
        models.c.name.label("model_name"),
        vehicles.c.needs_maintenance,
    ).join(models, models.c.id == vehicles.c.model_id)


def _car(row: RowMapping) -> Car:
    return Car(
        id=row["id"],
        start_cost=row["start_cost"],
        brand=row["brand"],
        model_name=row["model_name"],
        needs_maintenance=row["needs_maintenance"],
    )


class PostgresCarsRepository(CarsRepository):
    async def get_by_id(self, tx: AsyncConnection, car_id: int) -> Car | None:
        result = await tx.execute(_car_query().where(vehicles.c.id == car_id))
        row = result.mappings().one_or_none()
        return _car(row) if row is not None else None

    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        model_name: str | None,
        limit: int,
        offset: int,
    ) -> list[CarModel]:
        center_latitude = (bounding_box.min_latitude + bounding_box.max_latitude) / 2
        center_longitude = (bounding_box.min_longitude + bounding_box.max_longitude) / 2
        latitude = func.radians(vehicle_states.c.latitude)
        longitude = func.radians(vehicle_states.c.longitude)
        center_lat = func.radians(center_latitude)
        center_lon = func.radians(center_longitude)
        cosine = (
            func.sin(latitude) * func.sin(center_lat)
            + func.cos(latitude) * func.cos(center_lat) * func.cos(longitude - center_lon)
        )
        distance = func.acos(func.least(1.0, func.greatest(-1.0, cosine)))
        query = (
            _car_query()
            .add_columns(vehicle_states.c.latitude, vehicle_states.c.longitude)
            .join(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(
                vehicle_states.c.latitude >= bounding_box.min_latitude,
                vehicle_states.c.latitude <= bounding_box.max_latitude,
                vehicle_states.c.longitude >= bounding_box.min_longitude,
                vehicle_states.c.longitude <= bounding_box.max_longitude,
                _current_status() == State.available.value,
                ~_active_rent(),
            )
            .order_by(distance, vehicles.c.id)
            .limit(limit)
            .offset(offset)
        )
        if model_name is not None:
            query = query.where(models.c.name.icontains(model_name, autoescape=True))
        result = await tx.execute(query)
        return [
            CarModel(
                car=_car(row),
                coordinates=Coordinates(
                    latitude=row["latitude"], longitude=row["longitude"]
                ),
            )
            for row in result.mappings()
        ]

    async def get_for_update(
        self, tx: AsyncConnection, car_id: int
    ) -> VehicleSnapshot | None:
        locked_id = await tx.execute(
            select(vehicles.c.id)
            .where(vehicles.c.id == car_id)
            .with_for_update()
        )
        if locked_id.scalar_one_or_none() is None:
            return None
        # После ожидания блокировки читаем состояние отдельным запросом.
        result = await tx.execute(
            select(
                models.c.energy_type,
                vehicle_states.c.mileage,
                _current_status().label("current_status"),
                _active_rent().label("is_rented"),
            )
            .select_from(vehicles)
            .join(models, models.c.id == vehicles.c.model_id)
            .outerjoin(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(vehicles.c.id == car_id)
        )
        row = result.mappings().one()
        energy_type = row["energy_type"]
        current_status = row["current_status"]
        return VehicleSnapshot(
            energy_type=(energy_type.value if isinstance(energy_type, Enum) else energy_type),
            mileage=row["mileage"],
            status=(
                State(current_status.value if isinstance(current_status, Enum) else current_status)
                if current_status is not None
                else None
            ),
            is_rented=row["is_rented"],
        )

    async def save_state(
        self, tx: AsyncConnection, car_id: int, state: CarState
    ) -> None:
        values: dict[str, Any] = {
            "vehicle_id": car_id,
            "latitude": state.location.latitude,
            "longitude": state.location.longitude,
            "mileage": state.mileage,
        }
        # Пропущенные поля сохраняются; null очищает значение.
        if "fuel_reserve" in state.model_fields_set:
            values["fuel_level"] = state.fuel_reserve
        if "battery_level" in state.model_fields_set:
            values["battery_level"] = state.battery_level
        statement = pg_insert(vehicle_states).values(**values)
        try:
            await tx.execute(
                statement.on_conflict_do_update(
                    index_elements=[vehicle_states.c.vehicle_id],
                    set_={
                        name: statement.excluded[name]
                        for name in values
                        if name != "vehicle_id"
                    },
                )
            )
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "P0001":
                raise InvalidCarDataError(str(exc.orig).splitlines()[0]) from exc
            raise

    async def save_status(
        self,
        tx: AsyncConnection,
        car_id: int,
        state: State,
        changed_at: datetime,
        *,
        needs_maintenance: bool | None,
    ) -> None:
        await tx.execute(
            update(vehicle_status_history)
            .where(
                vehicle_status_history.c.vehicle_id == car_id,
                vehicle_status_history.c.active_to.is_(None),
            )
            .values(active_to=changed_at)
        )
        try:
            await tx.execute(
                insert(vehicle_status_history).values(
                    vehicle_id=car_id, status=state.value, active_from=changed_at
                )
            )
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "P0001":
                raise CarConflictError(str(exc.orig).splitlines()[0]) from exc
            raise
        if needs_maintenance is not None:
            await tx.execute(
                update(vehicles)
                .where(vehicles.c.id == car_id)
                .values(needs_maintenance=needs_maintenance)
            )

    async def refresh_maintenance_flags(
        self,
        tx: AsyncConnection,
        due_before: datetime,
        *,
        car_id: int | None = None,
    ) -> None:
        last_completed = (
            select(func.max(vehicle_status_history.c.active_to))
            .where(
                vehicle_status_history.c.vehicle_id == vehicles.c.id,
                vehicle_status_history.c.status == State.on_maintenance.value,
                vehicle_status_history.c.active_to.is_not(None),
                vehicle_status_history.c.active_to <= func.statement_timestamp(),
            )
            .correlate(vehicles)
            .scalar_subquery()
        )
        first_seen = (
            select(func.min(vehicle_status_history.c.active_from))
            .where(vehicle_status_history.c.vehicle_id == vehicles.c.id)
            .correlate(vehicles)
            .scalar_subquery()
        )
        conditions = (
            vehicles.c.needs_maintenance.is_(False),
            func.coalesce(last_completed, first_seen) <= due_before,
        )
        query = (
            select(vehicles.c.id)
            .where(*conditions)
            .order_by(vehicles.c.id)
            .with_for_update()
        )
        if car_id is not None:
            query = query.where(vehicles.c.id == car_id)
        result = await tx.execute(query)
        car_ids = result.scalars().all()
        if not car_ids:
            return
        # Пока ждали блокировку, ТО могли завершить.
        await tx.execute(
            update(vehicles)
            .where(vehicles.c.id.in_(car_ids), *conditions)
            .values(needs_maintenance=True)
        )

    async def get_maintenance(
        self,
        tx: AsyncConnection,
        *,
        fuel_threshold: int,
        battery_threshold: int,
        limit: int,
        offset: int,
    ) -> list[Car1]:
        result = await tx.execute(
            _car_query()
            .add_columns(
                case(
                    (vehicles.c.needs_maintenance.is_(True), Reason.maintenance.value),
                    else_=Reason.refuel.value,
                ).label("reason")
            )
            .outerjoin(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(
                or_(
                    vehicles.c.needs_maintenance.is_(True),
                    vehicle_states.c.fuel_level <= fuel_threshold,
                    vehicle_states.c.battery_level <= battery_threshold,
                )
            )
            .order_by(vehicles.c.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            Car1(car=_car(row), reason=Reason(row["reason"]))
            for row in result.mappings()
        ]
