import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import CarNotFoundError
from src.commands.postgres_repository import PostgresCommandsRepository
from src.commands.service import CommandsService
from src.config.config import SETTINGS
from src.generated.schemas import DocumentType, RentStartResponse, Status2, Type
from src.maintenance.postgres_repository import PostgresMaintenanceRepository
from src.rates.service import RateNotFoundError
from src.rents.postgres_repository import PostgresRentsRepository
from src.rents.repository import (
    InvalidRentError,
    RentAccessError,
    RentConflictError,
    RentNotFoundError,
)
from src.rents.service import RentsService
from src.tables.geo import geopoint, geopolygon
from src.tables.tables import (
    driver_licenses,
    models,
    parking_lots,
    passports,
    rates,
    rent_sessions,
    technical_classes,
    users,
    vehicle_commands,
    vehicle_states,
    vehicle_status_history,
    vehicles,
)
from src.users.postgres_repository import PostgresUsersRepository
from src.users.service import UsersService


class RentsFixture(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self._engine = engine
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        await self.tx.begin()
        self.addAsyncCleanup(self.tx.rollback)
        self.now = datetime.now(timezone.utc)
        self.repository = PostgresRentsRepository()
        cars = PostgresCarsRepository()
        self.commands = CommandsService(PostgresCommandsRepository(), cars)
        self.maintenance = PostgresMaintenanceRepository()
        self.users_repository = PostgresUsersRepository()
        self.service = RentsService(
            self.repository,
            cars,
            self.users_repository,
            self.maintenance,
            self.commands,
        )
        technical_class = (
            await self.tx.execute(
                insert(technical_classes)
                .values(code=uuid4().hex[:10], name="Rents test")
                .returning(technical_classes.c.id)
            )
        ).scalar_one()
        self.technical_class_id = technical_class
        self.model_id = (
            await self.tx.execute(
                insert(models)
                .values(
                    technical_class_id=technical_class,
                    brand="Kia",
                    name="Rio",
                    body_type="sedan",
                    energy_type="fuel",
                    fuel_type="petrol",
                    engine_power=100,
                    engine_displacement=1600,
                    transmission_type="automatic",
                    seat_count=5,
                    base_price=Decimal("123.45"),
                )
                .returning(models.c.id)
            )
        ).scalar_one()
        self.parking_id = (
            await self.tx.execute(
                insert(parking_lots)
                .values(
                    name="Rents test parking " + uuid4().hex,
                    address=None,
                    location=geopoint(55, 37),
                    boundary=geopolygon(
                        [(54.9, 36.9), (54.9, 37.1), (55.1, 37.1), (55.1, 36.9)]
                    ),
                )
                .returning(parking_lots.c.id)
            )
        ).scalar_one()
        self.user_id = await self._user()
        self.other_user_id = await self._user()
        self.car_id = await self._car()
        self.other_car_id = await self._car()
        self.rate_id = (
            await self.tx.execute(
                insert(rates)
                .values(
                    name="Rent test " + uuid4().hex,
                    billing_unit="minute",
                    cost_per_unit=1500,
                    active_from=self.now - timedelta(days=1),
                )
                .returning(rates.c.id)
            )
        ).scalar_one()

    async def _user(self) -> int:
        user_id = (
            await self.tx.execute(
                insert(users)
                .values(
                    email=uuid4().hex + "@example.test",
                    password_hash="unused",
                    role="user",
                )
                .returning(users.c.id)
            )
        ).scalar_one()
        digits = str(uuid4().int % 10**10).zfill(10)
        for table in (passports, driver_licenses):
            await self.tx.execute(
                insert(table).values(
                    user_id=user_id,
                    series=digits[:4],
                    number=digits[4:],
                    status="approved",
                    confirmed_at=self.now,
                )
            )
        return user_id

    async def _car(self) -> int:
        car_id = (
            await self.tx.execute(
                insert(vehicles)
                .values(
                    registration_number="R" + uuid4().hex[:8], model_id=self.model_id
                )
                .returning(vehicles.c.id)
            )
        ).scalar_one()
        await self.tx.execute(
            insert(vehicle_states).values(
                vehicle_id=car_id,
                location=geopoint(55, 37),
                mileage=100,
                fuel_level=50,
            )
        )
        await self.tx.execute(
            insert(vehicle_status_history).values(
                vehicle_id=car_id,
                status="available",
                active_from=self.now - timedelta(days=1),
            )
        )
        return car_id

    async def _start(self) -> RentStartResponse:
        return await self.service.start_rent(
            self.tx, self.car_id, self.user_id, self.rate_id
        )

    async def _command_types(self) -> list[str]:
        response = await self.commands.get_commands(self.tx, self.car_id)
        return [command.type.value for command in response.commands]


class RentsServiceTests(RentsFixture):
    async def test_rental_times_use_the_database_clock(self) -> None:
        before = await self.repository.current_time(self.tx)
        response = await self._start()
        after = await self.repository.current_time(self.tx)
        self.assertLessEqual(before, response.rent.start_time)
        self.assertLessEqual(response.rent.start_time, after)
        before_finish = after
        await self.service.finish_rent(
            self.tx, self.car_id, response.rent.rent_id, self.user_id
        )
        after_finish = await self.repository.current_time(self.tx)
        record = await self.repository.get_by_id(self.tx, response.rent.rent_id)
        assert record is not None and record.end_time is not None
        self.assertLessEqual(before_finish, record.end_time)
        self.assertLessEqual(record.end_time, after_finish)

    async def test_start_stores_decimal_price_and_unlock_command(self) -> None:
        response = await self._start()
        record = await self.repository.get_by_id(self.tx, response.rent.rent_id)
        assert record is not None
        self.assertEqual(record.default_price, Decimal("123.45"))
        self.assertEqual(record.vehicle_id, self.car_id)
        self.assertEqual(record.user_id, self.user_id)
        self.assertIsNone(record.end_time)
        self.assertIsInstance(response.rent.rent_id, int)
        self.assertEqual(await self._command_types(), ["unlock"])

    async def test_get_returns_own_active_rent(self) -> None:
        response = await self._start()
        rent = await self.service.get_rent(
            self.tx, self.car_id, response.rent.rent_id, self.user_id
        )
        self.assertEqual(rent, response.rent)

    async def test_unverified_documents_prevent_start(self) -> None:
        for table in (passports, driver_licenses):
            for value in ("pending", "rejected"):
                with self.subTest(table=table.name, status=value):
                    await self.tx.execute(
                        update(table)
                        .where(table.c.user_id == self.user_id)
                        .values(
                            status=value,
                            confirmed_at=None if value == "pending" else self.now,
                        )
                    )
                    with self.assertRaises(RentAccessError):
                        await self._start()
            await self.tx.execute(
                update(table)
                .where(table.c.user_id == self.user_id)
                .values(status="approved", confirmed_at=self.now)
            )
        self.assertFalse(await self.repository.has_active_rent(self.tx, self.user_id))
        self.assertEqual(await self._command_types(), [])

    async def test_missing_document_prevents_start(self) -> None:
        await self.tx.execute(
            delete(passports).where(passports.c.user_id == self.user_id)
        )
        with self.assertRaises(RentAccessError):
            await self._start()

    async def test_missing_user_prevents_start(self) -> None:
        with self.assertRaises(RentAccessError):
            await self.service.start_rent(self.tx, self.car_id, 2**63 - 1, self.rate_id)

    async def test_missing_car_prevents_start(self) -> None:
        with self.assertRaises(CarNotFoundError):
            await self.service.start_rent(
                self.tx, 2**31 - 1, self.user_id, self.rate_id
            )

    async def test_missing_rate_prevents_start(self) -> None:
        with self.assertRaises(RateNotFoundError):
            await self.service.start_rent(self.tx, self.car_id, self.user_id, 2**31 - 1)

    async def test_inactive_and_future_rates_prevent_start(self) -> None:
        await self.tx.execute(
            update(rates)
            .where(rates.c.id == self.rate_id)
            .values(active_to=self.now - timedelta(hours=1))
        )
        with self.assertRaises(InvalidRentError):
            await self._start()
        await self.tx.execute(
            update(rates)
            .where(rates.c.id == self.rate_id)
            .values(active_to=None, active_from=self.now + timedelta(days=1))
        )
        with self.assertRaises(InvalidRentError):
            await self._start()

    async def test_user_cannot_rent_two_cars(self) -> None:
        await self._start()
        with self.assertRaises(RentConflictError):
            await self.service.start_rent(
                self.tx, self.other_car_id, self.user_id, self.rate_id
            )

    async def test_car_cannot_have_two_renters(self) -> None:
        await self._start()
        with self.assertRaises(RentConflictError):
            await self.service.start_rent(
                self.tx, self.car_id, self.other_user_id, self.rate_id
            )

    async def test_repair_flag_prevents_start_without_changing_flag(self) -> None:
        await self.tx.execute(
            update(vehicles)
            .where(vehicles.c.id == self.car_id)
            .values(require_repair=True)
        )
        with self.assertRaises(RentConflictError):
            await self._start()
        self.assertIs(
            (
                await self.tx.execute(
                    select(vehicles.c.require_repair).where(
                        vehicles.c.id == self.car_id
                    )
                )
            ).scalar_one(),
            True,
        )

    async def test_maintenance_status_prevents_start(self) -> None:
        await self.tx.execute(
            update(vehicle_status_history)
            .where(vehicle_status_history.c.vehicle_id == self.car_id)
            .values(status="on_maintenance")
        )
        with self.assertRaises(RentConflictError):
            await self._start()

    async def test_car_without_readings_cannot_be_rented(self) -> None:
        await self.tx.execute(
            delete(vehicle_states).where(vehicle_states.c.vehicle_id == self.car_id)
        )
        with self.assertRaises(RentConflictError):
            await self._start()

    async def test_history_alone_prevents_overdue_car_rental(self) -> None:
        await self.tx.execute(
            update(vehicle_status_history)
            .where(vehicle_status_history.c.vehicle_id == self.car_id)
            .values(active_from=self.now - timedelta(days=366))
        )
        with self.assertRaises(RentConflictError):
            await self._start()
        self.assertIs(
            (
                await self.tx.execute(
                    select(vehicles.c.require_repair).where(
                        vehicles.c.id == self.car_id
                    )
                )
            ).scalar_one(),
            False,
        )

    async def test_maintenance_boundary_uses_last_completed_service(self) -> None:
        cutoff = self.now - timedelta(days=365)
        await self.tx.execute(
            delete(vehicle_status_history).where(
                vehicle_status_history.c.vehicle_id == self.car_id
            )
        )
        await self.tx.execute(
            insert(vehicle_status_history),
            [
                {
                    "vehicle_id": self.car_id,
                    "status": "on_maintenance",
                    "active_from": cutoff - timedelta(days=1),
                    "active_to": cutoff,
                },
                {
                    "vehicle_id": self.car_id,
                    "status": "available",
                    "active_from": cutoff,
                    "active_to": None,
                },
            ],
        )
        self.assertTrue(
            await self.maintenance.is_due(self.tx, self.car_id, due_before=cutoff)
        )
        self.assertFalse(
            await self.maintenance.is_due(
                self.tx, self.car_id, due_before=cutoff - timedelta(microseconds=1)
            )
        )
        await self.tx.execute(
            delete(vehicle_status_history).where(
                vehicle_status_history.c.vehicle_id == self.car_id
            )
        )
        await self.tx.execute(
            insert(vehicle_status_history),
            [
                {
                    "vehicle_id": self.car_id,
                    "status": "available",
                    "active_from": self.now - timedelta(days=500),
                    "active_to": self.now - timedelta(days=2),
                },
                {
                    "vehicle_id": self.car_id,
                    "status": "on_maintenance",
                    "active_from": self.now - timedelta(days=2),
                    "active_to": self.now - timedelta(days=1),
                },
                {
                    "vehicle_id": self.car_id,
                    "status": "available",
                    "active_from": self.now - timedelta(days=1),
                    "active_to": None,
                },
            ],
        )
        await self._start()

    async def test_foreign_rent_cannot_be_read_or_finished(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        for action in (self.service.get_rent, self.service.finish_rent):
            with self.assertRaises(RentAccessError):
                await action(self.tx, self.car_id, rent_id, self.other_user_id)
        record = await self.repository.get_by_id(self.tx, rent_id)
        assert record is not None
        self.assertIsNone(record.end_time)
        self.assertEqual(await self._command_types(), ["unlock"])

    async def test_missing_rent_and_wrong_car_are_not_found(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        for action in (self.service.get_rent, self.service.finish_rent):
            for car_id, target in (
                (self.other_car_id, rent_id),
                (self.car_id, 2**63 - 1),
            ):
                with self.assertRaises(RentNotFoundError):
                    await action(self.tx, car_id, target, self.user_id)

    async def test_finish_closes_rent_and_supersedes_unlock(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.tx.execute(
            update(vehicles)
            .where(vehicles.c.id == self.car_id)
            .values(require_repair=True)
        )
        response = await self.service.finish_rent(
            self.tx, self.car_id, rent_id, self.user_id
        )
        self.assertEqual(response.model_dump(), {})
        record = await self.repository.get_by_id(self.tx, rent_id)
        assert record is not None
        self.assertIsNotNone(record.end_time)
        self.assertEqual(await self._command_types(), ["lock"])
        row = (
            await self.tx.execute(
                select(
                    vehicle_commands.c.status, vehicle_commands.c.acknowledged_at
                ).where(
                    vehicle_commands.c.vehicle_id == self.car_id,
                    vehicle_commands.c.type == "unlock",
                )
            )
        ).one()
        self.assertEqual(row.status, "failed")
        self.assertIsNotNone(row.acknowledged_at)
        command = (await self.commands.get_commands(self.tx, self.car_id)).commands[0]
        await self.commands.ack_command(
            self.tx, self.car_id, int(command.id), Status2.executed
        )
        self.assertEqual(await self._command_types(), [])
        self.assertIs(
            (
                await self.tx.execute(
                    select(vehicles.c.require_repair).where(
                        vehicles.c.id == self.car_id
                    )
                )
            ).scalar_one(),
            True,
        )

    async def test_finish_requires_car_on_parking(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.tx.execute(
            update(vehicle_states)
            .where(vehicle_states.c.vehicle_id == self.car_id)
            .values(location=geopoint(56, 38))
        )

        with self.assertRaises(RentConflictError):
            await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)

        record = await self.repository.get_by_id(self.tx, rent_id)
        assert record is not None
        self.assertIsNone(record.end_time)
        self.assertEqual(await self._command_types(), ["unlock"])

        await self.tx.execute(
            update(vehicle_states)
            .where(vehicle_states.c.vehicle_id == self.car_id)
            .values(location=geopoint(55.01, 37.01))
        )
        await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)
        record = await self.repository.get_by_id(self.tx, rent_id)
        assert record is not None
        self.assertIsNotNone(record.end_time)
        self.assertEqual(await self._command_types(), ["lock"])

    async def test_finish_without_vehicle_position_conflicts(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.tx.execute(
            delete(vehicle_states).where(vehicle_states.c.vehicle_id == self.car_id)
        )
        with self.assertRaises(RentConflictError):
            await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)

    async def test_finish_ignores_parking_without_boundary(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.tx.execute(
            update(parking_lots)
            .where(parking_lots.c.id == self.parking_id)
            .values(boundary=None)
        )
        with self.assertRaises(RentConflictError):
            await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)

    async def test_repeated_finish_is_idempotent_off_parking(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)
        await self.tx.execute(
            update(vehicle_states)
            .where(vehicle_states.c.vehicle_id == self.car_id)
            .values(location=geopoint(56, 38))
        )
        response = await self.service.finish_rent(
            self.tx, self.car_id, rent_id, self.user_id
        )
        self.assertEqual(response.model_dump(), {})
        self.assertEqual(await self._command_types(), ["lock"])

    async def test_get_finished_rent_reports_conflict(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)
        with self.assertRaises(RentConflictError):
            await self.service.get_rent(self.tx, self.car_id, rent_id, self.user_id)

    async def test_repeated_finish_preserves_new_rental_unlock(self) -> None:
        rent_id = (await self._start()).rent.rent_id
        await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)
        await self.service.start_rent(
            self.tx, self.car_id, self.other_user_id, self.rate_id
        )
        command_ids_before = (
            (
                await self.tx.execute(
                    select(vehicle_commands.c.id).where(
                        vehicle_commands.c.vehicle_id == self.car_id
                    )
                )
            )
            .scalars()
            .all()
        )
        record_before = await self.repository.get_by_id(self.tx, rent_id)
        await self.service.finish_rent(self.tx, self.car_id, rent_id, self.user_id)
        command_ids_after = (
            (
                await self.tx.execute(
                    select(vehicle_commands.c.id).where(
                        vehicle_commands.c.vehicle_id == self.car_id
                    )
                )
            )
            .scalars()
            .all()
        )
        self.assertEqual(command_ids_before, command_ids_after)
        self.assertEqual(
            record_before, await self.repository.get_by_id(self.tx, rent_id)
        )
        self.assertEqual(await self._command_types(), [Type.unlock.value])


class RentsConcurrencyTests(RentsFixture):
    """Конкурентные запросы используют свои закоммиченные фикстуры и удаляют их после теста."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await self.tx.commit()
        self.addAsyncCleanup(self._delete_fixtures)

    async def _delete_fixtures(self) -> None:
        await self.tx.rollback()
        async with self._engine.begin() as tx:
            await tx.execute(
                delete(rent_sessions).where(
                    rent_sessions.c.vehicle_id.in_([self.car_id, self.other_car_id])
                )
            )
            await tx.execute(
                delete(vehicles).where(
                    vehicles.c.id.in_([self.car_id, self.other_car_id])
                )
            )
            await tx.execute(
                delete(users).where(users.c.id.in_([self.user_id, self.other_user_id]))
            )
            await tx.execute(
                delete(parking_lots).where(parking_lots.c.id == self.parking_id)
            )
            await tx.execute(delete(rates).where(rates.c.id == self.rate_id))
            await tx.execute(delete(models).where(models.c.id == self.model_id))
            await tx.execute(
                delete(technical_classes).where(
                    technical_classes.c.id == self.technical_class_id
                )
            )

    async def _start_rental(self, user_id: int, car_id: int) -> RentStartResponse:
        async with self._engine.begin() as tx:
            return await self.service.start_rent(tx, car_id, user_id, self.rate_id)

    async def test_two_users_cannot_start_rent_for_the_same_car(self) -> None:
        results = await asyncio.wait_for(
            asyncio.gather(
                self._start_rental(self.user_id, self.car_id),
                self._start_rental(self.other_user_id, self.car_id),
                return_exceptions=True,
            ),
            10,
        )
        self.assertEqual(
            sum(isinstance(result, RentConflictError) for result in results), 1
        )
        self.assertEqual(
            sum(isinstance(result, RentStartResponse) for result in results), 1
        )

    async def test_one_user_cannot_start_two_rents(self) -> None:
        results = await asyncio.wait_for(
            asyncio.gather(
                self._start_rental(self.user_id, self.car_id),
                self._start_rental(self.user_id, self.other_car_id),
                return_exceptions=True,
            ),
            10,
        )
        self.assertEqual(
            sum(isinstance(result, RentConflictError) for result in results), 1
        )
        self.assertEqual(
            sum(isinstance(result, RentStartResponse) for result in results), 1
        )

    async def test_simultaneous_finishes_create_one_lock_command(self) -> None:
        response = await self._start_rental(self.user_id, self.car_id)

        async def finish():
            async with self._engine.begin() as tx:
                return await self.service.finish_rent(
                    tx, self.car_id, response.rent.rent_id, self.user_id
                )

        results = await asyncio.wait_for(asyncio.gather(finish(), finish()), 10)
        self.assertTrue(all(result.model_dump() == {} for result in results))
        commands = (
            await self.tx.execute(
                select(vehicle_commands.c.id).where(
                    vehicle_commands.c.vehicle_id == self.car_id,
                    vehicle_commands.c.type == "lock",
                )
            )
        ).all()
        self.assertEqual(len(commands), 1)

    async def test_document_status_cannot_change_between_checks(self) -> None:
        passport_read = asyncio.Event()
        update_attempted = asyncio.Event()
        completed_before_rent: list[bool] = []
        original_passport = self.users_repository.get_passport_status
        original_license = self.users_repository.get_driver_license_status

        async def reject_passport():
            await passport_read.wait()
            async with self._engine.begin() as tx:
                update_attempted.set()
                await UsersService(PostgresUsersRepository()).reject_document(
                    tx, self.user_id, DocumentType.passport
                )

        writer = asyncio.create_task(reject_passport())

        async def get_passport(tx, user_id):
            status = await original_passport(tx, user_id)
            passport_read.set()
            return status

        async def get_license(tx, user_id):
            await update_attempted.wait()
            await asyncio.sleep(0.1)
            completed_before_rent.append(writer.done())
            return await original_license(tx, user_id)

        try:
            with (
                patch.object(
                    self.users_repository,
                    "get_passport_status",
                    side_effect=get_passport,
                ),
                patch.object(
                    self.users_repository,
                    "get_driver_license_status",
                    side_effect=get_license,
                ),
            ):
                await asyncio.wait_for(
                    self._start_rental(self.user_id, self.car_id), 10
                )
            await asyncio.wait_for(writer, 10)
            self.assertEqual(completed_before_rent, [False])
        finally:
            if not writer.done():
                writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)

    async def test_maintenance_deadline_is_rechecked_after_rate_wait(self) -> None:
        async with self._engine.begin() as tx:
            await tx.execute(
                update(vehicle_status_history)
                .where(vehicle_status_history.c.vehicle_id == self.car_id)
                .values(
                    active_from=func.statement_timestamp()
                    - timedelta(days=365)
                    + timedelta(seconds=1)
                )
            )
        rate_requested = asyncio.Event()
        original = self.repository.lock_rate

        async def lock_rate(tx, rate_id):
            rate_requested.set()
            return await original(tx, rate_id)

        task = None
        try:
            with patch.object(self.repository, "lock_rate", side_effect=lock_rate):
                async with self._engine.begin() as blocker:
                    await blocker.execute(
                        update(rates)
                        .where(rates.c.id == self.rate_id)
                        .values(name=rates.c.name)
                    )
                    task = asyncio.create_task(
                        self._start_rental(self.user_id, self.car_id)
                    )
                    await asyncio.wait_for(rate_requested.wait(), 5)
                    await asyncio.sleep(2)
                results = await asyncio.wait_for(
                    asyncio.gather(task, return_exceptions=True), 10
                )
            self.assertIsInstance(results[0], RentConflictError)
            self.assertFalse(
                await self.repository.has_active_rent(self.tx, self.user_id)
            )
        finally:
            if task is not None:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_expired_rate_is_rechecked_after_wait(self) -> None:
        async with self._engine.begin() as blocker:
            await blocker.execute(
                update(rates)
                .where(rates.c.id == self.rate_id)
                .values(active_to=func.statement_timestamp())
            )
            task = asyncio.create_task(self._start_rental(self.user_id, self.car_id))
            await asyncio.sleep(0.1)
            self.assertFalse(task.done())
        results = await asyncio.wait_for(
            asyncio.gather(task, return_exceptions=True), 10
        )
        self.assertIsInstance(results[0], InvalidRentError)

    async def test_repair_flag_is_rechecked_after_vehicle_wait(self) -> None:
        async with self._engine.begin() as blocker:
            await blocker.execute(
                update(vehicles)
                .where(vehicles.c.id == self.car_id)
                .values(require_repair=True)
            )
            task = asyncio.create_task(self._start_rental(self.user_id, self.car_id))
            await asyncio.sleep(0.1)
            self.assertFalse(task.done())
        results = await asyncio.wait_for(
            asyncio.gather(task, return_exceptions=True), 10
        )
        self.assertIsInstance(results[0], RentConflictError)
