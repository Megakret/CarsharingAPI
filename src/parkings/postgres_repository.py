from math import cos, radians

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from src.generated.schemas import BoundingBox, Coordinates, Parking
from src.parkings.repository import ParkingsRepository
from src.tables.tables import parking_lots

_BIGINT_MAX = 2**63 - 1
_PARKING_IDS = range(1, _BIGINT_MAX + 1)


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
        # PostgreSQL не хранит U+0000 в текстовых полях.
        if (name is not None and "\x00" in name) or offset > _BIGINT_MAX:
            return []

        center_latitude = radians(
            (bounding_box.min_latitude + bounding_box.max_latitude) / 2
        )
        center_longitude = radians(
            (bounding_box.min_longitude + bounding_box.max_longitude) / 2
        )
        latitude = func.radians(parking_lots.c.latitude)
        longitude = func.radians(parking_lots.c.longitude)
        haversine = (
            func.power(func.sin((latitude - center_latitude) / 2), 2)
            + cos(center_latitude)
            * func.cos(latitude)
            * func.power(func.sin((longitude - center_longitude) / 2), 2)
        )
        statement = (
            select(parking_lots)
            .where(
                parking_lots.c.id > 0,
                parking_lots.c.latitude.between(
                    bounding_box.min_latitude, bounding_box.max_latitude
                ),
                parking_lots.c.longitude.between(
                    bounding_box.min_longitude, bounding_box.max_longitude
                ),
            )
            .order_by(haversine, parking_lots.c.id)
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
        if parking_id not in _PARKING_IDS:
            return None
        statement = select(parking_lots).where(parking_lots.c.id == parking_id)
        row = (await tx.execute(statement)).mappings().one_or_none()
        return _to_parking(row) if row is not None else None

    async def create(self, tx: AsyncConnection, parking: Parking) -> Parking:
        statement = (
            insert(parking_lots)
            .values(**_parking_values(parking))
            .returning(parking_lots)
        )
        row = (await tx.execute(statement)).mappings().one()
        return _to_parking(row)

    async def update(
        self, tx: AsyncConnection, parking_id: int, parking: Parking
    ) -> bool:
        if parking_id not in _PARKING_IDS:
            return False
        statement = (
            update(parking_lots)
            .where(parking_lots.c.id == parking_id)
            .values(**_parking_values(parking))
            .returning(parking_lots.c.id)
        )
        result = await tx.execute(statement)
        return result.scalar_one_or_none() is not None

    async def delete(self, tx: AsyncConnection, parking_id: int) -> bool:
        if parking_id not in _PARKING_IDS:
            return False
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


def _parking_values(parking: Parking) -> dict[str, str | float | None]:
    return {
        "name": parking.name,
        "address": parking.address,
        "latitude": parking.location.latitude,
        "longitude": parking.location.longitude,
    }
