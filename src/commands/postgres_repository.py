from datetime import datetime
from enum import Enum

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from src.commands.repository import CommandRecord, CommandsRepository
from src.generated.schemas import CarCommand, Status1, Type
from src.tables.tables import CommandStatus, CommandType, vehicle_commands


def _enum_value(value: object) -> str:
    """Вернуть строковое значение enum-колонки (слой БД может отдать и enum, и str)."""
    return value.value if isinstance(value, Enum) else str(value)


class PostgresCommandsRepository(CommandsRepository):
    async def supersede_pending(
        self, tx: AsyncConnection, car_id: int, changed_at: datetime
    ) -> None:
        await tx.execute(
            update(vehicle_commands)
            .where(
                vehicle_commands.c.vehicle_id == car_id,
                vehicle_commands.c.status == CommandStatus.pending.value,
            )
            .values(status=CommandStatus.failed.value, acknowledged_at=changed_at)
        )

    async def get_latest_pending(
        self, tx: AsyncConnection, car_id: int
    ) -> CarCommand | None:
        result = await tx.execute(
            select(
                vehicle_commands.c.id,
                vehicle_commands.c.type,
                vehicle_commands.c.status,
                vehicle_commands.c.created_at,
                vehicle_commands.c.expires_at,
            )
            .where(
                vehicle_commands.c.vehicle_id == car_id,
                vehicle_commands.c.status == CommandStatus.pending.value,
                (
                    vehicle_commands.c.expires_at.is_(None)
                    | (vehicle_commands.c.expires_at > func.now())
                ),
            )
            .order_by(
                vehicle_commands.c.created_at.desc(),
                vehicle_commands.c.id.desc(),
            )
            .limit(1)
        )
        row = result.mappings().one_or_none()
        if row is None:
            return None
        return CarCommand(
            id=float(row["id"]),
            type=Type(_enum_value(row["type"])),
            status=Status1(_enum_value(row["status"])),
            created_at=row["created_at"],
            expires_at=row["expires_at"],
        )

    async def get_by_id(
        self, tx: AsyncConnection, command_id: int
    ) -> CommandRecord | None:
        result = await tx.execute(
            select(
                vehicle_commands.c.id,
                vehicle_commands.c.vehicle_id,
                vehicle_commands.c.status,
            ).where(vehicle_commands.c.id == command_id)
        )
        row = result.mappings().one_or_none()
        if row is None:
            return None
        return CommandRecord(
            id=row["id"],
            vehicle_id=row["vehicle_id"],
            status=CommandStatus(_enum_value(row["status"])),
        )

    async def mark_acked(
        self, tx: AsyncConnection, command_id: int, status: CommandStatus
    ) -> None:
        await tx.execute(
            update(vehicle_commands)
            .where(
                vehicle_commands.c.id == command_id,
                vehicle_commands.c.status == CommandStatus.pending.value,
            )
            .values(status=status.value, acknowledged_at=func.now())
        )

    async def create_command(
        self,
        tx: AsyncConnection,
        *,
        vehicle_id: int,
        type: CommandType,
        created_at: datetime,
        expires_at: datetime | None,
    ) -> int:
        result = await tx.execute(
            insert(vehicle_commands)
            .values(
                vehicle_id=vehicle_id,
                type=type.value,
                status=CommandStatus.pending.value,
                created_at=created_at,
                expires_at=expires_at,
            )
            .returning(vehicle_commands.c.id)
        )
        return result.scalar_one()
