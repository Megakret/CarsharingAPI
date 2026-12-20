from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy.exc import DBAPIError, IntegrityError

from src.auth import ApiKeyIdentity, AuthUser, require_api_key_role, require_role
from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import (
    CarConflictError,
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
)
from src.cars.service import CarsService
from src.generated.schemas import (
    CarDetails,
    CarPostResponse,
    CarState,
    CarWriteRequest,
    ErrorResponse,
    NearbyCarsRequest,
    NearbyCarsResponse,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
    AUTH_RESPONSES,
    ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
    CarId,
    ErrorResponseRoute,
    Limit,
    Offset,
    Transaction,
)
from src.maintenance.postgres_repository import PostgresMaintenanceRepository
from src.maintenance.repository import MaintenanceRepository
from src.maintenance.service import MaintenanceService
from src.tables.tables import ApiKeyRole, UserRole

router = APIRouter(prefix="/cars", tags=["cars"], route_class=ErrorResponseRoute)


def get_repository() -> CarsRepository:
    return PostgresCarsRepository()


def get_maintenance_repository() -> MaintenanceRepository:
    return PostgresMaintenanceRepository()


def get_service(
    repository: Annotated[CarsRepository, Depends(get_repository)],
    maintenance_repository: Annotated[
        MaintenanceRepository, Depends(get_maintenance_repository)
    ],
) -> CarsService:
    return CarsService(repository, MaintenanceService(maintenance_repository, repository))


Service = Annotated[CarsService, Depends(get_service)]
Admin = Annotated[AuthUser, Depends(require_role(UserRole.admin))]
Sensor = Annotated[ApiKeyIdentity, Depends(require_api_key_role(ApiKeyRole.sensor))]
CONFLICT_RESPONSE = {status.HTTP_409_CONFLICT: {"model": ErrorResponse}}


def _car_write_http_error(exc: IntegrityError) -> HTTPException:
    if (
        isinstance(exc.orig, UniqueViolation)
        and exc.orig.diag.constraint_name == "uq_vehicles_registration_number"
    ):
        return HTTPException(
            status.HTTP_409_CONFLICT, "Автомобиль с таким госномером уже существует"
        )
    if (
        isinstance(exc.orig, ForeignKeyViolation)
        and exc.orig.diag.constraint_name == "fk_vehicles_model_id_models"
    ):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Модель автомобиля не найдена"
        )
    raise exc


@router.post(
    "",
    operation_id="create_car",
    response_model=CarPostResponse,
    status_code=status.HTTP_201_CREATED,
    responses={**AUTH_RESPONSES, **CONFLICT_RESPONSE},
)
async def create_car(
    car: CarWriteRequest, _admin: Admin, tx: Transaction, service: Service
) -> CarPostResponse:
    try:
        return await service.create_car(tx, car)
    except IntegrityError as exc:
        raise _car_write_http_error(exc) from exc


@router.post(
    "/nearby",
    operation_id="get_nearby_cars",
    response_model=NearbyCarsResponse,
    responses=ERROR_RESPONSES,
)
async def get_nearby_cars(
    request: NearbyCarsRequest,
    tx: Transaction,
    service: Service,
    model_name: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> NearbyCarsResponse:
    try:
        return await service.get_nearby(
            tx, request.bounding_box, model_name=model_name, limit=limit, offset=offset
        )
    except InvalidCarDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get(
    "/{car_id}",
    operation_id="get_car",
    response_model=CarDetails,
    response_model_exclude_unset=True,
    responses=NOT_FOUND_RESPONSES,
)
async def get_car(car_id: CarId, tx: Transaction, service: Service) -> CarDetails:
    try:
        return await service.get_car(tx, car_id)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.put(
    "/{car_id}",
    operation_id="update_car",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={**AUTH_NOT_FOUND_RESPONSES, **CONFLICT_RESPONSE},
)
async def update_car(
    car_id: CarId, car: CarWriteRequest, _admin: Admin, tx: Transaction, service: Service
) -> None:
    try:
        await service.update_car(tx, car_id, car)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except IntegrityError as exc:
        raise _car_write_http_error(exc) from exc


@router.delete(
    "/{car_id}",
    operation_id="delete_car",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={**AUTH_NOT_FOUND_RESPONSES, **CONFLICT_RESPONSE},
)
async def delete_car(car_id: CarId, _admin: Admin, tx: Transaction, service: Service) -> None:
    try:
        await service.delete_car(tx, car_id)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except CarConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.put(
    "/{car_id}/state",
    operation_id="update_car_state",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def update_car_state(
    car_id: CarId,
    state: CarState,
    tx: Transaction,
    service: Service,
    _sensor: Sensor,
) -> None:
    try:
        await service.update_state(tx, car_id, state)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvalidCarDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) == "P0001":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc.orig).splitlines()[0]
            ) from exc
        raise
