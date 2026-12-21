"""Пакетная загрузка данных с валидацией и обработкой ошибок.

- валидация: каждая запись проверяется Pydantic-схемой до вставки;
- пакетная загрузка: вставка чанками (BATCH_SIZE) внутри транзакции;
- обработка ошибок: невалидные записи пропускаются и считаются; ошибки СУБД
  (например, UNIQUE по email) откатывают только текущий чанк и фиксируются.

Демонстрация на таблице `users` (есть UNIQUE по email): каждая 20-я запись
имеет битую почту (валидация), первые две записи дублируют друг друга (ошибка
СУБД — чанк откатывается, загрузка продолжается).

Запуск из корня проекта:
    uv run python scripts/load_data.py
"""

import sys
from pathlib import Path

# При запуске скрипта напрямую (python scripts/load_data.py) корень проекта
# не попадает в sys.path, поэтому добавляем его вручную для импорта src.*.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import asyncio
import logging

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from src.config.config import SETTINGS
from src.tables.tables import users

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
TOTAL_RECORDS = 5000


class UserSeed(BaseModel):
    """Валидируемая запись пользователя для пакетной загрузки."""

    email: str = Field(min_length=3, max_length=255)
    password_hash: str = Field(min_length=1)
    role: str = "user"

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str) -> str:
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("некорректный email")
        return value

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        if value not in {"user", "admin"}:
            raise ValueError("неизвестная роль")
        return value


def generate_records(count: int):
    """Генерирует записи: первые две — дубли (ошибка СУБД), каждая 20-я — битая почта."""
    yield {"email": "duplicate@example.com", "password_hash": "hash-1", "role": "user"}
    yield {"email": "duplicate@example.com", "password_hash": "hash-2", "role": "user"}
    for i in range(3, count + 1):
        if i % 20 == 0:
            yield {"email": "bad-email", "password_hash": "hash", "role": "user"}
        else:
            yield {
                "email": f"seed-user-{i}@example.com",
                "password_hash": f"seed-hash-{i}",
                "role": "user",
            }


async def load() -> dict[str, int]:
    engine = create_async_engine(SETTINGS.migration_url, pool_pre_ping=True)
    try:
        valid: list[UserSeed] = []
        validation_errors = 0
        for raw in generate_records(TOTAL_RECORDS):
            try:
                valid.append(UserSeed.model_validate(raw))
            except ValidationError as exc:
                logger.warning("пропущена невалидная запись: %s", exc.errors()[0]["msg"])
                validation_errors += 1

        loaded = 0
        db_errors = 0
        for start in range(0, len(valid), BATCH_SIZE):
            batch = [record.model_dump() for record in valid[start : start + BATCH_SIZE]]
            async with engine.begin() as tx:
                try:
                    await tx.execute(insert(users), batch)
                except IntegrityError as exc:
                    db_errors += 1
                    logger.error("ошибка СУБД в чанке %d: %s", start // BATCH_SIZE, exc.orig)
                    continue
            loaded += len(batch)

        return {
            "total": TOTAL_RECORDS,
            "valid": len(valid),
            "loaded": loaded,
            "validation_errors": validation_errors,
            "db_errors": db_errors,
        }
    finally:
        await engine.dispose()


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    result = await load()
    logger.info(
        "Итог: всего=%d, валидных=%d, загружено=%d, невалидных=%d, ошибок СУБД=%d",
        result["total"],
        result["valid"],
        result["loaded"],
        result["validation_errors"],
        result["db_errors"],
    )


if __name__ == "__main__":
    asyncio.run(main())
