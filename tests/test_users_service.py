"""Интеграционные тесты сервиса пользователей на реальной БД.

Каждый тест выполняется внутри явной транзакции, которая в конце всегда
откатывается (rollback), поэтому база остаётся неизменной. Сканы пишутся во
временный каталог, а не в рабочий `uploads_dir`.

Для запуска нужен поднятый PostgreSQL с применёнными миграциями
(`alembic upgrade head`).
"""

import tempfile
import unittest
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from src.config.config import SETTINGS
from src.generated.schemas import DocumentType, Status
from src.users.postgres_repository import PostgresUsersRepository
from src.users.service import (
    DocumentAlreadyExistsError,
    EmailAlreadyExistsError,
    InvalidPasswordError,
    InvalidScanFormatError,
    ScanNotFoundError,
    UserNotFoundError,
    UsersService,
)

PASSPORT_PDF = b"%PDF-1.4\npassport scan"
DRIVER_LICENSE_PDF = b"%PDF-1.4\ndriver license scan"
UPDATED_PASSPORT_PDF = b"%PDF-1.4\nupdated passport scan"
UPDATED_DRIVER_LICENSE_PDF = b"%PDF-1.4\nupdated driver license scan"


class UsersServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tempdir = tempfile.TemporaryDirectory()
        self._old_uploads_dir = SETTINGS.uploads_dir
        SETTINGS.uploads_dir = self._tempdir.name
        # Свежий engine на каждый тест: IsolatedAsyncioTestCase создаёт новый
        # event loop, поэтому глобальный пул переиспользовать нельзя.
        self._engine = create_async_engine(SETTINGS.migration_url, pool_pre_ping=True)
        self.service = UsersService(PostgresUsersRepository())

    async def asyncTearDown(self) -> None:
        await self._engine.dispose()
        SETTINGS.uploads_dir = self._old_uploads_dir
        self._tempdir.cleanup()

    async def _run(self, fn: Callable[[AsyncConnection], Awaitable[Any]]) -> Any:
        async with self._engine.connect() as conn:
            try:
                return await fn(conn)
            finally:
                await conn.rollback()

    async def test_register_creates_user_and_writes_scans(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            user_id = await self.service.register(
                tx,
                email="user@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            self.assertIsInstance(user_id, int)
            passport_path = await self.service.get_scan_path(
                tx, user_id, DocumentType.passport
            )
            license_path = await self.service.get_scan_path(
                tx, user_id, DocumentType.driver_license
            )
            self.assertEqual(passport_path.read_bytes(), PASSPORT_PDF)
            self.assertEqual(license_path.read_bytes(), DRIVER_LICENSE_PDF)

        await self._run(scenario)

    async def test_register_rejects_duplicate_email(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self.service.register(
                tx,
                email="dup@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            with self.assertRaises(EmailAlreadyExistsError):
                await self.service.register(
                    tx,
                    email="dup@example.com",
                    password="another",
                    passport_scan=PASSPORT_PDF,
                    driver_license_scan=DRIVER_LICENSE_PDF,
                )

        await self._run(scenario)

    async def test_register_rejects_non_pdf_scan(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            with self.assertRaises(InvalidScanFormatError):
                await self.service.register(
                    tx,
                    email="bad-scan@example.com",
                    password="password",
                    passport_scan=b"not a pdf",
                    driver_license_scan=DRIVER_LICENSE_PDF,
                )

        await self._run(scenario)

    async def test_login_returns_token(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self.service.register(
                tx,
                email="login@example.com",
                password="secret",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            token = await self.service.login(tx, "login@example.com", "secret")
            self.assertIsInstance(token, str)
            self.assertTrue(token)

        await self._run(scenario)

    async def test_login_rejects_wrong_password(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            await self.service.register(
                tx,
                email="login@example.com",
                password="secret",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            with self.assertRaises(InvalidPasswordError):
                await self.service.login(tx, "login@example.com", "wrong")

        await self._run(scenario)

    async def test_login_rejects_unknown_email(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            with self.assertRaises(UserNotFoundError):
                await self.service.login(tx, "nobody@example.com", "secret")

        await self._run(scenario)

    async def test_get_scans_status_is_pending_for_new_user(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            user_id = await self.service.register(
                tx,
                email="status@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            status = await self.service.get_scans_status(tx, user_id)
            self.assertEqual(status.passport_status, Status.pending)
            self.assertEqual(status.driver_license_status, Status.pending)

        await self._run(scenario)

    async def test_approve_document_sets_approved_status(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            user_id = await self.service.register(
                tx,
                email="approve@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            await self.service.approve_document(
                tx, user_id, DocumentType.passport, "1234", "123456"
            )
            status = await self.service.get_scans_status(tx, user_id)
            self.assertEqual(status.passport_status, Status.approved)
            self.assertEqual(status.driver_license_status, Status.pending)

        await self._run(scenario)

    async def test_reject_document_sets_rejected_status(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            user_id = await self.service.register(
                tx,
                email="reject@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            await self.service.reject_document(tx, user_id, DocumentType.passport)
            status = await self.service.get_scans_status(tx, user_id)
            self.assertEqual(status.passport_status, Status.rejected)
            self.assertEqual(status.driver_license_status, Status.pending)

        await self._run(scenario)

    async def test_approve_duplicate_document_raises_conflict(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            first = await self.service.register(
                tx,
                email="first@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            second = await self.service.register(
                tx,
                email="second@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            await self.service.approve_document(
                tx, first, DocumentType.passport, "1234", "123456"
            )
            with self.assertRaises(DocumentAlreadyExistsError):
                await self.service.approve_document(
                    tx, second, DocumentType.passport, "1234", "123456"
                )

        await self._run(scenario)

    async def test_get_scan_path_missing_file_raises(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            user_id = await self.service.register(
                tx,
                email="nofile@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            (Path(SETTINGS.uploads_dir) / str(user_id) / "passport_scan").unlink()
            with self.assertRaises(ScanNotFoundError):
                await self.service.get_scan_path(tx, user_id, DocumentType.passport)

        await self._run(scenario)

    async def test_two_full_registration_cycles(self) -> None:
        async def scenario(tx: AsyncConnection) -> None:
            # Цикл 1: регистрация -> получение сканов -> approve.
            first = await self.service.register(
                tx,
                email="cycle1@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            first_scan = await self.service.get_scan_path(
                tx, first, DocumentType.passport
            )
            self.assertEqual(first_scan.read_bytes(), PASSPORT_PDF)

            await self.service.approve_document(
                tx, first, DocumentType.passport, "1234", "123456"
            )
            first_status = await self.service.get_scans_status(tx, first)
            self.assertEqual(first_status.passport_status, Status.approved)
            self.assertEqual(first_status.driver_license_status, Status.pending)

            # Цикл 2: регистрация -> получение сканов -> reject ->
            # обновление сканов -> получение сканов -> approve.
            second = await self.service.register(
                tx,
                email="cycle2@example.com",
                password="password",
                passport_scan=PASSPORT_PDF,
                driver_license_scan=DRIVER_LICENSE_PDF,
            )
            second_scan = await self.service.get_scan_path(
                tx, second, DocumentType.passport
            )
            self.assertEqual(second_scan.read_bytes(), PASSPORT_PDF)

            await self.service.reject_document(tx, second, DocumentType.passport)
            rejected_status = await self.service.get_scans_status(tx, second)
            self.assertEqual(rejected_status.passport_status, Status.rejected)

            await self.service.update_scans(
                tx,
                second,
                passport_scan=UPDATED_PASSPORT_PDF,
                driver_license_scan=UPDATED_DRIVER_LICENSE_PDF,
            )
            updated_scan = await self.service.get_scan_path(
                tx, second, DocumentType.passport
            )
            self.assertEqual(updated_scan.read_bytes(), UPDATED_PASSPORT_PDF)

            await self.service.approve_document(
                tx, second, DocumentType.passport, "5678", "567890"
            )
            second_status = await self.service.get_scans_status(tx, second)
            self.assertEqual(second_status.passport_status, Status.approved)
            self.assertEqual(second_status.driver_license_status, Status.pending)

        await self._run(scenario)
