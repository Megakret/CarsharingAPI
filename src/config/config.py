from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


def _psycopg_url(url: str) -> str:
    return (
        make_url(url)
        .set(drivername="postgresql+psycopg")
        .render_as_string(hide_password=False)
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # URL приложения — роль БД с минимальными привилегиями.
    database_url: str
    # URL владельца/администратора БД: миграции, тесты, служебные скрипты.
    migration_database_url: str | None = None
    # Пароль роли приложения; нужен только миграции создания роли.
    app_db_password: str | None = None
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 1440
    uploads_dir: str = "./uploads"

    @property
    def migration_url(self) -> str:
        return self.migration_database_url or self.database_url


SETTINGS = Settings()  # pyright: ignore[reportCallIssue]
SETTINGS.database_url = _psycopg_url(SETTINGS.database_url)
if SETTINGS.migration_database_url is not None:
    SETTINGS.migration_database_url = _psycopg_url(SETTINGS.migration_database_url)
