from datetime import datetime

from sqlalchemy import exists, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from src.cars.postgres_repository import car_from_row
from src.generated.schemas import Car1, Reason, State
from src.maintenance.repository import (
    MaintenanceConflictError,
    MaintenanceRepository,
)
from src.tables.tables import (
    cars_requiring_maintenance_mv,
    vehicles,
    vehicle_status_history,
)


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

    async def refresh_maintenance_view(self, tx: AsyncConnection) -> None:
        # Вызывается на отдельном autocommit-соединении после коммита мутации:
        # REFRESH ... CONCURRENTLY нельзя выполнять внутри транзакции.
        await tx.execute(
            text(
                "REFRESH MATERIALIZED VIEW CONCURRENTLY"
                " cars_requiring_maintenance_mv"
            )
        )

    async def get_maintenance(
        self,
        tx: AsyncConnection,
        *,
        due_before: datetime,
        fuel_threshold: int,
        battery_threshold: int,
        is_rented: bool | None,
        model_name: str | None,
        reason: Reason | None,
        limit: int,
        offset: int,
    ) -> list[Car1]:
        # Список машин для ТО читается из материализованного представления,
        # которое pg_cron обновляет дважды в сутки. Пороги и интервал зашиты
        # в само представление; параметры due_before/fuel_threshold/
        # battery_threshold сохранены для совместимости интерфейса, но не
        # влияют на результат.
        del due_before, fuel_threshold, battery_threshold
        statement = select(
            cars_requiring_maintenance_mv.c.id,
            cars_requiring_maintenance_mv.c.start_cost,
            cars_requiring_maintenance_mv.c.brand,
            cars_requiring_maintenance_mv.c.model_name,
            cars_requiring_maintenance_mv.c.require_repair,
            cars_requiring_maintenance_mv.c.reason,
            cars_requiring_maintenance_mv.c.is_rented,
        )
        if is_rented is not None:
            statement = statement.where(
                cars_requiring_maintenance_mv.c.is_rented.is_(is_rented)
            )
        if model_name is not None:
            statement = statement.where(
                cars_requiring_maintenance_mv.c.model_name.icontains(
                    model_name, autoescape=True
                )
            )
        if reason is not None:
            statement = statement.where(
                cars_requiring_maintenance_mv.c.reason == reason.value
            )

        result = await tx.execute(
            statement.order_by(cars_requiring_maintenance_mv.c.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            Car1(
                car=car_from_row(row),
                reason=Reason(row["reason"]),
                is_rented=row["is_rented"],
            )
            for row in result.mappings()
        ]
