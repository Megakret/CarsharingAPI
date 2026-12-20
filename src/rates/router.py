from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BeforeValidator

from src.auth import AuthUser, require_role
from src.generated.schemas import (
    BillingUnit,
    Rate,
    RatesGetResponse,
    RatesPostResponse,
)
from src.http import (
    AUTH_NOT_FOUND_RESPONSES,
    AUTH_RESPONSES,
    ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
    ErrorResponseRoute,
    Transaction,
    parse_integer_path_id,
)
from src.rates.postgres_repository import PostgresRatesRepository
from src.rates.repository import InvalidRateError, RatesRepository
from src.rates.service import RateNotFoundError, RatesService
from src.tables.tables import UserRole

router = APIRouter(prefix="/rates", tags=["rates"], route_class=ErrorResponseRoute)


def get_repository() -> RatesRepository:
    return PostgresRatesRepository()


def get_rates_service(
    repository: Annotated[RatesRepository, Depends(get_repository)],
) -> RatesService:
    return RatesService(repository)


Service = Annotated[RatesService, Depends(get_rates_service)]
RateId = Annotated[
    int,
    Path(gt=0, le=2**31 - 1, description="Идентификатор тарифа"),
    BeforeValidator(parse_integer_path_id),
]
Admin = Annotated[AuthUser, Depends(require_role(UserRole.admin))]


@router.get(
    "",
    operation_id="get_rates",
    response_model=RatesGetResponse,
    responses=ERROR_RESPONSES,
)
async def get_rates(
    tx: Transaction,
    service: Service,
    rate_name: Annotated[
        str | None, Query(description="Название тарифа")
    ] = None,
    billing_units: Annotated[
        BillingUnit | None, Query(description="Единицы тарификации")
    ] = None,
) -> RatesGetResponse:
    return await service.get_rates(
        tx,
        rate_name=rate_name,
        billing_unit=billing_units,
    )


@router.post(
    "",
    operation_id="create_rate",
    response_model=RatesPostResponse,
    status_code=status.HTTP_201_CREATED,
    responses=AUTH_RESPONSES,
)
async def create_rate(
    rate: Rate,
    _admin: Admin,
    tx: Transaction,
    service: Service,
) -> RatesPostResponse:
    try:
        return await service.create_rate(tx, rate)
    except InvalidRateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get(
    "/{rate_id}",
    operation_id="get_rate",
    response_model=Rate,
    responses=NOT_FOUND_RESPONSES,
)
async def get_rate(
    rate_id: RateId,
    tx: Transaction,
    service: Service,
) -> Rate:
    try:
        return await service.get_rate(tx, rate_id)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc


@router.put(
    "/{rate_id}",
    operation_id="update_rate",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def update_rate(
    rate_id: RateId,
    rate: Rate,
    _admin: Admin,
    tx: Transaction,
    service: Service,
) -> None:
    try:
        await service.update_rate(tx, rate_id, rate)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc
    except InvalidRateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.delete(
    "/{rate_id}",
    operation_id="delete_rate",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    responses=AUTH_NOT_FOUND_RESPONSES,
)
async def delete_rate(
    rate_id: RateId,
    _admin: Admin,
    tx: Transaction,
    service: Service,
) -> None:
    try:
        await service.delete_rate(tx, rate_id)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc
    except InvalidRateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
