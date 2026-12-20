"""Аутентификация и авторизация: JWT и хэширование паролей.

Здесь собраны низкоуровневые утилиты безопасности и FastAPI-зависимость
`require_role`, которая проверяет Bearer-токен и принадлежность пользователя
к разрешённым ролям. Роль указывается на месте подключения к ручке:

    current: Annotated[AuthUser, Depends(require_role(UserRole.admin))]
"""

import hashlib
import secrets
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_, select

from src.config.config import SETTINGS
from src.database import engine
from src.http import CarId
from src.tables.tables import ApiKeyRole, UserRole, maintenance_keys, sensor_keys

_bearer_scheme = HTTPBearer(
    auto_error=False, scheme_name="bearerAuth", bearerFormat="JWT"
)
_api_key_scheme = APIKeyHeader(
    name="X-Api-Key", auto_error=False, scheme_name="apiKeyAuth"
)


@dataclass(frozen=True)
class AuthUser:
    """Пользователь, извлечённый из JWT-токена."""

    id: int
    role: UserRole


def hash_password(password: str) -> str:
    """Вернуть bcrypt-хэш пароля (соль генерируется автоматически)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Проверить пароль против сохранённого хэша."""
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        return False


def create_token(user_id: int, role: UserRole) -> str:
    """Создать JWT с полями sub, role, iat, exp."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(minutes=SETTINGS.jwt_expires_minutes),
    }
    return jwt.encode(payload, SETTINGS.jwt_secret, algorithm=SETTINGS.jwt_algorithm)


def _decode_token(token: str) -> AuthUser:
    try:
        payload = jwt.decode(
            token, SETTINGS.jwt_secret, algorithms=[SETTINGS.jwt_algorithm]
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не авторизован",
        ) from exc

    sub = payload.get("sub")
    role_raw = payload.get("role")
    if sub is None or role_raw is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не авторизован",
        )
    try:
        user_id = int(sub)
        role = UserRole(role_raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не авторизован",
        ) from exc
    return AuthUser(id=user_id, role=role)


def require_role(*roles: UserRole) -> Callable[..., Coroutine[Any, Any, AuthUser]]:
    """Вернуть зависимость, проверяющую токен и принадлежность к ролям."""

    async def dependency(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
        ],
    ) -> AuthUser:
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Пользователь не авторизован",
            )
        user = _decode_token(credentials.credentials)
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="У пользователя нет прав",
            )
        return user

    return dependency


def generate_api_key() -> str:
    """Сгенерировать случайный API-ключ (возвращается один раз при создании)."""
    return secrets.token_urlsafe(32)


def hash_api_key(raw_key: str) -> str:
    """Вернуть SHA-256-хэш API-ключа для хранения в `api_keys.key_hash`."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApiKeyIdentity:
    """Служба или датчик, опознанные по API-ключу."""

    id: int
    role: ApiKeyRole
    car_id: int | None


def require_api_key_role(
    *roles: ApiKeyRole,
) -> Callable[..., Coroutine[Any, Any, ApiKeyIdentity]]:
    """Вернуть зависимость, проверяющую `X-Api-Key` и роль ключа."""

    async def dependency(
        api_key: Annotated[str | None, Depends(_api_key_scheme)] = None,
    ) -> ApiKeyIdentity:
        if api_key is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Не авторизован",
            )
        key_hash = hash_api_key(api_key)
        async with engine.connect() as conn:
            sensor = (
                await conn.execute(
                    select(sensor_keys.c.id, sensor_keys.c.vehicle_id).where(
                        sensor_keys.c.key_hash == key_hash,
                        sensor_keys.c.revoked_at.is_(None),
                        or_(
                            sensor_keys.c.expires_at.is_(None),
                            sensor_keys.c.expires_at > func.now(),
                        ),
                    )
                )
            ).first()
            if sensor is not None:
                identity = ApiKeyIdentity(
                    id=sensor.id, role=ApiKeyRole.sensor, car_id=sensor.vehicle_id
                )
            else:
                maintenance = (
                    await conn.execute(
                        select(maintenance_keys.c.id).where(
                            maintenance_keys.c.key_hash == key_hash,
                            maintenance_keys.c.revoked_at.is_(None),
                            or_(
                                maintenance_keys.c.expires_at.is_(None),
                                maintenance_keys.c.expires_at > func.now(),
                            ),
                        )
                    )
                ).first()
                if maintenance is None:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Не авторизован",
                    )
                identity = ApiKeyIdentity(
                    id=maintenance.id, role=ApiKeyRole.maintenance, car_id=None
                )
        if identity.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет доступа",
            )
        return identity

    return dependency


async def require_sensor_key(
    car_id: CarId,
    identity: Annotated[ApiKeyIdentity, Depends(require_api_key_role(ApiKeyRole.sensor))],
) -> ApiKeyIdentity:
    if identity.car_id != car_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Нет доступа к автомобилю")
    return identity
