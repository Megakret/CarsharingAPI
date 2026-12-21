# CarsharingAPI
This is an API for carsharing service - course project for "Database" discipline.

## Запуск в Docker Compose

Скопируйте `.env.example` в `.env` и задайте `JWT_SECRET`, например с помощью
`openssl rand -hex 32`. Проверьте `APP_DB_PASSWORD` и настройки PostgreSQL в
`.env`, затем запустите Compose.

```sh
docker compose up -d --build
```

Сервис `migrate` применит миграции Alembic после готовности PostgreSQL.
API запустится после успешной миграции и будет доступен на
`http://localhost:8000/docs`. pgAdmin доступен на `http://localhost:5050`.
Сканы документов хранятся в томе `uploads_data`.

Для контейнеров используется адрес БД `postgres:5432`, а для команд с хоста
в `.env` заданы URL через `localhost:5432`. Если пароль содержит
зарезервированные символы URL, их нужно закодировать в строках подключения.
Контейнерные URL можно задать через `COMPOSE_DATABASE_URL` и
`COMPOSE_MIGRATION_DATABASE_URL`.

При запуске вне Docker `uv sync` использует Python 3.14 из `.python-version`.
