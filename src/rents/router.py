from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import BeforeValidator

from src.auth import AuthUser, require_role
from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import CarNotFoundError, CarsRepository
from src.commands.postgres_repository import PostgresCommandsRepository
from src.commands.repository import CommandsRepository
from src.commands.service import CommandsService
from src.generated.schemas import (
    ErrorResponse,
    Rent,
    RentFinishResponse,
    RentStartRequest,
    RentStartResponse,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
    ErrorResponseRoute,
    Transaction,
    parse_integer_path_id,
)
from src.maintenance.postgres_repository import PostgresMaintenanceRepository
from src.maintenance.repository import MaintenanceRepository
from src.rates.service import RateNotFoundError
from src.rents.postgres_repository import PostgresRentsRepository
from src.rents.repository import (
    InvalidRentError,
    RentAccessError,
    RentConflictError,
    RentNotFoundError,
    RentsRepository,
)
from src.rents.service import RentsService
from src.tables.tables import UserRole
from src.users.postgres_repository import PostgresUsersRepository
from src.users.repository import UsersRepository

router = APIRouter(prefix="/cars", tags=["rents"], route_class=ErrorResponseRoute)


def get_repository() -> RentsRepository:
    return PostgresRentsRepository()


def get_cars_repository() -> CarsRepository:
    return PostgresCarsRepository()


def get_users_repository() -> UsersRepository:
    return PostgresUsersRepository()


def get_maintenance_repository() -> MaintenanceRepository:
    return PostgresMaintenanceRepository()


def get_commands_repository() -> CommandsRepository:
    return PostgresCommandsRepository()


def get_service(
    repository: Annotated[RentsRepository, Depends(get_repository)],
    cars: Annotated[CarsRepository, Depends(get_cars_repository)],
    users: Annotated[UsersRepository, Depends(get_users_repository)],
    maintenance: Annotated[MaintenanceRepository, Depends(get_maintenance_repository)],
    commands: Annotated[CommandsRepository, Depends(get_commands_repository)],
) -> RentsService:
    return RentsService(
        repository, cars, users, maintenance, CommandsService(commands, cars)
    )


Service = Annotated[RentsService, Depends(get_service)]
Renter = Annotated[AuthUser, Depends(require_role(UserRole.user, UserRole.admin))]
CarId = Annotated[
    int,
    Path(gt=0, le=2**31 - 1, description="Идентификатор автомобиля"),
    BeforeValidator(parse_integer_path_id),
]
RentId = Annotated[
    int, Path(gt=0, le=2**63 - 1), BeforeValidator(parse_integer_path_id)
]
CONFLICT_RESPONSES = {
    **AUTH_NOT_FOUND_RESPONSES,
    status.HTTP_409_CONFLICT: {"model": ErrorResponse},
}


@router.post(
    "/{car_id}/rents/start",
    operation_id="start_rent",
    status_code=status.HTTP_201_CREATED,
    response_model=RentStartResponse,
    responses=CONFLICT_RESPONSES,
)
async def start_rent(
    car_id: CarId,
    request: RentStartRequest,
    current: Renter,
    tx: Transaction,
    service: Service,
) -> RentStartResponse:
    try:
        return await service.start_rent(tx, car_id, current.id, request.rate_id)
    except (CarNotFoundError, RateNotFoundError) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except RentAccessError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except RentConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InvalidRentError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post(
    "/{car_id}/rents/{rent_id}",
    operation_id="get_rent",
    response_model=Rent,
    responses=CONFLICT_RESPONSES,
)
async def get_rent(
    car_id: CarId, rent_id: RentId, current: Renter, tx: Transaction, service: Service
) -> Rent:
    try:
        return await service.get_rent(tx, car_id, rent_id, current.id)
    except RentNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except RentAccessError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except RentConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post(
    "/{car_id}/rents/{rent_id}/finish",
    operation_id="finish_rent",
    status_code=status.HTTP_201_CREATED,
    response_model=RentFinishResponse,
    responses=CONFLICT_RESPONSES,
)
async def finish_rent(
    car_id: CarId, rent_id: RentId, current: Renter, tx: Transaction, service: Service
) -> RentFinishResponse:
    try:
        return await service.finish_rent(tx, car_id, rent_id, current.id)
    except (RentNotFoundError, CarNotFoundError) as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except RentAccessError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except RentConflictError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
