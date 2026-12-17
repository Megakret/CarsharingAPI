from fastapi import FastAPI
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio.engine import create_async_engine

from config.config import SETTINGS

db_url = make_url(SETTINGS.database_url).set(drivername="postgresql+psycopg")
engine: AsyncEngine = create_async_engine(db_url, pool_size=5, pool_pre_ping=True)

app = FastAPI()
