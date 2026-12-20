"""HTTP-клиент к API каршеринга для UI-демонстрации аренды.

Программа выступает в роли «датчика» автомобиля и обращается к ручкам,
описанным в ``openapi.yaml``. Используется только стандартная библиотека
(``urllib.request``), чтобы демо запускалось командой::

    uv run python demonstration/main.py

без дополнительных зависимостей.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

_TIMEOUT_SECONDS = 3.0


class ApiError(Exception):
    """Ошибка обращения к API: содержит HTTP-статус и текст ответа."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}" if status else message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Coordinates:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class CarCommand:
    """Команда автомобилю (``unlock``/``lock``) из ``GET /cars/{id}/commands``."""

    id: int
    type: str
    status: str
    created_at: str
    expires_at: str | None


@dataclass(frozen=True)
class Parking:
    """Парковка из ``POST /parkings/nearby``."""

    id: int
    name: str
    address: str | None
    location: Coordinates
    boundary: tuple[Coordinates, ...] | None = None


class CarSharingApi:
    """Минимальный клиент к ручкам, которые использует датчик автомобиля."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key

    def get_commands(self, car_id: int) -> list[CarCommand]:
        """Вернуть список команд (0 или 1 ``pending``) для автомобиля."""
        payload = self._request("GET", f"/cars/{car_id}/commands")
        commands = (payload or {}).get("commands", [])
        result: list[CarCommand] = []
        for item in commands:
            result.append(
                CarCommand(
                    id=int(item["id"]),
                    type=str(item["type"]),
                    status=str(item["status"]),
                    created_at=str(item["created_at"]),
                    expires_at=(
                        str(item["expires_at"]) if item.get("expires_at") else None
                    ),
                )
            )
        return result

    def ack_command(self, car_id: int, command_id: int, status: str) -> None:
        """Подтвердить выполнение команды (``executed``/``failed``)."""
        self._request(
            "POST",
            f"/cars/{car_id}/commands/{command_id}/ack",
            {"status": status},
        )

    def update_state(
        self,
        car_id: int,
        *,
        latitude: float,
        longitude: float,
        mileage: int,
    ) -> None:
        """Отправить состояние автомобиля (положение и пробег)."""
        self._request(
            "PUT",
            f"/cars/{car_id}/state",
            {
                "location": {"latitude": latitude, "longitude": longitude},
                "mileage": mileage,
            },
        )

    def nearby_parkings(
        self,
        *,
        min_latitude: float,
        min_longitude: float,
        max_latitude: float,
        max_longitude: float,
    ) -> list[Parking]:
        """Вернуть парковки внутри переданного bounding box."""
        payload = self._request(
            "POST",
            "/parkings/nearby?limit=100",
            {
                "bounding_box": {
                    "min_latitude": min_latitude,
                    "min_longitude": min_longitude,
                    "max_latitude": max_latitude,
                    "max_longitude": max_longitude,
                }
            },
        )
        items = (payload or {}).get("parkings", [])
        result: list[Parking] = []
        for item in items:
            parking = item.get("parking") or {}
            location = parking.get("location") or {}
            raw_boundary = parking.get("boundary")
            boundary: tuple[Coordinates, ...] | None = None
            if raw_boundary:
                boundary = tuple(
                    Coordinates(
                        latitude=float(point["latitude"]),
                        longitude=float(point["longitude"]),
                    )
                    for point in raw_boundary
                )
            result.append(
                Parking(
                    id=int(item.get("id") or parking.get("id") or 0),
                    name=str(parking.get("name", "")),
                    address=(
                        str(parking["address"]) if parking.get("address") else None
                    ),
                    location=Coordinates(
                        latitude=float(location["latitude"]),
                        longitude=float(location["longitude"]),
                    ),
                    boundary=boundary,
                )
            )
        return result

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self._base_url}{path}"
        data: bytes | None = None
        headers = {"X-Api-Key": self._api_key}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            raise ApiError(exc.code, self._read_error(exc)) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError(0, str(reason)) from exc

        if not body:
            return None
        return json.loads(body.decode("utf-8"))

    @staticmethod
    def _read_error(exc: urllib.error.HTTPError) -> str:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except (ValueError, OSError):
            return exc.reason or str(exc)
        if isinstance(body, dict):
            description = body.get("description") or body.get("error")
            if description:
                return str(description)
        return exc.reason or str(exc)
