from decimal import Decimal
from enum import Enum
from typing import Any

from sqlalchemy import case, exists, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select
from sqlalchemy.sql.selectable import Exists, ScalarSelect

from src.cars.repository import (
    CarDetailsRecord,
    CarsRepository,
    VehicleSnapshot,
)
from src.generated.schemas import (
    BoundingBox,
    Car,
    CarModel,
    CarState,
    CarWriteRequest,
    Coordinates,
    State,
)
from src.tables.tables import (
    EnergyType,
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


def has_active_rent() -> Exists:
    return exists().where(
        rent_sessions.c.vehicle_id == vehicles.c.id,
        rent_sessions.c.end_time.is_(None),
    )


def select_cars() -> Select[int, Decimal, str, str, bool]:
    return (
        select(
            vehicles.c.id,
            models.c.base_price.label("start_cost"),
            models.c.brand,
            models.c.name.label("model_name"),
            vehicles.c.require_repair,
        )
        .join(models, models.c.id == vehicles.c.model_id)
        .where(vehicles.c.deleted_at.is_(None))
    )


def car_from_row(row: RowMapping) -> Car:
    return Car(
        id=row["id"],
        start_cost=row["start_cost"],
        brand=row["brand"],
        model_name=row["model_name"],
        require_repair=row["require_repair"],
    )


class PostgresCarsRepository(CarsRepository):
    async def create(self, tx: AsyncConnection, car: CarWriteRequest) -> int:
        statement = (
            insert(vehicles)
            .values(model_id=car.model_id, registration_number=car.registration_number)
            .returning(vehicles.c.id)
        )
        result = await tx.execute(statement)
        return result.scalar_one()

    async def update(
        self, tx: AsyncConnection, car_id: int, car: CarWriteRequest
    ) -> bool:
        statement = (
            update(vehicles)
            .where(vehicles.c.id == car_id, vehicles.c.deleted_at.is_(None))
            .values(model_id=car.model_id, registration_number=car.registration_number)
            .returning(vehicles.c.id)
        )
        result = await tx.execute(statement)
        if result.scalar_one_or_none() is None:
            return False

        # При смене модели сбрасываем только показания, несовместимые с новым двигателем.
        is_electric = models.c.energy_type == EnergyType.electric
        is_fuel = models.c.energy_type == EnergyType.fuel
        await tx.execute(
            update(vehicle_states)
            .where(
                vehicle_states.c.vehicle_id == car_id,
                vehicles.c.id == vehicle_states.c.vehicle_id,
                models.c.id == vehicles.c.model_id,
                or_(
                    is_electric & vehicle_states.c.fuel_level.is_not(None),
                    is_fuel & vehicle_states.c.battery_level.is_not(None),
                ),
            )
            .values(
                fuel_level=case((is_electric, None), else_=vehicle_states.c.fuel_level),
                battery_level=case((is_fuel, None), else_=vehicle_states.c.battery_level),
            )
        )
        return True

    async def archive(self, tx: AsyncConnection, car_id: int) -> None:
        await tx.execute(
            update(vehicles)
            .where(vehicles.c.id == car_id)
            .values(deleted_at=func.statement_timestamp())
        )

    async def get_by_id(self, tx: AsyncConnection, car_id: int) -> Car | None:
        result = await tx.execute(select_cars().where(vehicles.c.id == car_id))
        row = result.mappings().one_or_none()
        return car_from_row(row) if row is not None else None

    async def get_details(self, tx: AsyncConnection, car_id: int) -> CarDetailsRecord | None:
        statement = (
            select_cars()
            .add_columns(
                models.c.energy_type,
                vehicle_states.c.mileage,
                vehicle_states.c.fuel_level,
                vehicle_states.c.battery_level,
            )
            .outerjoin(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(vehicles.c.id == car_id)
        )
        row = (await tx.execute(statement)).mappings().one_or_none()
        if row is None:
            return None
        return CarDetailsRecord(
            car=car_from_row(row),
            energy_type=EnergyType(row["energy_type"]),
            mileage=row["mileage"],
            fuel_reserve=row["fuel_level"],
            battery_level=row["battery_level"],
        )

    async def get_by_ids(
        self, tx: AsyncConnection, car_ids: list[int]
    ) -> list[Car]:
        if not car_ids:
            return []
        result = await tx.execute(select_cars().where(vehicles.c.id.in_(car_ids)))
        return [car_from_row(row) for row in result.mappings()]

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
            select_cars()
            .add_columns(vehicle_states.c.latitude, vehicle_states.c.longitude)
            .join(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(
                vehicle_states.c.latitude >= bounding_box.min_latitude,
                vehicle_states.c.latitude <= bounding_box.max_latitude,
                vehicle_states.c.longitude >= bounding_box.min_longitude,
                vehicle_states.c.longitude <= bounding_box.max_longitude,
                _current_status() == State.available.value,
                ~has_active_rent(),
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
                car=car_from_row(row),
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
            .where(vehicles.c.id == car_id, vehicles.c.deleted_at.is_(None))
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
                has_active_rent().label("is_rented"),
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
