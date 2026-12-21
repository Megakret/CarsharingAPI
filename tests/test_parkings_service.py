import unittest
from uuid import uuid4

from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.generated.schemas import BoundingBox, Coordinates, Parking, Parking1
from src.parkings.postgres_repository import PostgresParkingsRepository
from src.parkings.service import (
    InvalidParkingDataError,
    ParkingNotFoundError,
    ParkingsService,
)


def _square(
    latitude: float, longitude: float, delta: float = 0.001
) -> list[Coordinates]:
    return [
        Coordinates(latitude=latitude - delta, longitude=longitude - delta),
        Coordinates(latitude=latitude - delta, longitude=longitude + delta),
        Coordinates(latitude=latitude + delta, longitude=longitude + delta),
        Coordinates(latitude=latitude + delta, longitude=longitude - delta),
    ]


class ParkingsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)
        self.service = ParkingsService(PostgresParkingsRepository())
        self.parking = Parking(
            name=f"Parking {uuid4().hex}",
            address="Тестовая улица, 4",
            boundary=_square(55, 37),
        )

    async def test_create_and_get_parking(self) -> None:
        created = await self.service.create_parking(self.tx, self.parking)
        assert created.id is not None
        assert created.parking is not None

        persisted = await self.service.get_parking(self.tx, created.id)

        assert persisted.location is not None
        self.assertEqual(persisted.id, created.id)
        self.assertEqual(persisted.name, self.parking.name)
        self.assertEqual(persisted.address, self.parking.address)
        self.assertEqual(persisted.boundary, self.parking.boundary)
        self.assertAlmostEqual(persisted.location.latitude, 55, places=6)
        self.assertAlmostEqual(persisted.location.longitude, 37, places=6)
        self.assertEqual(created.parking, persisted)

    async def test_boundary_ring_is_closed_by_server(self) -> None:
        triangle = [
            Coordinates(latitude=55, longitude=37),
            Coordinates(latitude=55, longitude=38),
            Coordinates(latitude=56, longitude=37),
        ]
        created = await self.service.create_parking(
            self.tx, self.parking.model_copy(update={"boundary": triangle})
        )
        assert created.id is not None

        persisted = await self.service.get_parking(self.tx, created.id)

        assert persisted.location is not None
        self.assertEqual(persisted.boundary, triangle)
        self.assertAlmostEqual(persisted.location.latitude, 55 + 1 / 3, places=6)
        self.assertAlmostEqual(persisted.location.longitude, 37 + 1 / 3, places=6)

    async def test_invalid_boundary_is_rejected(self) -> None:
        bowtie = [
            Coordinates(latitude=55, longitude=37),
            Coordinates(latitude=56, longitude=38),
            Coordinates(latitude=55, longitude=38),
            Coordinates(latitude=56, longitude=37),
        ]
        with self.assertRaises(InvalidParkingDataError):
            await self.service.create_parking(
                self.tx, self.parking.model_copy(update={"boundary": bowtie})
            )
        with self.assertRaises(InvalidParkingDataError):
            await self.service.create_parking(
                self.tx, self.parking.model_copy(update={"boundary": None})
            )

    async def test_update_changes_parking_boundary_and_clears_address(self) -> None:
        created = await self.service.create_parking(self.tx, self.parking)
        assert created.id is not None
        new_boundary = _square(56, 38)
        updated = self.parking.model_copy(
            update={
                "id": created.id,
                "address": None,
                "boundary": new_boundary,
            }
        )

        await self.service.update_parking(self.tx, created.id, updated)

        persisted = await self.service.get_parking(self.tx, created.id)
        assert persisted.location is not None
        self.assertEqual(persisted.id, created.id)
        self.assertEqual(persisted.name, updated.name)
        self.assertIsNone(persisted.address)
        self.assertEqual(persisted.boundary, new_boundary)
        self.assertAlmostEqual(persisted.location.latitude, 56, places=6)
        self.assertAlmostEqual(persisted.location.longitude, 38, places=6)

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
                    "boundary": _square(56, 37),
                }
            ),
        )
        nearer = await self.service.create_parking(self.tx, self.parking)
        await self.service.create_parking(
            self.tx,
            self.parking.model_copy(
                update={
                    "name": uuid4().hex,
                    "boundary": _square(57, 37),
                }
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
