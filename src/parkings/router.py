from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BeforeValidator

from src.auth import AuthUser, require_role
from src.generated.schemas import (
    NearbyParkingsRequest,
    NearbyParkingsResponse,
    Parking,
    ParkingPostResponse,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
    AUTH_RESPONSES,
    ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
    ErrorResponseRoute,
    Limit,
    Offset,
    Transaction,
    parse_integer_path_id,
)
from src.parkings.postgres_repository import PostgresParkingsRepository
from src.parkings.repository import ParkingsRepository
from src.parkings.service import (
    InvalidParkingDataError,
    ParkingNotFoundError,
    ParkingsService,
)
from src.tables.tables import UserRole

router = APIRouter(prefix="/parkings", tags=["parkings"], route_class=ErrorResponseRoute)


def get_repository() -> ParkingsRepository:
    return PostgresParkingsRepository()


def get_service(
    repository: Annotated[ParkingsRepository, Depends(get_repository)],
) -> ParkingsService:
    return ParkingsService(repository)


Service = Annotated[ParkingsService, Depends(get_service)]
ParkingId = Annotated[
    int,
    Path(gt=0, le=2**63 - 1, description="Идентификатор парковки"),
    BeforeValidator(parse_integer_path_id),
]
Admin = Annotated[AuthUser, Depends(require_role(UserRole.admin))]


@router.post(
    "/nearby",
    operation_id="get_nearby_parkings",
    response_model=NearbyParkingsResponse,
    responses=ERROR_RESPONSES,
)
async def get_nearby_parkings(
    request: NearbyParkingsRequest,
    tx: Transaction,
    service: Service,
    name: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=100,
            description="Поиск по части названия парковки без учёта регистра",
        ),
    ] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> NearbyParkingsResponse:
    try:
        return await service.get_nearby(
            tx, request.bounding_box, name=name, limit=limit, offset=offset
        )
    except InvalidParkingDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post(
    "",
    operation_id="create_parking",
    response_model=ParkingPostResponse,
    status_code=status.HTTP_201_CREATED,
    responses=AUTH_RESPONSES,
)
async def create_parking(
    parking: Parking, _admin: Admin, tx: Transaction, service: Service
) -> ParkingPostResponse:
    try:
        return await service.create_parking(tx, parking)
    except InvalidParkingDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get(
    "/{parking_id}",
    operation_id="get_parking",
    response_model=Parking,
    responses=NOT_FOUND_RESPONSES,
)
async def get_parking(parking_id: ParkingId, tx: Transaction, service: Service) -> Parking:
    try:
        return await service.get_parking(tx, parking_id)
    except ParkingNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.put(
    "/{parking_id}",
    operation_id="update_parking",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def update_parking(
    parking_id: ParkingId,
    parking: Parking,
    _admin: Admin,
    tx: Transaction,
    service: Service,
) -> None:
    try:
        await service.update_parking(tx, parking_id, parking)
    except ParkingNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvalidParkingDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.delete(
    "/{parking_id}",
    operation_id="delete_parking",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def delete_parking(
    parking_id: ParkingId, _admin: Admin, tx: Transaction, service: Service
) -> None:
    try:
        await service.delete_parking(tx, parking_id)
    except ParkingNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
