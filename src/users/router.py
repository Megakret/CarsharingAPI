from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncConnection

from src.auth import AuthUser, require_role
from src.database import engine
from src.generated.schemas import (
    DocumentApproveRequest,
    DocumentsVerificationStatus,
    DocumentType,
    ErrorResponse,
    RentHistoryResponse,
    UserLoginRequest,
    UserLoginResponse,
    UserRegisterResponse,
)
from src.http import AUTH_RESPONSES, ErrorResponseRoute, Limit, Offset
from src.tables.tables import UserRole
from src.users.postgres_repository import PostgresUsersRepository
from src.users.repository import UsersRepository
from src.users.service import (
    DocumentAlreadyExistsError,
    EmailAlreadyExistsError,
    InvalidPasswordError,
    InvalidScanFormatError,
    ScanNotFoundError,
    UserNotFoundError,
    UsersService,
)

router = APIRouter(prefix="/users", tags=["users"])


async def get_transaction() -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as tx:
        yield tx


def get_repository() -> UsersRepository:
    return PostgresUsersRepository()


def get_users_service(
    repository: Annotated[UsersRepository, Depends(get_repository)],
) -> UsersService:
    return UsersService(repository)


Transaction = Annotated[AsyncConnection, Depends(get_transaction)]
Service = Annotated[UsersService, Depends(get_users_service)]
Admin = Annotated[AuthUser, Depends(require_role(UserRole.admin))]


async def get_rent_history(
    current: Annotated[AuthUser, Depends(require_role(UserRole.user, UserRole.admin))],
    tx: Transaction,
    service: Service,
    limit: Limit = 100,
    offset: Offset = 0,
) -> RentHistoryResponse:
    return await service.get_rent_history(tx, current.id, limit=limit, offset=offset)


router.add_api_route(
    "/me/rents",
    get_rent_history,
    methods=["GET"],
    operation_id="get_rent_history",
    response_model=RentHistoryResponse,
    responses=AUTH_RESPONSES,
    route_class_override=ErrorResponseRoute,
)


@router.post(
    "/login",
    response_model=UserLoginResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def login(
    body: UserLoginRequest,
    tx: Transaction,
    service: Service,
) -> UserLoginResponse:
    try:
        token = await service.login(tx, body.email, body.password)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователя с такой почтой не существует",
        ) from exc
    except InvalidPasswordError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Неправильный пароль",
        ) from exc
    return UserLoginResponse(token=token)


@router.post(
    "/register",
    response_model=UserRegisterResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def register(
    tx: Transaction,
    service: Service,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    passport_scan: Annotated[UploadFile, File()],
    driver_license_scan: Annotated[UploadFile, File()],
) -> UserRegisterResponse:
    try:
        user_id = await service.register(
            tx,
            email=email,
            password=password,
            passport_scan=await passport_scan.read(),
            driver_license_scan=await driver_license_scan.read(),
        )
    except EmailAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь с такой почтой уже существует",
        ) from exc
    except InvalidScanFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{exc.field} должен быть в формате PDF",
        ) from exc
    return UserRegisterResponse(id=float(user_id))


@router.put(
    "/{user_id}/scans",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def update_scans(
    user_id: int,
    passport_scan: Annotated[UploadFile, File()],
    driver_license_scan: Annotated[UploadFile, File()],
    tx: Transaction,
    service: Service,
    current: Annotated[AuthUser, Depends(require_role(UserRole.user, UserRole.admin))],
) -> None:
    if current.role == UserRole.user and current.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="У пользователя нет доступа к этому пользователю",
        )
    try:
        await service.update_scans(
            tx,
            user_id,
            passport_scan=await passport_scan.read(),
            driver_license_scan=await driver_license_scan.read(),
        )
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        ) from exc
    except InvalidScanFormatError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{exc.field} должен быть в формате PDF",
        ) from exc


@router.get(
    "/{user_id}/scans/status",
    response_model=DocumentsVerificationStatus,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def get_scans_status(
    user_id: int,
    tx: Transaction,
    service: Service,
    current: Annotated[AuthUser, Depends(require_role(UserRole.user, UserRole.admin))],
) -> DocumentsVerificationStatus:
    if current.role == UserRole.user and current.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="У пользователя нет доступа к этому пользователю",
        )
    try:
        return await service.get_scans_status(tx, user_id)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        ) from exc


@router.get(
    "/{user_id}/scans/{document_type}",
    responses={
        status.HTTP_200_OK: {
            "description": "Скан документа (PDF)",
            "content": {"application/pdf": {}},
        },
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def get_document_scan(
    user_id: int,
    document_type: DocumentType,
    tx: Transaction,
    service: Service,
    _admin: Admin,
) -> FileResponse:
    try:
        path = await service.get_scan_path(tx, user_id, document_type)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        ) from exc
    except ScanNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Скан не найден",
        ) from exc
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{document_type.value}_scan.pdf",
    )


@router.post(
    "/{user_id}/{document_type}/approve",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def approve_document(
    user_id: int,
    document_type: DocumentType,
    body: DocumentApproveRequest,
    tx: Transaction,
    service: Service,
    _admin: Admin,
) -> None:
    try:
        await service.approve_document(tx, user_id, document_type, body.series, body.number)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        ) from exc
    except DocumentAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Документ с такими серией и номером уже зарегистрирован",
        ) from exc


@router.post(
    "/{user_id}/{document_type}/reject",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def reject_document(
    user_id: int,
    document_type: DocumentType,
    tx: Transaction,
    service: Service,
    _admin: Admin,
) -> None:
    try:
        await service.reject_document(tx, user_id, document_type)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Пользователь не найден",
        ) from exc
