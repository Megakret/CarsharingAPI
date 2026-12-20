"""Типы и SQL-выражения PostGIS для хранения координат в geography.

Внешний API остаётся на паре `latitude`/`longitude` (WGS84), а в БД координаты
хранятся одним значением `geography(Point,4326)`. Эти хелперы инкапсулируют
преобразование между представлениями без внешних зависимостей вроде geoalchemy2.
"""

from typing import Any

from sqlalchemy import func
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import UserDefinedType


class Geography(UserDefinedType[Any]):
    """PostGIS `geography` в WGS84 (SRID 4326).

    Без `geometry_type` рендерит просто `geography` — это используется при
    приведении типов в выражениях. Для колонок задаётся тип геометрии,
    например `Geography("Point")` → `geography(Point,4326)`.
    """

    cache_ok = True

    def __init__(self, geometry_type: str | None = None) -> None:
        self.geometry_type = geometry_type

    def get_col_spec(self, **kw: Any) -> str:
        if self.geometry_type is None:
            return "geography"
        return f"geography({self.geometry_type},4326)"


class Geometry(UserDefinedType[Any]):
    """PostGIS `geometry` — приведение geography для ST_X/ST_Y."""

    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return "geometry"


POINT_GEOGRAPHY = Geography("Point")
POLYGON_GEOGRAPHY = Geography("Polygon")


def geopoint(
    latitude: float | ColumnElement[float],
    longitude: float | ColumnElement[float],
) -> ColumnElement[Any]:
    """Построить geography-точку. Порядок аргументов ST_MakePoint — lon, lat."""
    return func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326).cast(
        Geography()
    )


def latitude_of(column: ColumnElement[Any]) -> ColumnElement[float]:
    """Широта geography-колонки как double precision."""
    return func.ST_Y(column.cast(Geometry()))


def longitude_of(column: ColumnElement[Any]) -> ColumnElement[float]:
    """Долгота geography-колонки как double precision."""
    return func.ST_X(column.cast(Geometry()))


def envelope(
    min_latitude: float,
    min_longitude: float,
    max_latitude: float,
    max_longitude: float,
) -> ColumnElement[Any]:
    """Bounding box как geography-полигон для ST_Intersects."""
    return func.ST_MakeEnvelope(
        min_longitude, min_latitude, max_longitude, max_latitude, 4326
    ).cast(Geography())


def polygon_geometry(points: list[tuple[float, float]]) -> ColumnElement[Any]:
    """Построить PostGIS geometry-полигон из углов (latitude, longitude).

    Контур замыкается автоматически: если последняя точка не совпадает с первой,
    она добавляется в конец кольца.
    """
    ring = [(longitude, latitude) for latitude, longitude in points]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    wkt = "POLYGON((" + ", ".join(f"{lon} {lat}" for lon, lat in ring) + "))"
    return func.ST_SetSRID(func.ST_GeomFromText(wkt), 4326)


def geopolygon(points: list[tuple[float, float]]) -> ColumnElement[Any]:
    """Построить geography-полигон из углов (latitude, longitude)."""
    return polygon_geometry(points).cast(Geography())


def centroid(polygon: ColumnElement[Any]) -> ColumnElement[Any]:
    """Центроид geography-полигона как geography-точка."""
    return func.ST_Centroid(polygon.cast(Geometry())).cast(Geography())
