import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import (
    CarConflictError,
    CarNotFoundError,
    CarsRepository,
    InvalidCarDataError,
)
from src.cars.service import CarsService
from src.database import engine
from src.generated.schemas import (
    Car,
    CarsMaintenanceResponse,
    CarState,
    ErrorResponse,
    MaintenanceUpdateRequest,
    NearbyCarsRequest,
    NearbyCarsResponse,
)

logger = logging.getLogger(__name__)


class CarsRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original_handler(request)
            except HTTPException as exc:
                return JSONResponse(
                    status_code=exc.status_code,
                    headers=exc.headers,
                    content=ErrorResponse(
                        error=str(exc.detail), description=None
                    ).model_dump(exclude_none=True),
                )
            except RequestValidationError as exc:
                description = "; ".join(
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in exc.errors()
                )
                return JSONResponse(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    content=ErrorResponse(
                        error="Ошибка валидации", description=description
                    ).model_dump(exclude_none=True),
                )
            except SQLAlchemyError:
                logger.exception("Ошибка доступа к данным автомобилей")
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content=ErrorResponse(
                        error="Ошибка сервера", description=None
                    ).model_dump(exclude_none=True),
                )

        return handler


router = APIRouter(prefix="/cars", tags=["cars"], route_class=CarsRoute)


async def get_transaction() -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as tx:
        yield tx


def get_repository() -> CarsRepository:
    return PostgresCarsRepository()


def get_service(
    repository: Annotated[CarsRepository, Depends(get_repository)],
) -> CarsService:
    return CarsService(repository)


Transaction = Annotated[AsyncConnection, Depends(get_transaction)]
Service = Annotated[CarsService, Depends(get_service)]
CarId = Annotated[int, Path(gt=0, description="Идентификатор автомобиля")]
Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0)]

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
}
NOT_FOUND_RESPONSES = {
    **ERROR_RESPONSES,
    status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
}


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


# /maintenance должен идти перед /{car_id}.
@router.get(
    "/maintenance",
    operation_id="get_cars_for_maintenance",
    response_model=CarsMaintenanceResponse,
    responses=ERROR_RESPONSES,
)
async def get_cars_for_maintenance(
    tx: Transaction,
    service: Service,
    limit: Limit = 100,
    offset: Offset = 0,
) -> CarsMaintenanceResponse:
    return await service.get_maintenance(tx, limit=limit, offset=offset)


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
    responses=NOT_FOUND_RESPONSES,
)
async def update_car_state(
    car_id: CarId, state: CarState, tx: Transaction, service: Service
) -> None:
    try:
        await service.update_state(tx, car_id, state)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvalidCarDataError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.put(
    "/{car_id}/maintenance",
    operation_id="update_car_maintenance",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses={
        **NOT_FOUND_RESPONSES,
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
async def update_car_maintenance(
    car_id: CarId,
    request: MaintenanceUpdateRequest,
    tx: Transaction,
    service: Service,
) -> None:
    try:
        await service.update_maintenance(tx, car_id, request.state)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except CarConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
