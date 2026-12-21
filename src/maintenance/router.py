import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError

from src.auth import ApiKeyIdentity, require_api_key_role
from src.database import engine
from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import CarNotFoundError, CarsRepository
from src.generated.schemas import (
    CarsMaintenanceResponse,
    ErrorResponse,
    MaintenanceUpdateRequest,
    Reason,
    RepairRequirementUpdateRequest,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
    AUTH_RESPONSES,
    CarId,
    ErrorResponseRoute,
    Limit,
    Offset,
    Transaction,
)
from src.maintenance.postgres_repository import PostgresMaintenanceRepository
from src.maintenance.repository import MaintenanceConflictError, MaintenanceRepository
from src.maintenance.service import MaintenanceService
from src.tables.tables import ApiKeyRole

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/cars", tags=["maintenance"], route_class=ErrorResponseRoute
)


async def _refresh_maintenance_view(service: MaintenanceService) -> None:
    """Обновить MV после коммита мутации; ошибка refresh не валит запрос."""
    try:
        autocommit_engine = engine.execution_options(isolation_level="AUTOCOMMIT")
        async with autocommit_engine.connect() as conn:
            await service.refresh_maintenance_view(conn)
    except SQLAlchemyError:
        logger.exception("Не удалось обновить представление списка ТО")


def get_repository() -> MaintenanceRepository:
    return PostgresMaintenanceRepository()


def get_cars_repository() -> CarsRepository:
    return PostgresCarsRepository()


def get_service(
    repository: Annotated[MaintenanceRepository, Depends(get_repository)],
    cars_repository: Annotated[CarsRepository, Depends(get_cars_repository)],
) -> MaintenanceService:
    return MaintenanceService(repository, cars_repository)


Service = Annotated[MaintenanceService, Depends(get_service)]
Maintenance = Annotated[
    ApiKeyIdentity, Depends(require_api_key_role(ApiKeyRole.maintenance))
]


@router.get(
    "/maintenance",
    operation_id="get_cars_for_maintenance",
    response_model=CarsMaintenanceResponse,
    responses=AUTH_RESPONSES,
)
async def get_cars_for_maintenance(
    tx: Transaction,
    service: Service,
    _maintenance: Maintenance,
    limit: Limit = 100,
    offset: Offset = 0,
    is_rented: Annotated[
        bool | None, Query(description="Фильтр по наличию незавершённой аренды")
    ] = None,
    model_name: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=100,
            description="Поиск по части названия модели без учёта регистра",
        ),
    ] = None,
    reason: Annotated[
        Reason | None, Query(description="Причина обслуживания")
    ] = None,
) -> CarsMaintenanceResponse:
    return await service.get_maintenance(
        tx,
        limit=limit,
        offset=offset,
        is_rented=is_rented,
        model_name=model_name,
        reason=reason,
    )


@router.put(
    "/{car_id}/maintenance",
    operation_id="update_car_maintenance",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        **AUTH_NOT_FOUND_RESPONSES,
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
async def update_car_maintenance(
    car_id: CarId,
    request: MaintenanceUpdateRequest,
    service: Service,
    _maintenance: Maintenance,
) -> None:
    try:
        async with engine.begin() as tx:
            await service.update_maintenance(tx, car_id, request.state)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except MaintenanceConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await _refresh_maintenance_view(service)


@router.put(
    "/{car_id}/repair",
    operation_id="set_car_repair_requirement",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def set_car_repair_requirement(
    car_id: CarId,
    request: RepairRequirementUpdateRequest,
    service: Service,
    _maintenance: Maintenance,
) -> None:
    try:
        async with engine.begin() as tx:
            await service.set_repair_requirement(tx, car_id, request.require_repair)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    await _refresh_maintenance_view(service)
