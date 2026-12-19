"""Аутентификация и авторизация: JWT и хэширование паролей.

Здесь собраны низкоуровневые утилиты безопасности и FastAPI-зависимость
`require_role`, которая проверяет Bearer-токен и принадлежность пользователя
к разрешённым ролям. Роль указывается на месте подключения к ручке:

    current: Annotated[AuthUser, Depends(require_role(UserRole.admin))]
"""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.config.config import SETTINGS
from src.tables.tables import UserRole

_bearer_scheme = HTTPBearer(auto_error=False)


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
