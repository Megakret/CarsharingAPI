from datetime import datetime

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from src.tables.tables import (
    DocumentStatus,
    UserRole,
    driver_licenses,
    passports,
    users,
)
from src.users.repository import UserRecord, UsersRepository


class PostgresUsersRepository(UsersRepository):
    async def get_by_email(self, tx: AsyncConnection, email: str) -> UserRecord | None:
        result = await tx.execute(select(users).where(users.c.email == email))
        row = result.first()
        if row is None:
            return None
        return UserRecord(
            id=row.id,
            email=row.email,
            password_hash=row.password_hash,
            role=row.role,
        )

    async def create(
        self,
        tx: AsyncConnection,
        *,
        email: str,
        password_hash: str,
        role: UserRole,
        offer_acceptance_date: datetime,
    ) -> int:
        result = await tx.execute(
            insert(users)
            .values(
                email=email,
                password_hash=password_hash,
                role=role,
                offer_acceptance_date=offer_acceptance_date,
            )
            .returning(users.c.id)
        )
        return result.scalar_one()

    async def exists(self, tx: AsyncConnection, user_id: int) -> bool:
        result = await tx.execute(select(users.c.id).where(users.c.id == user_id))
        return result.scalar_one_or_none() is not None

    async def get_passport_status(
        self, tx: AsyncConnection, user_id: int
    ) -> DocumentStatus | None:
        result = await tx.execute(
            select(passports.c.status).where(passports.c.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_driver_license_status(
        self, tx: AsyncConnection, user_id: int
    ) -> DocumentStatus | None:
        result = await tx.execute(
            select(driver_licenses.c.status).where(
                driver_licenses.c.user_id == user_id
            )
        )
        return result.scalar_one_or_none()
