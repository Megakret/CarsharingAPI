import unittest
from unittest.mock import create_autospec

from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.repository import (
    CarDetailsRecord,
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
    VehicleSnapshot,
)
from src.cars.service import CarsService
from src.generated.schemas import BoundingBox, Car, CarModel, CarState, Coordinates, State
from src.maintenance.service import MaintenanceService
from src.tables.tables import EnergyType


class CarsServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.repository = create_autospec(CarsRepository, instance=True)
        self.maintenance = create_autospec(MaintenanceService, instance=True)
        self.tx = create_autospec(AsyncConnection, instance=True)
        self.service = CarsService(self.repository, self.maintenance)
        self.car = Car(
            id=7,
            brand="Kia",
            model_name="Rio",
            start_cost=100.25,
            require_repair=False,
        )
        self.box = BoundingBox(
            min_latitude=54, max_latitude=56, min_longitude=36, max_longitude=38
        )
        self.state = CarState(
            location=Coordinates(latitude=55, longitude=37),
            mileage=150,
            fuel_reserve=20,
            battery_level=None,
        )
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.available, is_rented=False
        )

    def tearDown(self) -> None:
        self.tx.begin.assert_not_called()
        self.tx.commit.assert_not_called()

    async def test_get_car_returns_car_without_maintenance_writes(self) -> None:
        self.repository.get_details.return_value = CarDetailsRecord(
            car=self.car,
            energy_type=EnergyType.fuel,
            mileage=150,
            fuel_reserve=20,
            battery_level=None,
        )

        result = await self.service.get_car(self.tx, 7)

        self.assertEqual(
            result.model_dump(exclude_unset=True),
            {**self.car.model_dump(), "mileage": 150, "fuel_reserve": 20},
        )
        self.assertEqual(self.maintenance.mock_calls, [])
        self.repository.get_details.assert_awaited_once_with(self.tx, 7)

    async def test_get_missing_car_raises_not_found(self) -> None:
        self.repository.get_details.return_value = None

        with self.assertRaises(CarNotFoundError):
            await self.service.get_car(self.tx, 999)

    async def test_nearby_passes_filters_and_returns_coordinates(self) -> None:
        car = CarModel(car=self.car, coordinates=self.state.location)
        self.repository.get_nearby.return_value = [car]

        result = await self.service.get_nearby(
            self.tx, self.box, model_name="Rio", limit=5, offset=10
        )

        self.assertEqual(result.cars, [car])
        self.repository.get_nearby.assert_awaited_once_with(
            self.tx, self.box, model_name="Rio", limit=5, offset=10
        )
        self.assertEqual(self.maintenance.mock_calls, [])

    async def test_nearby_returns_empty_list_when_no_cars_match(self) -> None:
        self.repository.get_nearby.return_value = []

        result = await self.service.get_nearby(
            self.tx, self.box, model_name=None, limit=100, offset=0
        )

        self.assertEqual(result.cars, [])

    async def test_nearby_rejects_reversed_bounds_without_querying(self) -> None:
        for bounds in (
            {"min_latitude": 56, "max_latitude": 54},
            {"min_longitude": 38, "max_longitude": 36},
        ):
            with self.subTest(bounds=bounds):
                box = self.box.model_copy(update=bounds)
                with self.assertRaises(InvalidCarDataError):
                    await self.service.get_nearby(
                        self.tx, box, model_name=None, limit=100, offset=0
                    )

        self.repository.get_nearby.assert_not_awaited()
        self.assertEqual(self.maintenance.mock_calls, [])

    async def test_nearby_accepts_equal_bounds(self) -> None:
        self.repository.get_nearby.return_value = []
        box = BoundingBox(
            min_latitude=55, max_latitude=55, min_longitude=37, max_longitude=37
        )

        result = await self.service.get_nearby(
            self.tx, box, model_name=None, limit=100, offset=0
        )

        self.assertEqual(result.cars, [])
        self.repository.get_nearby.assert_awaited_once()

    async def test_update_state_saves_readings_without_repair_writes(self) -> None:
        await self.service.update_state(self.tx, 7, self.state)

        self.repository.get_for_update.assert_awaited_once_with(self.tx, 7)
        self.repository.save_state.assert_awaited_once_with(self.tx, 7, self.state)
        self.assertEqual(self.maintenance.mock_calls, [])

    async def test_update_state_allows_unchanged_mileage(self) -> None:
        state = self.state.model_copy(update={"mileage": 100})

        await self.service.update_state(self.tx, 7, state)

        self.repository.save_state.assert_awaited_once_with(self.tx, 7, state)

    async def test_update_missing_car_does_not_save_readings(self) -> None:
        self.repository.get_for_update.return_value = None

        with self.assertRaises(CarNotFoundError):
            await self.service.update_state(self.tx, 7, self.state)

        self.repository.save_state.assert_not_awaited()
        self.maintenance.initialize_status.assert_not_awaited()
        self.assertEqual(self.maintenance.mock_calls, [])

    async def test_update_rejects_decreased_mileage(self) -> None:
        state = self.state.model_copy(update={"mileage": 99})

        with self.assertRaises(InvalidCarDataError):
            await self.service.update_state(self.tx, 7, state)

        self.repository.save_state.assert_not_awaited()
        self.assertEqual(self.maintenance.mock_calls, [])

    async def test_electric_car_rejects_fuel_reading(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="electric", mileage=100, status=State.available, is_rented=False
        )

        with self.assertRaises(InvalidCarDataError):
            await self.service.update_state(self.tx, 7, self.state)

        self.repository.save_state.assert_not_awaited()

    async def test_fuel_car_rejects_battery_reading(self) -> None:
        state = self.state.model_copy(update={"battery_level": 50})

        with self.assertRaises(InvalidCarDataError):
            await self.service.update_state(self.tx, 7, state)

        self.repository.save_state.assert_not_awaited()

    async def test_hybrid_accepts_fuel_and_battery_readings(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="hybrid", mileage=100, status=State.available, is_rented=False
        )
        state = self.state.model_copy(update={"battery_level": 50})

        await self.service.update_state(self.tx, 7, state)

        self.repository.save_state.assert_awaited_once_with(self.tx, 7, state)

    async def test_electric_car_accepts_battery_without_fuel(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="electric", mileage=100, status=State.available, is_rented=False
        )
        state = CarState(
            location=self.state.location, mileage=150, fuel_reserve=None, battery_level=50
        )

        await self.service.update_state(self.tx, 7, state)

        self.repository.save_state.assert_awaited_once_with(self.tx, 7, state)

    async def test_first_readings_initialize_vehicle_status(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=None, status=None, is_rented=False
        )

        await self.service.update_state(self.tx, 7, self.state)

        self.repository.save_state.assert_awaited_once_with(self.tx, 7, self.state)
        self.maintenance.initialize_status.assert_awaited_once_with(self.tx, 7)

    async def test_readings_do_not_reset_maintenance_status(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=100, status=State.on_maintenance, is_rented=False
        )

        await self.service.update_state(self.tx, 7, self.state)

        self.repository.save_state.assert_awaited_once()
        self.maintenance.initialize_status.assert_not_awaited()

    async def test_failed_save_does_not_initialize_status(self) -> None:
        self.repository.get_for_update.return_value = VehicleSnapshot(
            energy_type="fuel", mileage=None, status=None, is_rented=False
        )
        self.repository.save_state.side_effect = InvalidCarDataError("invalid state")

        with self.assertRaises(InvalidCarDataError):
            await self.service.update_state(self.tx, 7, self.state)

        self.maintenance.initialize_status.assert_not_awaited()
        self.assertEqual(self.maintenance.mock_calls, [])
