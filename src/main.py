from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio.engine import create_async_engine

from config.config import SETTINGS

engine: AsyncEngine = create_async_engine(SETTINGS.database_url, pool_size=5, pool_pre_ping=True)

app = FastAPI()
