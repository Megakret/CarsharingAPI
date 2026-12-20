from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import (
    BoundingBox,
    NearbyParkingsResponse,
    Parking,
    Parking1,
    ParkingPostResponse,
)
from src.parkings.repository import ParkingsRepository


class ParkingNotFoundError(Exception):
    pass


class InvalidParkingDataError(ValueError):
    pass


class ParkingsService:
    def __init__(self, repository: ParkingsRepository) -> None:
        self._repository = repository

    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        name: str | None,
        limit: int,
        offset: int,
    ) -> NearbyParkingsResponse:
        if (
            bounding_box.min_latitude > bounding_box.max_latitude
            or bounding_box.min_longitude > bounding_box.max_longitude
        ):
            raise InvalidParkingDataError(
                "Минимальные координаты не должны превышать максимальные"
            )
        parkings = await self._repository.get_nearby(
            tx, bounding_box, name=name, limit=limit, offset=offset
        )
        return NearbyParkingsResponse(
            parkings=[
                Parking1(id=parking.id, parking=parking)
                for parking in parkings
                if parking.id is not None
            ]
        )

    async def get_parking(self, tx: AsyncConnection, parking_id: int) -> Parking:
        parking = await self._repository.get_by_id(tx, parking_id)
        if parking is None:
            raise ParkingNotFoundError("Парковка не найдена")
        return parking

    async def create_parking(
        self, tx: AsyncConnection, parking: Parking
    ) -> ParkingPostResponse:
        _validate_parking(parking)
        await self._validate_boundary(tx, parking)
        created = await self._repository.create(tx, parking)
        return ParkingPostResponse(id=created.id, parking=created)

    async def update_parking(
        self, tx: AsyncConnection, parking_id: int, parking: Parking
    ) -> None:
        _validate_parking(parking)
        await self._validate_boundary(tx, parking)
        if not await self._repository.update(tx, parking_id, parking):
            raise ParkingNotFoundError("Парковка не найдена")

    async def delete_parking(self, tx: AsyncConnection, parking_id: int) -> None:
        if not await self._repository.delete(tx, parking_id):
            raise ParkingNotFoundError("Парковка не найдена")

    async def _validate_boundary(
        self, tx: AsyncConnection, parking: Parking
    ) -> None:
        if parking.boundary is None:
            raise InvalidParkingDataError("Граница парковки обязательна")
        if len(parking.boundary) < 3:
            raise InvalidParkingDataError(
                "Граница парковки должна содержать не менее 3 точек"
            )
        if not await self._repository.is_boundary_valid(tx, parking.boundary):
            raise InvalidParkingDataError(
                "Граница парковки должна образовывать корректный многоугольник"
            )


def _validate_parking(parking: Parking) -> None:
    if len(parking.name) > 255:
        raise InvalidParkingDataError(
            "Название парковки должно быть не длиннее 255 символов"
        )
