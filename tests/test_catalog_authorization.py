import unittest
from collections.abc import AsyncIterator
from unittest.mock import create_autospec

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncConnection

from src.auth import create_token
from src.generated.schemas import (
    BillingUnit,
    Coordinates,
    NearbyParkingsResponse,
    Parking,
    ParkingPostResponse,
    Rate,
    RatesGetResponse,
    RatesPostResponse,
)
from src.http import get_transaction
from src.parkings.router import get_service as get_parkings_service
from src.parkings.router import router as parkings_router
from src.parkings.service import ParkingsService
from src.rates.router import get_rates_service
from src.rates.router import router as rates_router
from src.rates.service import RatesService
from src.tables.tables import UserRole


class CatalogAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.rate = Rate(
            id=7,
            name="Городской",
            billing_unit=BillingUnit.minute,
            cost_per_unit=150,
            is_active=True,
        )
        self.parking = Parking(
            id=7,
            name="Парковка",
            address=None,
            location=Coordinates(latitude=55, longitude=37),
        )
        self.rates = create_autospec(RatesService, instance=True)
        self.rates.create_rate.return_value = RatesPostResponse(id=7, rate=self.rate)
        self.rates.get_rate.return_value = self.rate
        self.rates.get_rates.return_value = RatesGetResponse(rates=[])
        self.parkings = create_autospec(ParkingsService, instance=True)
        self.parkings.create_parking.return_value = ParkingPostResponse(
            id=7, parking=self.parking
        )
        self.parkings.get_parking.return_value = self.parking
        self.parkings.get_nearby.return_value = NearbyParkingsResponse(parkings=[])
        self.tx = create_autospec(AsyncConnection, instance=True)
        self.transactions_started = 0

        async def open_transaction() -> AsyncIterator[AsyncConnection]:
            self.transactions_started += 1
            yield self.tx

        async def rates_service() -> RatesService:
            return self.rates

        async def parkings_service() -> ParkingsService:
            return self.parkings

        app = FastAPI()
        app.include_router(rates_router)
        app.include_router(parkings_router)
        app.dependency_overrides.update(
            {
                get_transaction: open_transaction,
                get_rates_service: rates_service,
                get_parkings_service: parkings_service,
            }
        )
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_writes_check_credentials_before_opening_transaction(self) -> None:
        for headers, status, message in (
            ({}, 401, "Пользователь не авторизован"),
            ({"Authorization": "Bearer invalid"}, 401, "Пользователь не авторизован"),
            (_bearer(UserRole.user), 403, "У пользователя нет прав"),
        ):
            for path, model in (("/rates", self.rate), ("/parkings", self.parking)):
                for method, url, body in (
                    ("POST", path, model.model_dump(mode="json")),
                    ("PUT", f"{path}/7", model.model_dump(mode="json")),
                    ("DELETE", f"{path}/7", None),
                ):
                    with self.subTest(method=method, url=url, status=status):
                        response = await self.client.request(
                            method, url, headers=headers, json=body
                        )
                        self.assertEqual(response.status_code, status)
                        self.assertEqual(response.json(), {"error": message})

        self.assertEqual(self.transactions_started, 0)
        self.assertEqual(self.rates.mock_calls, [])
        self.assertEqual(self.parkings.mock_calls, [])

    async def test_admin_can_create_update_and_delete(self) -> None:
        headers = _bearer(UserRole.admin)
        for path, model in (("/rates", self.rate), ("/parkings", self.parking)):
            body = model.model_dump(mode="json")
            for method, url, request, status in (
                ("POST", path, body, 201),
                ("PUT", f"{path}/7", body, 204),
                ("DELETE", f"{path}/7", None, 204),
            ):
                with self.subTest(method=method, url=url):
                    response = await self.client.request(
                        method, url, headers=headers, json=request
                    )
                    self.assertEqual(response.status_code, status, response.text)

        self.rates.create_rate.assert_awaited_once_with(self.tx, self.rate)
        self.rates.update_rate.assert_awaited_once_with(self.tx, 7, self.rate)
        self.rates.delete_rate.assert_awaited_once_with(self.tx, 7)
        self.parkings.create_parking.assert_awaited_once_with(self.tx, self.parking)
        self.parkings.update_parking.assert_awaited_once_with(self.tx, 7, self.parking)
        self.parkings.delete_parking.assert_awaited_once_with(self.tx, 7)

    async def test_reads_are_public(self) -> None:
        for path in ("/rates", "/rates/7", "/parkings/7"):
            with self.subTest(path=path):
                self.assertEqual((await self.client.get(path)).status_code, 200)

        response = await self.client.post(
            "/parkings/nearby",
            json={
                "bounding_box": {
                    "min_latitude": 54,
                    "max_latitude": 56,
                    "min_longitude": 36,
                    "max_longitude": 38,
                }
            },
        )
        self.assertEqual(response.status_code, 200)

    async def test_invalid_path_ids_are_rejected(self) -> None:
        headers = _bearer(UserRole.admin)
        for path, model in (("/rates", self.rate), ("/parkings", self.parking)):
            body = model.model_dump(mode="json")
            for parking_or_rate_id in ("0", "-1", "1.5", "1.0", "abc"):
                url = f"{path}/{parking_or_rate_id}"
                for method, request in (("GET", None), ("PUT", body), ("DELETE", None)):
                    with self.subTest(method=method, url=url):
                        response = await self.client.request(
                            method, url, headers=headers, json=request
                        )
                        self.assertEqual(response.status_code, 422, response.text)

        self.assertEqual(self.rates.mock_calls, [])
        self.assertEqual(self.parkings.mock_calls, [])

    async def test_invalid_body_ids_are_rejected(self) -> None:
        headers = _bearer(UserRole.admin)
        for path, model in (("/rates", self.rate), ("/parkings", self.parking)):
            for invalid_id in (0, -1, 1.5, 1.0, True, "1"):
                body = model.model_dump(mode="json") | {"id": invalid_id}
                for method, url in (("POST", path), ("PUT", f"{path}/7")):
                    with self.subTest(method=method, url=url, invalid_id=invalid_id):
                        response = await self.client.request(
                            method, url, headers=headers, json=body
                        )
                        self.assertEqual(response.status_code, 422, response.text)

        self.assertEqual(self.rates.mock_calls, [])
        self.assertEqual(self.parkings.mock_calls, [])


def _bearer(role: UserRole) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(1, role)}"}
