from datetime import datetime

from sqlalchemy import Table, and_, func, insert, not_, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.elements import ColumnElement

from src.api_keys.repository import ApiKeyRecord, ApiKeysRepository
from src.tables.tables import ApiKeyRole, maintenance_keys, sensor_keys, vehicles


def _is_active(table: Table) -> ColumnElement[bool]:
    """Выражение «ключ активен»: не отозван и не истёк."""
    return and_(
        table.c.revoked_at.is_(None),
        or_(table.c.expires_at.is_(None), table.c.expires_at > func.now()),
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
        if role == ApiKeyRole.sensor:
            result = await tx.execute(
                insert(sensor_keys)
                .values(
                    name=name,
                    vehicle_id=car_id,
                    key_hash=key_hash,
                    created_at=created_at,
                    expires_at=expires_at,
                )
                .returning(sensor_keys.c.id)
            )
        else:
            result = await tx.execute(
                insert(maintenance_keys)
                .values(
                    name=name,
                    key_hash=key_hash,
                    created_at=created_at,
                    expires_at=expires_at,
                )
                .returning(maintenance_keys.c.id)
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
        records: list[ApiKeyRecord] = []

        if role is None or role == ApiKeyRole.sensor:
            stmt = select(
                sensor_keys.c.id,
                sensor_keys.c.name,
                sensor_keys.c.created_at,
                sensor_keys.c.expires_at,
                sensor_keys.c.revoked_at,
                sensor_keys.c.vehicle_id.label("car_id"),
                _is_active(sensor_keys).label("is_active"),
            )
            if name is not None:
                stmt = stmt.where(sensor_keys.c.name.ilike(f"%{name}%"))
            if is_active is not None:
                stmt = stmt.where(
                    _is_active(sensor_keys) if is_active else not_(_is_active(sensor_keys))
                )
            records.extend(
                ApiKeyRecord(
                    id=row.id,
                    name=row.name,
                    role=ApiKeyRole.sensor,
                    car_id=row.car_id,
                    is_active=row.is_active,
                    created_at=row.created_at,
                    expires_at=row.expires_at,
                    revoked_at=row.revoked_at,
                )
                for row in (await tx.execute(stmt)).all()
            )

        if role is None or role == ApiKeyRole.maintenance:
            stmt = select(
                maintenance_keys.c.id,
                maintenance_keys.c.name,
                maintenance_keys.c.created_at,
                maintenance_keys.c.expires_at,
                maintenance_keys.c.revoked_at,
                null().label("car_id"),
                _is_active(maintenance_keys).label("is_active"),
            )
            if name is not None:
                stmt = stmt.where(maintenance_keys.c.name.ilike(f"%{name}%"))
            if is_active is not None:
                stmt = stmt.where(
                    _is_active(maintenance_keys)
                    if is_active
                    else not_(_is_active(maintenance_keys))
                )
            records.extend(
                ApiKeyRecord(
                    id=row.id,
                    name=row.name,
                    role=ApiKeyRole.maintenance,
                    car_id=row.car_id,
                    is_active=row.is_active,
                    created_at=row.created_at,
                    expires_at=row.expires_at,
                    revoked_at=row.revoked_at,
                )
                for row in (await tx.execute(stmt)).all()
            )

        records.sort(key=lambda record: (record.created_at, record.id), reverse=True)
        return records[offset : offset + limit]

    async def exists(self, tx: AsyncConnection, api_key_id: int) -> bool:
        for table in (sensor_keys, maintenance_keys):
            result = await tx.execute(
                select(table.c.id).where(table.c.id == api_key_id)
            )
            if result.scalar_one_or_none() is not None:
                return True
        return False

    async def revoke(self, tx: AsyncConnection, api_key_id: int) -> None:
        for table in (sensor_keys, maintenance_keys):
            result = await tx.execute(
                update(table)
                .where(table.c.id == api_key_id, table.c.revoked_at.is_(None))
                .values(revoked_at=func.now())
            )
            if result.rowcount:
                return
