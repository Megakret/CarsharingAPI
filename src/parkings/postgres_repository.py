from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from src.generated.schemas import BoundingBox, Coordinates, Parking
from src.parkings.repository import ParkingsRepository
from src.tables.geo import envelope, geopoint, latitude_of, longitude_of
from src.tables.tables import parking_lots


def _select_parkings() -> Select[Any]:
    return select(
        parking_lots.c.id,
        parking_lots.c.name,
        parking_lots.c.address,
        latitude_of(parking_lots.c.location).label("latitude"),
        longitude_of(parking_lots.c.location).label("longitude"),
    )


class PostgresParkingsRepository(ParkingsRepository):
    async def get_nearby(
        self,
        tx: AsyncConnection,
        bounding_box: BoundingBox,
        *,
        name: str | None,
        limit: int,
        offset: int,
    ) -> list[Parking]:
        center_latitude = (
            bounding_box.min_latitude + bounding_box.max_latitude
        ) / 2
        center_longitude = (
            bounding_box.min_longitude + bounding_box.max_longitude
        ) / 2
        distance = func.ST_Distance(
            parking_lots.c.location,
            geopoint(center_latitude, center_longitude),
        )
        statement = (
            _select_parkings()
            .where(
                parking_lots.c.id > 0,
                func.ST_Intersects(
                    parking_lots.c.location,
                    envelope(
                        bounding_box.min_latitude,
                        bounding_box.min_longitude,
                        bounding_box.max_latitude,
                        bounding_box.max_longitude,
                    ),
                ),
            )
            .order_by(distance, parking_lots.c.id)
            .limit(limit)
            .offset(offset)
        )
        if name is not None:
            statement = statement.where(
                parking_lots.c.name.icontains(name, autoescape=True)
            )
        rows = (await tx.execute(statement)).mappings()
        return [_to_parking(row) for row in rows]

    async def get_by_id(self, tx: AsyncConnection, parking_id: int) -> Parking | None:
        statement = _select_parkings().where(parking_lots.c.id == parking_id)
        row = (await tx.execute(statement)).mappings().one_or_none()
        return _to_parking(row) if row is not None else None

    async def create(self, tx: AsyncConnection, parking: Parking) -> Parking:
        statement = (
            insert(parking_lots)
            .values(**_parking_values(parking))
            .returning(
                parking_lots.c.id,
                parking_lots.c.name,
                parking_lots.c.address,
                latitude_of(parking_lots.c.location).label("latitude"),
                longitude_of(parking_lots.c.location).label("longitude"),
            )
        )
        row = (await tx.execute(statement)).mappings().one()
        return _to_parking(row)

    async def update(
        self, tx: AsyncConnection, parking_id: int, parking: Parking
    ) -> bool:
        statement = (
            update(parking_lots)
            .where(parking_lots.c.id == parking_id)
            .values(**_parking_values(parking))
            .returning(parking_lots.c.id)
        )
        result = await tx.execute(statement)
        return result.scalar_one_or_none() is not None

    async def delete(self, tx: AsyncConnection, parking_id: int) -> bool:
        statement = (
            delete(parking_lots)
            .where(parking_lots.c.id == parking_id)
            .returning(parking_lots.c.id)
        )
        result = await tx.execute(statement)
        return result.scalar_one_or_none() is not None


def _to_parking(row: RowMapping) -> Parking:
    return Parking(
        id=row["id"],
        name=row["name"],
        address=row["address"],
        location=Coordinates(latitude=row["latitude"], longitude=row["longitude"]),
    )


def _parking_values(parking: Parking) -> dict[str, Any]:
    return {
        "name": parking.name,
        "address": parking.address,
        "location": geopoint(parking.location.latitude, parking.location.longitude),
    }
