# AGENTS.md

## О проекте

Carsharing API — учебный backend-проект для сервиса каршеринга. Стек: в `docs/stack.md`.

Точка входа приложения: `src.main:app` (см. `[tool.fastapi]` в `pyproject.toml`).

## Структура репозитория

```text
.
├── AGENTS.md                 # этот файл
├── README.md                 # краткое описание проекта
├── openapi.yaml              # контракт API — источник истины по ручкам и схемам
├── docs/
│   └── stack.md              # описание стека и принятых архитектурных решений
├── pyproject.toml            # зависимости, entrypoint FastAPI, настройки Alembic
├── uv.lock
├── alembic.ini               # конфиг Alembic (без URL БД)
├── alembic/                  # миграции
├── docker-compose.yml        # PostgreSQL 18 + pgAdmin
├── pgadmin/
│   └── servers.json          # преднастроенное подключение pgAdmin к postgres
├── src/
│   ├── main.py               # создание FastAPI-приложения, подключение роутеров, lifespan
│   ├── database.py           # AsyncEngine и пул соединений
│   ├── config/
│   │   └── config.py         # pydantic-settings, загрузка .env, SETTINGS
│   ├── generated/
│   │   └── schemas.py        # Pydantic-схемы, сгенерированные из openapi.yaml
│   ├── tables/
│   │   └── tables.py         # общий SQLAlchemy MetaData для Core-таблиц
│   └── rates/                # доменный пакет «тарифы»
```

Где искать информацию:

- контракт ручек, параметры, статусы и схемы — `openapi.yaml`;
- решения по стеку и архитектуре — `docs/stack.md`;
- как устроен код и правила разработки — этот файл и код в `src/`.

## Архитектура кода

Проект строится по трёхслойной архитектуре. Каждый домен оформляется отдельным пакетом в `src/` (пример — `src/rates`):

```text
HTTP-запрос → router.py → service.py → repository.py (интерфейс)
                                              ↑
                                    postgres_repository.py
                                              ↓
                                      PostgreSQL (SQLAlchemy Core)
```

### router.py — HTTP-слой

- Содержит только объявление `APIRouter` и ручек FastAPI.
- Отвечает за HTTP-валидацию, статус-коды, `response_model` и преобразование доменных исключений в `HTTPException`.
- Не содержит бизнес-логики, не работает с БД и не управляет транзакциями.
- Зависимости сервиса подключаются через `Annotated[..., Depends(...)]` (см. `Service` в `src/rates/router.py`).
- Пока реализация репозитория не готова, `get_repository()` — заглушка с `NotImplementedError`. В тестах её можно подменить через `app.dependency_overrides`.

### service.py — бизнес-логика

- Принимает репозиторий и `AsyncEngine` в конструкторе.
- Сам управляет границей транзакции:
  ```python
  async with self._engine.begin() as tx:
      result = await self._repository.some_method(tx, ...)
  ```
- Передаёт открытую транзакцию `tx: AsyncConnection` во все методы репозитория.
- Бросает доменные исключения (например, `RateNotFoundError`), которые роутер превращает в HTTP-ответы.
- Не знает про FastAPI и HTTP.

### repository.py — интерфейс доступа к данным

- Абстрактный класс (`ABC`) с `@abstractmethod`-методами.
- **Все методы принимают `tx: AsyncConnection`** с уже открытой транзакцией; репозиторий не открывает и не коммитит транзакции сам.
- Возвращает/принимает Pydantic-схемы из `src.generated.schemas` (например, `Rate`, `BillingUnit`) или другие схемы, если потребуется.
- Описывает контракт, не зависит от конкретной СУБД.

### postgres_repository.py — реализация

- Конкретная реализация интерфейса для PostgreSQL на **SQLAlchemy Core** (асинхронно).
- Использовать Core-выражения (`select`, `insert`, `update`, `delete`, `text`) и `await tx.execute(...)`; не использовать ORM-сессии (`AsyncSession`) и декларативные модели.

## Правила разработки

1. **Слои не смешивать:** роутер не ходит в БД, сервис не знает про HTTP, репозиторий не открывает транзакции.
2. **Транзакция:** открывается в сервисе через `async with self._engine.begin() as tx`, передаётся в методы репозитория как `tx: AsyncConnection`.
3. **Только SQLAlchemy Core:** для новых таблиц/запросов использовать `select`/`insert`/`update`/`delete` и `metadata` из `src/tables/tables.py`; ORM-модели не вводить.
4. **Схемы:** брать из `src.generated.schemas`; не дублировать их в доменных пакетах.
5. **Контракт API:** при реализации ручек сверяться с `openapi.yaml` (пути, методы, query/path/body, статусы ответов и модели). Ошибки в роутере — через `HTTPException`; для 422 использовать `status.HTTP_422_UNPROCESSABLE_CONTENT` (в текущей версии Starlette константа `HTTP_422_UNPROCESSABLE_ENTITY` устарела и даёт предупреждение).
6. **Настройки и секреты:** только через `SETTINGS`/переменные окружения; `.env` не коммитить и не выводить в логи/ответы.
7. **Типизация и стиль:** Python 3.10, современные аннотации (`X | None`, `list[...]`), код должен проходить диагностику Pyright без ошибок.

## Частые команды

```sh
# зависимости
uv sync

# запуск API в dev-режиме
uv run fastapi dev src/main.py
# или через entrypoint из pyproject.toml
uv run fastapi dev

# поднять PostgreSQL и pgAdmin
docker compose up -d

# миграции (из корня проекта)
alembic revision --autogenerate -m "init"
alembic upgrade head

# проверка типов/диагностика — в Zed или через установленный type checker
```
