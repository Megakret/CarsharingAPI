from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 1440
    uploads_dir: str = "./uploads"

SETTINGS = Settings()  # pyright: ignore[reportCallIssue]
SETTINGS.database_url = make_url(SETTINGS.database_url).set(
    drivername="postgresql+psycopg"
).render_as_string(hide_password=False)
