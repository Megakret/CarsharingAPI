from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncConnection

from src.database import engine
from src.generated.schemas import (
    BillingUnit,
    ErrorResponse,
    Rate,
    RatesGetResponse,
    RatesPostResponse,
)
from src.http import ErrorResponseRoute
from src.rates.postgres_repository import PostgresRatesRepository
from src.rates.repository import InvalidRateError, RatesRepository
from src.rates.service import RateNotFoundError, RatesService

router = APIRouter(prefix="/rates", tags=["rates"], route_class=ErrorResponseRoute)


async def get_transaction() -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as tx:
        yield tx


def get_repository() -> RatesRepository:
    return PostgresRatesRepository()


def get_rates_service(
    repository: Annotated[RatesRepository, Depends(get_repository)],
) -> RatesService:
    return RatesService(repository)


Transaction = Annotated[AsyncConnection, Depends(get_transaction, scope="function")]
Service = Annotated[RatesService, Depends(get_rates_service)]
RateId = Annotated[int, Path(description="Идентификатор тарифа")]


@router.get(
    "",
    operation_id="get_rates",
    response_model=RatesGetResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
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
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def create_rate(
    rate: Rate,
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
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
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
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def update_rate(
    rate_id: RateId,
    rate: Rate,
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
    responses={
        status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def delete_rate(
    rate_id: RateId,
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
