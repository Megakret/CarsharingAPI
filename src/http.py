import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Path, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BeforeValidator, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.types import Message, Receive, Scope, Send

from src.database import engine
from src.generated.schemas import ErrorResponse

logger = logging.getLogger(__name__)


class ErrorResponseRoute(APIRoute):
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

        return handler

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Фиксация транзакции происходит за пределами get_route_handler.
        response_started = False

        async def send_response(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await super().handle(scope, receive, send_response)
        except SQLAlchemyError as exc:
            if response_started:
                raise
            logger.error("Ошибка доступа к базе данных (%s)", type(exc).__name__)
            response = JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content=ErrorResponse(
                    error="Ошибка сервера", description=None
                ).model_dump(exclude_none=True),
            )
            await response(scope, receive, send)


async def get_transaction() -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as tx:
        yield tx


Transaction = Annotated[AsyncConnection, Depends(get_transaction, scope="function")]


def _parse_integer_path_id(value: str) -> int:
    if not value.isascii() or not value.isdecimal():
        raise ValueError("Идентификатор должен состоять из цифр")
    return int(value)


PositivePathId = Annotated[int, Field(gt=0), BeforeValidator(_parse_integer_path_id)]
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
AUTH_RESPONSES = {
    **ERROR_RESPONSES,
    status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
}
AUTH_NOT_FOUND_RESPONSES = {
    **NOT_FOUND_RESPONSES,
    status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ErrorResponse},
}
