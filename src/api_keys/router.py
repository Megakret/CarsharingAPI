from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncConnection

from src.api_keys.postgres_repository import PostgresApiKeysRepository
from src.api_keys.repository import ApiKeysRepository
from src.api_keys.service import (
    ApiKeyNotFoundError,
    ApiKeysService,
    InvalidExpirationError,
)
from src.auth import AuthUser, require_role
from src.cars.repository import CarNotFoundError
from src.database import engine
from src.generated.schemas import (
    ApiKeyCreateRequest,
    ApiKeyCreateResponse,
    ApiKeysGetResponse,
    ErrorResponse,
    Role,
)
from src.tables.tables import UserRole

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


async def get_transaction() -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as tx:
        yield tx


def get_repository() -> ApiKeysRepository:
    return PostgresApiKeysRepository()


def get_api_keys_service(
    repository: Annotated[ApiKeysRepository, Depends(get_repository)],
) -> ApiKeysService:
    return ApiKeysService(repository)


Transaction = Annotated[AsyncConnection, Depends(get_transaction)]
Service = Annotated[ApiKeysService, Depends(get_api_keys_service)]
Admin = Annotated[AuthUser, Depends(require_role(UserRole.admin))]


@router.get(
    "",
    response_model=ApiKeysGetResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def get_api_keys(
    tx: Transaction,
    service: Service,
    _admin: Admin,
    name: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    role: Annotated[Role | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiKeysGetResponse:
    return await service.list_keys(
        tx, name=name, role=role, is_active=is_active, limit=limit, offset=offset
    )


@router.post(
    "",
    response_model=ApiKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def create_api_key(
    body: ApiKeyCreateRequest,
    tx: Transaction,
    service: Service,
    _admin: Admin,
) -> ApiKeyCreateResponse:
    try:
        return await service.create_key(
            tx, name=body.name, role=body.role, expires_at=body.expires_at, car_id=body.car_id
        )
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvalidExpirationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="expires_at должен быть в будущем",
        ) from exc


@router.delete(
    "/{api_key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def delete_api_key(
    api_key_id: int,
    tx: Transaction,
    service: Service,
    _admin: Admin,
) -> None:
    try:
        await service.revoke_key(tx, api_key_id)
    except ApiKeyNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API ключ не найден",
        ) from exc
