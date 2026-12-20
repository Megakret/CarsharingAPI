from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncConnection

from src.api_keys.repository import ApiKeyRecord, ApiKeysRepository
from src.auth import generate_api_key, hash_api_key
from src.cars.repository import CarNotFoundError
from src.generated.schemas import ApiKey, ApiKeyCreateResponse, ApiKeysGetResponse, Role
from src.tables.tables import ApiKeyRole


class ApiKeyNotFoundError(Exception):
    def __init__(self, api_key_id: int) -> None:
        self.api_key_id = api_key_id
        super().__init__(f"API key {api_key_id} not found")


class InvalidExpirationError(Exception):
    def __init__(self) -> None:
        super().__init__("expires_at must be in the future")


class ApiKeysService:
    def __init__(self, repository: ApiKeysRepository) -> None:
        self._repository = repository

    async def create_key(
        self,
        tx: AsyncConnection,
        *,
        name: str,
        role: Role,
        expires_at: datetime | None,
        car_id: int | None = None,
    ) -> ApiKeyCreateResponse:
        now = datetime.now(timezone.utc)
        if expires_at is not None and expires_at <= now:
            raise InvalidExpirationError()
        if car_id is not None and not await self._repository.lock_car_for_key(tx, car_id):
            raise CarNotFoundError("Автомобиль не найден")

        raw_key = generate_api_key()
        api_key_id = await self._repository.create(
            tx,
            name=name,
            role=ApiKeyRole(role.value),
            car_id=car_id,
            key_hash=hash_api_key(raw_key),
            created_at=now,
            expires_at=expires_at,
        )
        return ApiKeyCreateResponse(
            id=float(api_key_id),
            api_key=raw_key,
            name=name,
            role=role,
            car_id=car_id,
            created_at=now,
            expires_at=expires_at,
        )

    async def list_keys(
        self,
        tx: AsyncConnection,
        *,
        name: str | None,
        role: Role | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> ApiKeysGetResponse:
        records = await self._repository.list_keys(
            tx,
            name=name,
            role=ApiKeyRole(role.value) if role is not None else None,
            is_active=is_active,
            limit=limit,
            offset=offset,
        )
        return ApiKeysGetResponse(keys=[_to_api_key(record) for record in records])

    async def revoke_key(self, tx: AsyncConnection, api_key_id: int) -> None:
        if not await self._repository.exists(tx, api_key_id):
            raise ApiKeyNotFoundError(api_key_id)
        await self._repository.revoke(tx, api_key_id)


def _to_api_key(record: ApiKeyRecord) -> ApiKey:
    return ApiKey(
        id=float(record.id),
        name=record.name,
        role=Role(record.role.value),
        car_id=record.car_id,
        is_active=record.is_active,
        created_at=record.created_at,
        expires_at=record.expires_at,
        revoked_at=record.revoked_at,
    )
