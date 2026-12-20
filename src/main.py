from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.api_keys.router import router as api_keys_router
from src.cars.router import router as cars_router
from src.commands.router import router as commands_router
from src.database import engine
from src.maintenance.router import router as maintenance_router
from src.parkings.router import router as parkings_router
from src.rates.router import router as rates_router
from src.rents.router import router as rents_router
from src.users.router import router as users_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await engine.dispose()


app = FastAPI(lifespan=lifespan)
app.include_router(rates_router)
app.include_router(parkings_router)
app.include_router(users_router)
app.include_router(api_keys_router)
# /cars/maintenance должен идти перед /cars/{car_id}.
app.include_router(maintenance_router)
app.include_router(commands_router)
app.include_router(rents_router)
app.include_router(cars_router)
