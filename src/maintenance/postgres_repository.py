from datetime import datetime

from sqlalchemy import case, func, insert, or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import Reason, State
from src.maintenance.repository import (
    MaintenanceCandidate,
    MaintenanceConflictError,
    MaintenanceRepository,
)
from src.tables.tables import vehicles, vehicle_states, vehicle_status_history


class PostgresMaintenanceRepository(MaintenanceRepository):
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
                raise MaintenanceConflictError(str(exc.orig).splitlines()[0]) from exc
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
    ) -> list[MaintenanceCandidate]:
        result = await tx.execute(
            select(
                vehicles.c.id,
                case(
                    (vehicles.c.needs_maintenance.is_(True), Reason.maintenance.value),
                    else_=Reason.refuel.value,
                ).label("reason"),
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
            MaintenanceCandidate(car_id=row["id"], reason=Reason(row["reason"]))
            for row in result.mappings()
        ]
