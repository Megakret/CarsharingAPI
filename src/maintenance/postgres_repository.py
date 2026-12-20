from datetime import datetime

from sqlalchemy import case, exists, func, insert, or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from src.generated.schemas import Reason, State
from src.maintenance.repository import (
    MaintenanceCandidate,
    MaintenanceConflictError,
    MaintenanceRepository,
)
from src.tables.tables import vehicles, vehicle_states, vehicle_status_history


def _maintenance_due(due_before: datetime) -> ColumnElement[bool]:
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
    return func.coalesce(last_completed, first_seen) <= due_before


class PostgresMaintenanceRepository(MaintenanceRepository):
    async def is_due(
        self, tx: AsyncConnection, car_id: int, *, due_before: datetime
    ) -> bool:
        result = await tx.execute(
            select(exists().where(vehicles.c.id == car_id, _maintenance_due(due_before)))
        )
        return bool(result.scalar_one())

    async def save_status(
        self,
        tx: AsyncConnection,
        car_id: int,
        state: State,
        changed_at: datetime,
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
                raise MaintenanceConflictError(str(exc.orig).splitlines()[0]) from exc
            raise

    async def set_repair_requirement(
        self, tx: AsyncConnection, car_id: int, require_repair: bool
    ) -> None:
        await tx.execute(
            update(vehicles)
            .where(vehicles.c.id == car_id)
            .values(require_repair=require_repair)
        )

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
        maintenance_needed = or_(
            vehicles.c.require_repair.is_(True),
            _maintenance_due(due_before),
        )
        result = await tx.execute(
            select(
                vehicles.c.id,
                case(
                    (maintenance_needed, Reason.maintenance.value),
                    else_=Reason.refuel.value,
                ).label("reason"),
            )
            .outerjoin(vehicle_states, vehicle_states.c.vehicle_id == vehicles.c.id)
            .where(
                or_(
                    maintenance_needed,
                    vehicle_states.c.fuel_level <= fuel_threshold,
                    vehicle_states.c.battery_level <= battery_threshold,
                )
            )
            .order_by(vehicles.c.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            MaintenanceCandidate(car_id=row["id"], reason=Reason(row["reason"]))
            for row in result.mappings()
        ]
