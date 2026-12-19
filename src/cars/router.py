from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.auth import ApiKeyIdentity, require_api_key_role
from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import (
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
)
from src.cars.service import CarsService
from src.generated.schemas import (
    Car,
    CarState,
    NearbyCarsRequest,
    NearbyCarsResponse,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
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
from src.tables.tables import ApiKeyRole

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
Sensor = Annotated[ApiKeyIdentity, Depends(require_api_key_role(ApiKeyRole.sensor))]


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
    "/{car_id}", operation_id="get_car", response_model=Car, responses=NOT_FOUND_RESPONSES
)
async def get_car(car_id: CarId, tx: Transaction, service: Service) -> Car:
    try:
        return await service.get_car(tx, car_id)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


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
