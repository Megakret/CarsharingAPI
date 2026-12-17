from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.database import engine
from src.generated.schemas import (
    BillingUnit,
    ErrorResponse,
    Rate,
    RatesGetResponse,
    RatesPostResponse,
)
from src.rates.repository import RatesRepository
from src.rates.service import RateNotFoundError, RatesService

router = APIRouter(prefix="/rates", tags=["rates"])


def get_repository() -> RatesRepository:
    # TODO: вернуть PostgresRatesRepository, когда появится схема БД.
    raise NotImplementedError("RatesRepository implementation is not configured yet")


def get_rates_service(
    repository: Annotated[RatesRepository, Depends(get_repository)],
) -> RatesService:
    return RatesService(repository, engine)


Service = Annotated[RatesService, Depends(get_rates_service)]


@router.get(
    "",
    response_model=RatesGetResponse,
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def get_rates(
    service: Service,
    rate_name: Annotated[
        str | None, Query(description="Название тарифа")
    ] = None,
    billing_units: Annotated[
        BillingUnit | None, Query(description="Единицы тарификации")
    ] = None,
) -> RatesGetResponse:
    return await service.get_rates(
        rate_name=rate_name,
        billing_unit=billing_units,
    )

#TODO: Вернуться сюда, когда завезу авторизацию
@router.post(
    "",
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
    service: Service,
) -> RatesPostResponse:
    return await service.create_rate(rate)


@router.get(
    "/{rate_id}",
    response_model=Rate,
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ErrorResponse},
    },
)
async def get_rate(
    rate_id: int,
    service: Service,
) -> Rate:
    try:
        return await service.get_rate(rate_id)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc


@router.put(
    "/{rate_id}",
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
    rate_id: int,
    rate: Rate,
    service: Service,
) -> None:
    try:
        await service.update_rate(rate_id, rate)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc


@router.delete(
    "/{rate_id}",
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
    rate_id: int,
    service: Service,
) -> None:
    try:
        await service.delete_rate(rate_id)
    except RateNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Тариф не найден",
        ) from exc
