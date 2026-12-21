"""Интеграционные тесты сервиса команд на реальной БД.

Каждый тест выполняется внутри явной транзакции, которая в конце всегда
откатывается (rollback), поэтому база остаётся неизменной. Фикстуры
(тех. класс → модель → автомобиль → команды) вставляются прямо в транзакцию
теста через SQLAlchemy Core.

Идентификаторы фикстур не задаются явно (используется autoincrement), а
строковые UNIQUE-поля (`code`, `registration_number`) генерируются случайно,
чтобы тесты не конфликтовали с уже загруженными seed-данными и не блокировались
на чужих незакоммиченных строках.

Для запуска нужен поднятый PostgreSQL с применёнными миграциями
(`alembic upgrade head`).
"""

import unittest
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import CarNotFoundError
from src.commands.postgres_repository import PostgresCommandsRepository
from src.commands.repository import CommandNotFoundError
from src.commands.service import CommandsService
from src.config.config import SETTINGS
from src.generated.schemas import Status1, Status2, Type
from src.tables.tables import (
    EnergyType,
    FuelType,
    models,
    technical_classes,
    vehicle_commands,
    vehicles,
)


def _value_of(value: Any) -> str:
    """Вернуть строковое значение enum-колонки (слой БД может отдать enum или str)."""
    return value.value if hasattr(value, "value") else str(value)


class CommandsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        # Свежий engine на каждый тест: IsolatedAsyncioTestCase создаёт новый
        # event loop, поэтому глобальный пул переиспользовать нельзя.
        self._engine = create_async_engine(SETTINGS.migration_url, pool_pre_ping=True)
        self.service = CommandsService(
            PostgresCommandsRepository(), PostgresCarsRepository()
        )
        self._model_id: int | None = None

    async def asyncTearDown(self) -> None:
        await self._engine.dispose()

    async def _run(self, fn: Callable[[AsyncConnection], Awaitable[Any]]) -> Any:
        async with self._engine.connect() as conn:
            try:
                result = await fn(conn)
            except BaseException:
                # Откатываем и при KeyboardInterrupt/SystemExit, а не только Exception.
                await conn.rollback()
                raise
            else:
                await conn.rollback()
            return result

    async def _seed_base(self, tx: AsyncConnection) -> None:
        tech_class_id = (
            await tx.execute(
                insert(technical_classes)
                .values(code=f"TC{uuid.uuid4().hex[:8]}", name="Тестовый класс")
                .returning(technical_classes.c.id)
            )
        ).scalar_one()
        self._model_id = (
            await tx.execute(
                insert(models)
                .values(
                    technical_class_id=tech_class_id,
                    brand="Kia",
                    body_type="sedan",
                    energy_type=EnergyType.fuel,
                    fuel_type=FuelType.petrol,
                    engine_power=100,
                    engine_displacement=1600,
                    transmission_type="auto",
                    seat_count=5,
                    base_price=100,
                    name="Rio",
                )
                .returning(models.c.id)
            )
        ).scalar_one()

    async def _insert_vehicle(self, tx: AsyncConnection) -> int:
        assert self._model_id is not None
        return (
            await tx.execute(
                insert(vehicles)
                .values(
                    registration_number=f"R{uuid.uuid4().hex[:8]}",
                    require_repair=False,
                    model_id=self._model_id,
                )
                .returning(vehicles.c.id)
            )
        ).scalar_one()

    async def _command_status(self, tx: AsyncConnection, command_id: int) -> str:
        result = await tx.execute(
            select(vehicle_commands.c.status).where(
                vehicle_commands.c.id == command_id
            )
        )
        return _value_of(result.scalar_one())

    async def test_get_commands_returns_newest_pending_by_created_at(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            now = datetime.now(timezone.utc)
            # У «новейшей по created_at» команды меньший id, у «старой» — больший.
            newer = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=now - timedelta(minutes=1),
            )
            await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.lock,
                created_at=now - timedelta(minutes=10),
            )

            response = await self.service.get_commands(tx, vehicle_id)

            self.assertEqual(len(response.commands), 1)
            self.assertEqual(response.commands[0].id, float(newer))
            self.assertEqual(response.commands[0].type, Type.unlock)

        await self._run(scenario)

    async def test_get_commands_returns_empty_when_no_pending(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=datetime.now(timezone.utc),
            )
            await self.service.ack_command(tx, vehicle_id, command_id, Status2.executed)

            response = await self.service.get_commands(tx, vehicle_id)

            self.assertEqual(response.commands, [])

        await self._run(scenario)

    async def test_get_commands_excludes_expired_pending(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            now = datetime.now(timezone.utc)
            await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=now - timedelta(minutes=5),
                expires_at=now - timedelta(minutes=1),
            )

            response = await self.service.get_commands(tx, vehicle_id)

            self.assertEqual(response.commands, [])

        await self._run(scenario)

    async def test_get_commands_missing_car_raises_not_found(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            with self.assertRaises(CarNotFoundError):
                await self.service.get_commands(tx, 999)

        await self._run(scenario)

    async def test_ack_marks_executed_and_clears_pending(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=datetime.now(timezone.utc),
            )

            await self.service.ack_command(tx, vehicle_id, command_id, Status2.executed)

            self.assertEqual(await self._command_status(tx, command_id), "executed")
            response = await self.service.get_commands(tx, vehicle_id)
            self.assertEqual(response.commands, [])

        await self._run(scenario)

    async def test_ack_marks_failed(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.lock,
                created_at=datetime.now(timezone.utc),
            )

            await self.service.ack_command(tx, vehicle_id, command_id, Status2.failed)

            self.assertEqual(await self._command_status(tx, command_id), "failed")

        await self._run(scenario)

    async def test_ack_is_idempotent(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=datetime.now(timezone.utc),
            )
            await self.service.ack_command(tx, vehicle_id, command_id, Status2.executed)

            await self.service.ack_command(tx, vehicle_id, command_id, Status2.executed)

            self.assertEqual(await self._command_status(tx, command_id), "executed")

        await self._run(scenario)

    async def test_ack_ignores_status_mismatch_after_terminal(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=datetime.now(timezone.utc),
            )
            await self.service.ack_command(tx, vehicle_id, command_id, Status2.executed)

            await self.service.ack_command(tx, vehicle_id, command_id, Status2.failed)

            self.assertEqual(await self._command_status(tx, command_id), "executed")

        await self._run(scenario)

    async def test_ack_unknown_command_raises_not_found(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            with self.assertRaises(CommandNotFoundError):
                await self.service.ack_command(tx, 1, 999, Status2.executed)

        await self._run(scenario)

    async def test_ack_command_for_other_car_raises_not_found(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)
            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.unlock,
                created_at=datetime.now(timezone.utc),
            )

            with self.assertRaises(CommandNotFoundError):
                await self.service.ack_command(tx, vehicle_id + 1, command_id, Status2.executed)

        await self._run(scenario)

    async def test_create_command_returns_pending_command(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self._seed_base(tx)
            vehicle_id = await self._insert_vehicle(tx)

            command_id = await self.service.create_command(
                tx,
                vehicle_id=vehicle_id,
                type=Type.lock,
                created_at=datetime.now(timezone.utc),
            )

            self.assertIsInstance(command_id, int)
            self.assertEqual(await self._command_status(tx, command_id), "pending")
            response = await self.service.get_commands(tx, vehicle_id)
            self.assertEqual(len(response.commands), 1)
            self.assertEqual(response.commands[0].type, Type.lock)
            self.assertEqual(response.commands[0].status, Status1.pending)

        await self._run(scenario)
