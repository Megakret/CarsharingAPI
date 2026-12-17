from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from src.config.config import SETTINGS

engine: AsyncEngine = create_async_engine(
    SETTINGS.database_url,
    pool_size=5,
    pool_pre_ping=True,
)
