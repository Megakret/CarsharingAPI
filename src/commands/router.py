from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from src.auth import ApiKeyIdentity, require_api_key_role
from src.cars.postgres_repository import PostgresCarsRepository
from src.cars.repository import CarNotFoundError, CarsRepository
from src.commands.postgres_repository import PostgresCommandsRepository
from src.commands.repository import CommandNotFoundError, CommandsRepository
from src.commands.service import CommandsService
from src.generated.schemas import CarCommandAckRequest, CarCommandsResponse
from src.http import AUTH_NOT_FOUND_RESPONSES, CarId, ErrorResponseRoute, Transaction
from src.tables.tables import ApiKeyRole

router = APIRouter(prefix="/cars", tags=["commands"], route_class=ErrorResponseRoute)


def get_repository() -> CommandsRepository:
    return PostgresCommandsRepository()


def get_cars_repository() -> CarsRepository:
    return PostgresCarsRepository()


def get_service(
    repository: Annotated[CommandsRepository, Depends(get_repository)],
    cars_repository: Annotated[CarsRepository, Depends(get_cars_repository)],
) -> CommandsService:
    return CommandsService(repository, cars_repository)


Service = Annotated[CommandsService, Depends(get_service)]
Sensor = Annotated[ApiKeyIdentity, Depends(require_api_key_role(ApiKeyRole.sensor))]
CommandId = Annotated[int, Path(gt=0, description="Идентификатор команды")]


@router.get(
    "/{car_id}/commands",
    operation_id="get_car_commands",
    response_model=CarCommandsResponse,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def get_car_commands(
    car_id: CarId,
    tx: Transaction,
    service: Service,
    _sensor: Sensor,
) -> CarCommandsResponse:
    try:
        return await service.get_commands(tx, car_id)
    except CarNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post(
    "/{car_id}/commands/{command_id}/ack",
    operation_id="ack_car_command",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def ack_car_command(
    car_id: CarId,
    command_id: CommandId,
    request: CarCommandAckRequest,
    tx: Transaction,
    service: Service,
    _sensor: Sensor,
) -> None:
    try:
        await service.ack_command(tx, car_id, command_id, request.status)
    except CommandNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
