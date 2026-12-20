import unittest
from uuid import uuid4

from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.generated.schemas import BoundingBox, Coordinates, Parking, Parking1
from src.parkings.postgres_repository import PostgresParkingsRepository
from src.parkings.service import ParkingNotFoundError, ParkingsService


class ParkingsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.database_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)
        self.service = ParkingsService(PostgresParkingsRepository())
        self.parking = Parking(
            name=f"Parking {uuid4().hex}",
            address="Тестовая улица, 4",
            location=Coordinates(latitude=55, longitude=37),
        )

    async def test_create_and_get_parking(self) -> None:
        created = await self.service.create_parking(self.tx, self.parking)
        assert created.id is not None

        persisted = await self.service.get_parking(self.tx, created.id)

        self.assertEqual(persisted, self.parking.model_copy(update={"id": created.id}))
        self.assertEqual(created.parking, persisted)

    async def test_update_changes_parking_location_and_clears_address(self) -> None:
        created = await self.service.create_parking(self.tx, self.parking)
        assert created.id is not None
        updated = self.parking.model_copy(
            update={
                "id": created.id,
                "address": None,
                "location": Coordinates(latitude=56, longitude=38),
            }
        )

        await self.service.update_parking(self.tx, created.id, updated)

        self.assertEqual(await self.service.get_parking(self.tx, created.id), updated)

    async def test_delete_removes_parking(self) -> None:
        created = await self.service.create_parking(self.tx, self.parking)
        assert created.id is not None

        await self.service.delete_parking(self.tx, created.id)

        with self.assertRaises(ParkingNotFoundError):
            await self.service.get_parking(self.tx, created.id)
        with self.assertRaises(ParkingNotFoundError):
            await self.service.update_parking(self.tx, created.id, self.parking)
        with self.assertRaises(ParkingNotFoundError):
            await self.service.delete_parking(self.tx, created.id)

    async def test_nearby_filters_sorts_and_paginates(self) -> None:
        bounding_box = BoundingBox(
            min_latitude=54, max_latitude=56, min_longitude=36, max_longitude=38
        )
        farther = await self.service.create_parking(
            self.tx,
            self.parking.model_copy(
                update={
                    "name": f"{self.parking.name} край",
                    "location": Coordinates(latitude=56, longitude=37),
                }
            ),
        )
        nearer = await self.service.create_parking(self.tx, self.parking)
        await self.service.create_parking(
            self.tx,
            self.parking.model_copy(
                update={"location": Coordinates(latitude=57, longitude=37)}
            ),
        )
        await self.service.create_parking(
            self.tx, self.parking.model_copy(update={"name": uuid4().hex})
        )
        assert farther.id is not None and farther.parking is not None
        assert nearer.id is not None and nearer.parking is not None

        name = self.parking.name.upper()
        result = await self.service.get_nearby(
            self.tx, bounding_box, name=name, limit=100, offset=0
        )
        second_page = await self.service.get_nearby(
            self.tx, bounding_box, name=name, limit=1, offset=1
        )

        farther_item = Parking1(id=farther.id, parking=farther.parking)
        self.assertEqual(
            result.parkings, [Parking1(id=nearer.id, parking=nearer.parking), farther_item]
        )
        self.assertEqual(second_page.parkings, [farther_item])
