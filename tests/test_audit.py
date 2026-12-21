import unittest
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.tables.geo import geopoint, geopolygon
from src.tables.tables import (
    models,
    parking_audit,
    parking_lots,
    technical_classes,
    vehicles,
    vehicle_audit,
)


class AuditTriggersTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        engine = create_async_engine(SETTINGS.migration_url)
        self.addAsyncCleanup(engine.dispose)
        self.tx = await engine.connect()
        self.addAsyncCleanup(self.tx.close)
        transaction = await self.tx.begin()
        self.addAsyncCleanup(transaction.rollback)

        technical_class_id = (
            await self.tx.execute(
                insert(technical_classes)
                .values(code=uuid4().hex[:10], name="Audit test")
                .returning(technical_classes.c.id)
            )
        ).scalar_one()
        self.model_id = (
            await self.tx.execute(
                insert(models)
                .values(
                    technical_class_id=technical_class_id,
                    brand="AuditBrand",
                    name="AuditModel",
                    body_type="sedan",
                    energy_type="fuel",
                    fuel_type="petrol",
                    engine_power=100,
                    engine_displacement=1600,
                    transmission_type="automatic",
                    seat_count=5,
                    base_price=100,
                )
                .returning(models.c.id)
            )
        ).scalar_one()

    async def _vehicle_audit_rows(self, vehicle_id: int) -> list[dict[str, object]]:
        result = await self.tx.execute(
            select(vehicle_audit)
            .where(vehicle_audit.c.vehicle_id == vehicle_id)
            .order_by(vehicle_audit.c.id)
        )
        return [dict(row) for row in result.mappings()]

    async def test_vehicle_audit_insert_update_noop_delete(self) -> None:
        registration = "A" + uuid4().hex[:8]
        vehicle_id = (
            await self.tx.execute(
                insert(vehicles)
                .values(registration_number=registration, model_id=self.model_id)
                .returning(vehicles.c.id)
            )
        ).scalar_one()

        rows = await self._vehicle_audit_rows(vehicle_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT"])
        inserted = rows[0]
        self.assertEqual(inserted["new_registration_number"], registration)
        self.assertEqual(inserted["new_model_id"], self.model_id)
        self.assertIs(inserted["new_require_repair"], False)
        self.assertIsNone(inserted["old_registration_number"])
        self.assertIsNotNone(inserted["changed_at"])
        self.assertTrue(inserted["changed_by"])

        # no-op UPDATE не должен добавлять запись аудита
        await self.tx.execute(
            update(vehicles)
            .where(vehicles.c.id == vehicle_id)
            .values(registration_number=registration)
        )
        self.assertEqual(len(await self._vehicle_audit_rows(vehicle_id)), 1)

        deleted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        await self.tx.execute(
            update(vehicles)
            .where(vehicles.c.id == vehicle_id)
            .values(require_repair=True, deleted_at=deleted_at)
        )
        rows = await self._vehicle_audit_rows(vehicle_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT", "UPDATE"])
        updated = rows[1]
        self.assertIs(updated["old_require_repair"], False)
        self.assertIs(updated["new_require_repair"], True)
        self.assertIsNone(updated["old_deleted_at"])
        self.assertEqual(updated["new_deleted_at"], deleted_at)

        await self.tx.execute(delete(vehicles).where(vehicles.c.id == vehicle_id))
        rows = await self._vehicle_audit_rows(vehicle_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT", "UPDATE", "DELETE"])
        deleted = rows[2]
        self.assertEqual(deleted["old_registration_number"], registration)
        self.assertIs(deleted["old_require_repair"], True)
        self.assertIsNone(deleted["new_registration_number"])

    async def _parking_audit_rows(self, parking_id: int) -> list[dict[str, object]]:
        result = await self.tx.execute(
            select(parking_audit)
            .where(parking_audit.c.parking_id == parking_id)
            .order_by(parking_audit.c.id)
        )
        return [dict(row) for row in result.mappings()]

    async def test_parking_audit_insert_update_noop_delete(self) -> None:
        boundary = geopolygon(
            [(55.0, 37.0), (55.0, 37.001), (55.001, 37.001), (55.001, 37.0)]
        )
        name = "Audit parking " + uuid4().hex
        parking_id = (
            await self.tx.execute(
                insert(parking_lots)
                .values(
                    name=name,
                    address="ул. Тестовая, 1",
                    location=geopoint(55.0005, 37.0005),
                    boundary=boundary,
                )
                .returning(parking_lots.c.id)
            )
        ).scalar_one()

        rows = await self._parking_audit_rows(parking_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT"])
        inserted = rows[0]
        self.assertEqual(inserted["new_name"], name)
        self.assertEqual(inserted["new_address"], "ул. Тестовая, 1")
        self.assertIsNotNone(inserted["new_boundary"])
        self.assertIsNone(inserted["old_name"])
        self.assertIsNotNone(inserted["changed_at"])
        self.assertTrue(inserted["changed_by"])

        await self.tx.execute(
            update(parking_lots)
            .where(parking_lots.c.id == parking_id)
            .values(name=name)
        )
        self.assertEqual(len(await self._parking_audit_rows(parking_id)), 1)

        await self.tx.execute(
            update(parking_lots)
            .where(parking_lots.c.id == parking_id)
            .values(name=f"{name} new", address=None)
        )
        rows = await self._parking_audit_rows(parking_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT", "UPDATE"])
        updated = rows[1]
        self.assertEqual(updated["old_name"], name)
        self.assertEqual(updated["new_name"], f"{name} new")
        self.assertEqual(updated["old_address"], "ул. Тестовая, 1")
        self.assertIsNone(updated["new_address"])

        await self.tx.execute(
            delete(parking_lots).where(parking_lots.c.id == parking_id)
        )
        rows = await self._parking_audit_rows(parking_id)
        self.assertEqual([row["op"] for row in rows], ["INSERT", "UPDATE", "DELETE"])
        self.assertEqual(rows[2]["old_name"], f"{name} new")
        self.assertIsNotNone(rows[2]["old_boundary"])
        self.assertIsNone(rows[2]["new_name"])
