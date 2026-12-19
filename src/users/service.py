from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.auth import create_token, hash_password, verify_password
from src.config.config import SETTINGS
from src.generated.schemas import DocumentsVerificationStatus, Status
from src.tables.tables import DocumentStatus, UserRole
from src.users.repository import UsersRepository


class UserNotFoundError(Exception):
    def __init__(self, key: str | int) -> None:
        self.key = key
        super().__init__(f"User {key} not found")


class InvalidPasswordError(Exception):
    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f"Invalid password for {email}")


class EmailAlreadyExistsError(Exception):
    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f"Email {email} already exists")


class UsersService:
    def __init__(self, repository: UsersRepository) -> None:
        self._repository = repository

    async def register(
        self,
        tx: AsyncConnection,
        *,
        email: str,
        password: str,
        passport_scan: bytes,
        driver_license_scan: bytes,
    ) -> int:
        if await self._repository.get_by_email(tx, email) is not None:
            raise EmailAlreadyExistsError(email)

        password_hash = hash_password(password)
        try:
            user_id = await self._repository.create(
                tx,
                email=email,
                password_hash=password_hash,
                role=UserRole.user,
                offer_acceptance_date=datetime.now(timezone.utc),
            )
        except IntegrityError as exc:
            # Гонка двух регистраций с одной почтой — срабатывает уникальный индекс.
            raise EmailAlreadyExistsError(email) from exc

        _write_scans(user_id, passport_scan, driver_license_scan)
        return user_id

    async def login(self, tx: AsyncConnection, email: str, password: str) -> str:
        user = await self._repository.get_by_email(tx, email)
        if user is None:
            raise UserNotFoundError(email)
        if not verify_password(password, user.password_hash):
            raise InvalidPasswordError(email)
        return create_token(user.id, user.role)

    async def update_scans(
        self,
        tx: AsyncConnection,
        user_id: int,
        passport_scan: bytes,
        driver_license_scan: bytes,
    ) -> None:
        if not await self._repository.exists(tx, user_id):
            raise UserNotFoundError(user_id)
        _write_scans(user_id, passport_scan, driver_license_scan)

    async def get_scans_status(
        self, tx: AsyncConnection, user_id: int
    ) -> DocumentsVerificationStatus:
        if not await self._repository.exists(tx, user_id):
            raise UserNotFoundError(user_id)
        passport_status = await self._repository.get_passport_status(tx, user_id)
        driver_license_status = await self._repository.get_driver_license_status(
            tx, user_id
        )
        return DocumentsVerificationStatus(
            passport_status=_to_status(passport_status),
            driver_license_status=_to_status(driver_license_status),
        )


def _to_status(value: DocumentStatus | None) -> Status:
    if value is None:
        return Status.pending
    return Status(value.value)


def _write_scans(user_id: int, passport_scan: bytes, driver_license_scan: bytes) -> None:
    directory = Path(SETTINGS.uploads_dir) / str(user_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "passport_scan").write_bytes(passport_scan)
    (directory / "driver_license_scan").write_bytes(driver_license_scan)
