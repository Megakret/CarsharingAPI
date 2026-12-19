from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.auth import create_token, hash_password, verify_password
from src.config.config import SETTINGS
from src.generated.schemas import DocumentsVerificationStatus, DocumentType, Status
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


class DocumentAlreadyExistsError(Exception):
    def __init__(self, series: str, number: str) -> None:
        self.series = series
        self.number = number
        super().__init__(f"Document {series}/{number} already registered")


class InvalidScanFormatError(Exception):
    def __init__(self, field: str) -> None:
        self.field = field
        super().__init__(f"{field} must be a PDF")


class ScanNotFoundError(Exception):
    def __init__(self, document_type: str) -> None:
        self.document_type = document_type
        super().__init__(f"Scan for {document_type} not found")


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
        _validate_pdf(passport_scan, "passport_scan")
        _validate_pdf(driver_license_scan, "driver_license_scan")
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
        _validate_pdf(passport_scan, "passport_scan")
        _validate_pdf(driver_license_scan, "driver_license_scan")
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

    async def approve_document(
        self,
        tx: AsyncConnection,
        user_id: int,
        document_type: DocumentType,
        series: str,
        number: str,
    ) -> None:
        if not await self._repository.exists(tx, user_id):
            raise UserNotFoundError(user_id)
        try:
            if document_type is DocumentType.passport:
                await self._repository.upsert_passport(
                    tx,
                    user_id=user_id,
                    series=series,
                    number=number,
                    status=DocumentStatus.approved,
                )
            else:
                await self._repository.upsert_driver_license(
                    tx,
                    user_id=user_id,
                    series=series,
                    number=number,
                    status=DocumentStatus.approved,
                )
        except IntegrityError as exc:
            raise DocumentAlreadyExistsError(series, number) from exc

    async def reject_document(
        self, tx: AsyncConnection, user_id: int, document_type: DocumentType
    ) -> None:
        if not await self._repository.exists(tx, user_id):
            raise UserNotFoundError(user_id)
        if document_type is DocumentType.passport:
            await self._repository.upsert_passport(
                tx,
                user_id=user_id,
                series=None,
                number=None,
                status=DocumentStatus.rejected,
            )
        else:
            await self._repository.upsert_driver_license(
                tx,
                user_id=user_id,
                series=None,
                number=None,
                status=DocumentStatus.rejected,
            )

    async def get_scan_path(
        self, tx: AsyncConnection, user_id: int, document_type: DocumentType
    ) -> Path:
        if not await self._repository.exists(tx, user_id):
            raise UserNotFoundError(user_id)
        path = _scan_path(user_id, document_type)
        if not path.is_file():
            raise ScanNotFoundError(document_type.value)
        return path


def _to_status(value: DocumentStatus | None) -> Status:
    if value is None:
        return Status.pending
    return Status(value.value)


def _write_scans(user_id: int, passport_scan: bytes, driver_license_scan: bytes) -> None:
    directory = Path(SETTINGS.uploads_dir) / str(user_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "passport_scan").write_bytes(passport_scan)
    (directory / "driver_license_scan").write_bytes(driver_license_scan)


def _scan_path(user_id: int, document_type: DocumentType) -> Path:
    filename = (
        "passport_scan"
        if document_type is DocumentType.passport
        else "driver_license_scan"
    )
    return Path(SETTINGS.uploads_dir) / str(user_id) / filename


def _validate_pdf(data: bytes, field: str) -> None:
    if not data.startswith(b"%PDF-"):
        raise InvalidScanFormatError(field)
