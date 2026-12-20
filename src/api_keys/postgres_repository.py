from datetime import datetime

from sqlalchemy import and_, func, insert, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from src.api_keys.repository import ApiKeyRecord, ApiKeysRepository
from src.tables.tables import ApiKeyRole, api_keys, vehicles


def _is_active() -> ColumnElement[bool]:
    """Выражение «ключ активен»: не отозван и не истёк."""
    return and_(
        api_keys.c.revoked_at.is_(None),
        or_(api_keys.c.expires_at.is_(None), api_keys.c.expires_at > func.now()),
    )


class PostgresApiKeysRepository(ApiKeysRepository):
    async def create(
        self,
        tx: AsyncConnection,
        *,
        name: str,
        role: ApiKeyRole,
        car_id: int | None,
        key_hash: str,
        created_at: datetime,
        expires_at: datetime | None,
    ) -> int:
        result = await tx.execute(
            insert(api_keys)
            .values(
                name=name,
                role=role,
                vehicle_id=car_id,
                key_hash=key_hash,
                created_at=created_at,
                expires_at=expires_at,
            )
            .returning(api_keys.c.id)
        )
        return result.scalar_one()

    async def lock_car_for_key(self, tx: AsyncConnection, car_id: int) -> bool:
        result = await tx.execute(
            select(vehicles.c.id)
            .where(vehicles.c.id == car_id, vehicles.c.deleted_at.is_(None))
            .with_for_update(read=True)
        )
        return result.scalar_one_or_none() is not None

    async def list_keys(
        self,
        tx: AsyncConnection,
        *,
        name: str | None,
        role: ApiKeyRole | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> list[ApiKeyRecord]:
        stmt = select(
            api_keys.c.id,
            api_keys.c.name,
            api_keys.c.role,
            api_keys.c.vehicle_id,
            api_keys.c.created_at,
            api_keys.c.expires_at,
            api_keys.c.revoked_at,
            _is_active().label("is_active"),
        )
        if name is not None:
            stmt = stmt.where(api_keys.c.name.ilike(f"%{name}%"))
        if role is not None:
            stmt = stmt.where(api_keys.c.role == role)
        if is_active is not None:
            stmt = stmt.where(_is_active() if is_active else not_(_is_active()))
        stmt = stmt.order_by(
            api_keys.c.created_at.desc(), api_keys.c.id.desc()
        ).limit(limit).offset(offset)

        result = await tx.execute(stmt)
        return [
            ApiKeyRecord(
                id=row.id,
                name=row.name,
                role=row.role,
                car_id=row.vehicle_id,
                is_active=row.is_active,
                created_at=row.created_at,
                expires_at=row.expires_at,
                revoked_at=row.revoked_at,
            )
            for row in result.all()
        ]

    async def exists(self, tx: AsyncConnection, api_key_id: int) -> bool:
        result = await tx.execute(
            select(api_keys.c.id).where(api_keys.c.id == api_key_id)
        )
        return result.scalar_one_or_none() is not None

    async def revoke(self, tx: AsyncConnection, api_key_id: int) -> None:
        await tx.execute(
            update(api_keys)
            .where(api_keys.c.id == api_key_id, api_keys.c.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
