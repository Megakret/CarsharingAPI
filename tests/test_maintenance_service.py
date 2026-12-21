import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import create_autospec, patch

from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import CarNotFoundError, CarsRepository, VehicleSnapshot
from src.generated.schemas import Car, Car1, Reason, State
from src.maintenance.repository import (
    MaintenanceConflictError,
    MaintenanceRepository,
)
from src.maintenance.service import MaintenanceService


class MaintenanceServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.repository = create_autospec(MaintenanceRepository, instance=True)
        self.cars_repository = create_autospec(CarsRepository, instance=True)
        self.tx = create_autospec(AsyncConnection, instance=True)
        self.service = MaintenanceService(self.repository, self.cars_repository)
        self.now = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
        clock_patch = patch("src.maintenance.service.datetime")
        self.addCleanup(clock_patch.stop)
        self.clock = clock_patch.start()
        self.clock.now.return_value = self.now
        self.car = Car(
            id=7,
            brand="Kia",
            model_name="Rio",
            start_cost=100.25,
            require_repair=True,
        )
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.available, is_rented=False
        )

    def tearDown(self) -> None:
        self.tx.begin.assert_not_called()
        self.tx.commit.assert_not_called()

    async def test_list_uses_365_day_interval(self) -> None:
        self.repository.get_maintenance.return_value = []
        await self.service.get_maintenance(self.tx, limit=100, offset=0)

        self.repository.get_maintenance.assert_awaited_once_with(
            self.tx,
            due_before=self.now - timedelta(days=365),
            fuel_threshold=10,
            battery_threshold=10,
            is_rented=None,
            model_name=None,
            reason=None,
            limit=100,
            offset=0,
        )
        self.clock.now.assert_called_once_with(timezone.utc)

    async def test_list_does_not_change_repair_flags_or_history(self) -> None:
        self.repository.get_maintenance.return_value = []
        await self.service.get_maintenance(self.tx, limit=100, offset=0)

        self.repository.set_repair_requirement.assert_not_awaited()
        self.repository.save_status.assert_not_awaited()
        self.cars_repository.get_for_update.assert_not_awaited()

    async def test_initial_status_is_available_without_resetting_flag(self) -> None:
        await self.service.initialize_status(self.tx, 7)

        self.repository.save_status.assert_awaited_once_with(
            self.tx, 7, State.available, self.now
        )
        self.repository.set_repair_requirement.assert_not_awaited()

    async def test_list_preserves_rental_flag_and_reason(self) -> None:
        second_car = self.car.model_copy(update={"id": 8})
        self.repository.get_maintenance.return_value = [
            Car1(car=second_car, reason=Reason.refuel, is_rented=True),
            Car1(car=self.car, reason=Reason.maintenance, is_rented=False),
        ]

        result = await self.service.get_maintenance(self.tx, limit=5, offset=10)

        self.assertEqual([item.car.id for item in result.cars], [8, 7])
        self.assertEqual(
            [item.reason for item in result.cars], [Reason.refuel, Reason.maintenance]
        )
        self.assertEqual([item.is_rented for item in result.cars], [True, False])

    async def test_list_passes_filters_and_pagination(self) -> None:
        self.repository.get_maintenance.return_value = []
        await self.service.get_maintenance(
            self.tx,
            limit=5,
            offset=10,
            is_rented=False,
            model_name="rio",
            reason=Reason.maintenance,
        )

        self.repository.get_maintenance.assert_awaited_once_with(
            self.tx,
            due_before=self.now - timedelta(days=365),
            fuel_threshold=10,
            battery_threshold=10,
            is_rented=False,
            model_name="rio",
            reason=Reason.maintenance,
            limit=5,
            offset=10,
        )

    async def test_empty_list(self) -> None:
        self.repository.get_maintenance.return_value = []

        result = await self.service.get_maintenance(self.tx, limit=100, offset=0)

        self.assertEqual(result.cars, [])

    async def test_missing_car_raises_not_found(self) -> None:
        self.cars_repository.get_for_update.return_value = None

        with self.assertRaises(CarNotFoundError):
            await self.service.update_maintenance(self.tx, 7, State.on_maintenance)

        self.repository.save_status.assert_not_awaited()

    async def test_rented_car_cannot_enter_maintenance(self) -> None:
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.available, is_rented=True
        )

        with self.assertRaises(MaintenanceConflictError):
            await self.service.update_maintenance(self.tx, 7, State.on_maintenance)

        self.repository.save_status.assert_not_awaited()

    async def test_repeated_status_does_not_create_history(self) -> None:
        for status in (State.available, State.on_maintenance):
            with self.subTest(status=status):
                self.cars_repository.get_for_update.return_value = VehicleSnapshot(
                    energy_type="fuel", mileage=100, status=status, is_rented=False
                )

                await self.service.update_maintenance(self.tx, 7, status)

        self.repository.save_status.assert_not_awaited()

    async def test_entering_maintenance_changes_only_history(self) -> None:
        await self.service.update_maintenance(self.tx, 7, State.on_maintenance)

        self.cars_repository.get_for_update.assert_awaited_once_with(self.tx, 7)
        self.repository.save_status.assert_awaited_once_with(
            self.tx, 7, State.on_maintenance, self.now
        )
        self.repository.set_repair_requirement.assert_not_awaited()

    async def test_completed_maintenance_does_not_clear_manual_flag(self) -> None:
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.on_maintenance, is_rented=False
        )

        await self.service.update_maintenance(self.tx, 7, State.available)

        self.repository.save_status.assert_awaited_once_with(
            self.tx, 7, State.available, self.now
        )
        self.repository.set_repair_requirement.assert_not_awaited()

    async def test_first_available_status_does_not_clear_existing_flag(self) -> None:
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=None, status=None, is_rented=False
        )

        await self.service.update_maintenance(self.tx, 7, State.available)

        self.repository.save_status.assert_awaited_once_with(
            self.tx, 7, State.available, self.now
        )
        self.repository.set_repair_requirement.assert_not_awaited()

    async def test_first_maintenance_status_does_not_set_repair_flag(self) -> None:
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=None, status=None, is_rented=False
        )

        await self.service.update_maintenance(self.tx, 7, State.on_maintenance)

        self.repository.save_status.assert_awaited_once_with(
            self.tx, 7, State.on_maintenance, self.now
        )
        self.repository.set_repair_requirement.assert_not_awaited()

    async def test_repository_conflict_propagates_to_caller(self) -> None:
        self.repository.save_status.side_effect = MaintenanceConflictError("rented")

        with self.assertRaises(MaintenanceConflictError):
            await self.service.update_maintenance(self.tx, 7, State.on_maintenance)

    async def test_manual_repair_flag_can_be_set(self) -> None:
        await self.service.set_repair_requirement(self.tx, 7, True)

        self.cars_repository.get_for_update.assert_awaited_once_with(self.tx, 7)
        self.repository.set_repair_requirement.assert_awaited_once_with(self.tx, 7, True)
        self.repository.save_status.assert_not_awaited()

    async def test_manual_repair_flag_can_be_cleared(self) -> None:
        await self.service.set_repair_requirement(self.tx, 7, False)

        self.repository.set_repair_requirement.assert_awaited_once_with(self.tx, 7, False)
        self.repository.save_status.assert_not_awaited()

    async def test_manual_repair_flag_can_mark_a_rented_car(self) -> None:
        self.cars_repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.available, is_rented=True
        )

        await self.service.set_repair_requirement(self.tx, 7, True)

        self.repository.set_repair_requirement.assert_awaited_once_with(self.tx, 7, True)
        self.repository.save_status.assert_not_awaited()

    async def test_refresh_delegates_to_repository(self) -> None:
        await self.service.refresh_maintenance_view(self.tx)

        self.repository.refresh_maintenance_view.assert_awaited_once_with(self.tx)

    async def test_manual_repair_flag_rejects_missing_car(self) -> None:
        self.cars_repository.get_for_update.return_value = None

        with self.assertRaises(CarNotFoundError):
            await self.service.set_repair_requirement(self.tx, 7, True)

        self.repository.set_repair_requirement.assert_not_awaited()
        self.repository.save_status.assert_not_awaited()
