# Транзакции и конкурентный доступ

Документ описывает реализацию требований §5 ТЗ: составные бизнес-операции,
атомарность и откат, конкурентное выполнение, выявленные аномалии и механизмы
их предотвращения, обработку конфликтов. Всё описанное уже реализовано в коде
и покрыто автотестами; новых сущностей/скриптов документ не вводит.

## 1. Границы транзакций в приложении

- Транзакцию открывает HTTP-слой: зависимость `get_transaction` в
  `src/http.py` выполняет `async with engine.begin() as tx: yield tx`.
  Роутеры получают `tx: Transaction` (`Annotated[AsyncConnection, ...]`) и
  передают его в сервисы.
- Сервисы (`src/rents/service.py`, `src/maintenance/service.py` и др.) **не
  открывают и не коммитят** транзакции — только принимают `tx` и передают в
  репозитории.
- Успешное завершение обработчика → `engine.begin()` коммитит; любое
  исключение → автоматический `ROLLBACK` всех изменений транзакции.
- `ErrorResponseRoute` (`src/http.py`) после ошибки `SQLAlchemyError`
  возвращает 500; транзакция уже откатилась.
- Доменные исключения маппятся в HTTP-коды в роутерах (см. §5).

## 2. Составные бизнес-операции

### 2.1. Старт аренды — `POST /cars/{car_id}/rents/start`

Код: `src/rents/service.py::start_rent`,
`src/rents/postgres_repository.py`, `src/commands/service.py`.

В одной транзакции изменяются/проверяются несколько связанных таблиц:

| Шаг | Действие | Таблицы / блокировка |
| --- | --- | --- |
| 1 | Блокировка пользователя (`lock_user`) | `users`: `SELECT ... FOR NO KEY UPDATE` |
| 2 | Блокировка документов (`lock_documents`) | `passports`, `driver_licenses`: `FOR SHARE` |
| 3 | Проверка статусов документов (`approved`) | `passports`, `driver_licenses` |
| 4 | Проверка отсутствия активной аренды пользователя | `rent_sessions` |
| 5 | Блокировка автомобиля (`get_for_update`) и чтение состояния | `vehicles`: `FOR UPDATE`; `vehicle_states`, `vehicle_status_history`, `models` |
| 6 | Проверки авто: не арендован, статус `available`, есть пробег, `require_repair = false` | `vehicles`, история статусов |
| 7 | Блокировка и проверка тарифа (`lock_rate`) | `rates`: `FOR SHARE`; активность по `active_from/active_to` |
| 8 | Проверка срока планового ТО (`is_due`, live) | `vehicle_status_history` |
| 9 | Вставка аренды (`rent_sessions`, `default_price` из `models.base_price`) | `rent_sessions`: `INSERT` |
| 10 | Отмена pending-команд и вставка `unlock` (`supersede_pending=True`) | `vehicle_commands`: `UPDATE` + `INSERT` |

Все шаги выполняются в одной транзакции: либо коммитятся и аренда, и команда
`unlock`, либо не коммитится ничего.

### 2.2. Завершение аренды — `POST /cars/{car_id}/rents/{rent_id}/finish`

Код: `src/rents/service.py::finish_rent`.

| Шаг | Действие | Таблицы / блокировка |
| --- | --- | --- |
| 1 | Проверка владельца и существования аренды (`_owned_rent`) | `rent_sessions` |
| 2 | Идемпотентность: если `end_time` уже заполнен — пустой ответ без изменений | `rent_sessions` |
| 3 | Блокировка пользователя (`lock_user`) | `users`: `FOR NO KEY UPDATE` |
| 4 | Блокировка автомобиля (`get_for_update`) | `vehicles`: `FOR UPDATE` |
| 5 | Повторное чтение аренды после ожидания блокировок | `rent_sessions` |
| 6 | Проверка нахождения авто на парковке (`is_car_on_parking`, `ST_Covers`) | `vehicle_states`, `parking_lots` |
| 7 | Установка `end_time = max(statement_timestamp(), start_time)` | `rent_sessions`: `UPDATE` |
| 8 | Отмена pending-команд и вставка `lock` | `vehicle_commands`: `UPDATE` + `INSERT` |

Повторный `finish` для уже завершённой аренды является идемпотентным: не
создаёт новую команду `lock` и не меняет запись аренды.

## 3. Успешное выполнение и полный откат

- **Успех**: `RentsServiceTests.test_start_stores_decimal_price_and_unlock_command`
  проверяет, что после `start_rent` в `rent_sessions` появилась запись с
  `default_price`, а в `vehicle_commands` — команда `unlock`.
- **Откат при ошибке**: все проверки до вставки (`start_rent`) бросают
  доменные исключения; транзакция `engine.begin()` откатывается. Тесты
  проверяют отсутствие частичных изменений:
  - `test_unverified_documents_prevent_start` — после неуспешного старта нет
    активной аренды и нет команд (`has_active_rent == False`,
    `_command_types() == []`);
  - `test_repair_flag_prevents_start_without_changing_flag` — флаг ремонта не
    меняется при отказе;
  - `test_car_without_readings_cannot_be_rented`, `test_maintenance_status_prevents_start`,
    `test_inactive_and_future_rates_prevent_start` — изменения не применяются;
  - `test_finish_requires_car_on_parking` — при отказе завершения `end_time`
    остаётся `NULL`, команда остаётся `unlock`;
  - `test_finish_without_vehicle_position_conflicts`,
    `test_finish_ignores_parking_without_boundary`.
- Составные операции `start_rent`/`finish_rent` работают на одних часах БД
  (`statement_timestamp()`), что проверяет
  `test_rental_times_use_the_database_clock` (нет расхождения времени
  приложения/БД).

## 4. Конкурентный доступ и аномалии

Тесты конкурентности: `RentsConcurrencyTests` в
`tests/test_rents_service.py`. Каждый тест создаёт **закоммиченные** фикстуры
и выполняет операцию через два независимых подключения (`self._engine.begin()`),
т.е. реально конкурирующие транзакции.

### 4.1. Двойное бронирование автомобиля

`test_two_users_cannot_start_rent_for_the_same_car`: два пользователя
одновременно стартуют аренду одного авто. Оба проходят проверки до захвата
блокировки авто, но:

1. `get_for_update` выполняет `SELECT ... FOR UPDATE` на строке `vehicles` —
   второй запрос ждёт коммита первого.
2. После коммита первого транзакция второго перечитывает состояние
   (`get_for_update` → `VehicleSnapshot`, включая `is_rented`) и получает
   `is_rented = true` → `RentConflictError` (409).
3. Дополнительный барьер — частичный уникальный индекс
   `uq_rent_sessions_active_vehicle` (`rent_sessions(vehicle_id) WHERE end_time IS NULL`).
   При гонке на уровне вставки БД бросает `IntegrityError`; репозиторий
   `PostgresRentsRepository.create` превращает его в `RentConflictError`
   (`uq_rent_sessions_active_user`, `uq_rent_sessions_active_vehicle`,
   `excl_rent_sessions_no_overlap`).
4. Итог теста: ровно один `RentStartResponse` и один `RentConflictError`.

Аналогично `test_one_user_cannot_start_two_rents`: пользователь не может
арендовать два авто — блокировка `users` (`FOR NO KEY UPDATE`), проверка
`has_active_rent` и частичный уникальный индекс
`uq_rent_sessions_active_user`.

### 4.2. Одновременное завершение аренды

`test_simultaneous_finishes_create_one_lock_command`: два параллельных
`finish_rent` одного пользователя. Блокировки `users` и `vehicles`
сериализуют выполнение; второй после ожидания перечитывает аренду, видит
заполненный `end_time` и возвращает пустой ответ. В `vehicle_commands`
создаётся ровно одна команда `lock`.

### 4.3. Гонка статуса документа между проверками

`test_document_status_cannot_change_between_checks`: во время проверки
паспорта/прав другой транзакцией выполняется `reject_document`. Благодаря
`lock_documents` (`SELECT ... FOR SHARE` на `passports` и `driver_licenses`)
операция отклонения документа ждёт завершения старта аренды и не может
изменить статус между проверкой и вставкой аренды (`completed_before_rent == [False]`).

### 4.4. Устаревание условий во время ожидания блокировки

Проверки выполняются **после** получения блокировок, поэтому «устаревшие»
данные, прочитанные до ожидания, не используются:

- `test_expired_rate_is_rechecked_after_wait` — пока транзакция ждёт блокировку
  тарифа, он истекает (`active_to = now`) → после ожидания `lock_rate`
  возвращает `is_active = false` → `InvalidRentError` (422);
- `test_maintenance_deadline_is_rechecked_after_rate_wait` — пока ждём
  блокировку тарифа, наступает срок ТО (365 дней) → после ожидания
  `is_due` (live-проверка) возвращает `true` → `RentConflictError` (409);
- `test_repair_flag_is_rechecked_after_vehicle_wait` — пока ждём блокировку
  авто, выставляется `require_repair = true` → после ожидания
  `get_for_update` видит флаг → `RentConflictError`.

### 4.5. Непересечение интервалов

Помимо блокировок, на уровне БД стоят `EXCLUDE`-ограничения (миграция
`c4b1a9e2d7f3_init.py`, расширение `btree_gist`):

- `excl_rent_sessions_no_overlap` — у автомобиля не может быть двух
  пересекающихся по времени аренд;
- `excl_vehicle_status_history_no_overlap` — статусы `vehicle_status_history`
  одного авто не пересекаются.

Это страхует от аномалий даже при ручных/некорректных запросах и
дополнительно защищает инварианты при конкурентной вставке.

## 5. Обработка ошибок и конфликтов

| Ситуация | Исключение БД/домена | HTTP |
| --- | --- | --- |
| Активная аренда авто/пользователя, пересечение интервалов | `IntegrityError` → `RentConflictError` (`src/rents/postgres_repository.py::create`) | 409 (`src/rents/router.py`) |
| Авто занято/на ТО/требует ремонта/нет показаний, срок ТО, авто не на парковке | `RentConflictError` | 409 |
| Неактивный/будущий тариф | `InvalidRentError` | 422 |
| Нет доступа к чужой аренде/не подтверждены документы | `RentAccessError` | 403 |
| Нет авто/тарифа/аренды | `CarNotFoundError`, `RateNotFoundError`, `RentNotFoundError` | 404 |
| Перевод арендованного авто в `on_maintenance` | триггер `prevent_on_maintenance_when_rented` → `sqlstate P0001` → `MaintenanceConflictError` (`PostgresMaintenanceRepository.save_status`) | 409 (`src/maintenance/router.py`) |
| Прочие ошибки SQLAlchemy | проброс в `ErrorResponseRoute` | 500 |

Обработка конфликта транзакции: проигравшая транзакция получает исключение,
`engine.begin()` откатывает её изменения, роутер возвращает 409/422; данные
победителя остаются согласованными.

## 6. Уровень изоляции и блокировки

- Используется уровень `READ COMMITTED` (по умолчанию PostgreSQL). Для
  корректности при конкурентных запусках достаточно явных блокировок строк +
  повторных проверок после захвата блокировки и ограничений БД.
- Порядок блокировок в аренде: `users` → документы (`passports`,
  `driver_licenses`) → `vehicles` → `rates`; `finish_rent` берёт `users` →
  `vehicles`. Повторный захват той же строки (`vehicles` в
  `CommandsService.create_command` уже после `get_for_update`) безопасен.
- `lock_user` использует `FOR NO KEY UPDATE` (сериализует аренды, не мешает
  проверкам внешних ключей); `lock_documents`/`lock_rate` — `FOR SHARE`
  (чтение не блокирует другие чтения, но не даёт изменить запись до конца
  транзакции); `get_for_update` для автомобиля — `FOR UPDATE`.

## 7. Аудит и транзакции

Триггеры аудита `vehicles`/`parking_lots` (миграция `e5b9c3d71a42`) пишут
`vehicle_audit`/`parking_audit` в **той же транзакции**, что и изменение
сущности: при откате транзакции запись аудита также откатывается, при коммите
фиксируется вместе с изменением. Это обеспечивает согласованность журнала
аудита и данных.

Обновление материализованного представления
`cars_requiring_maintenance_mv` выполняется после коммита мутации ТО/ремонта
(`REFRESH MATERIALIZED VIEW CONCURRENTLY` в отдельном autocommit-соединении,
`src/maintenance/router.py`); при ошибке refresh изменения сущности уже
закоммичены, ошибка логируется, а `pg_cron` обновляет MV по расписанию.

## 8. Запуск тестов

```sh
uv add --dev pytest          # если pytest ещё не установлен
uv run pytest tests/test_rents_service.py -v
```

Ключевые тесты §5:

- `RentsServiceTests` — успех, проверки до вставки, откат последствий
  (`test_unverified_documents_prevent_start`, `test_repair_flag_prevents_start_without_changing_flag`,
  `test_finish_requires_car_on_parking` и др.);
- `RentsConcurrencyTests`:
  - `test_two_users_cannot_start_rent_for_the_same_car`,
  - `test_one_user_cannot_start_two_rents`,
  - `test_simultaneous_finishes_create_one_lock_command`,
  - `test_document_status_cannot_change_between_checks`,
  - `test_maintenance_deadline_is_rechecked_after_rate_wait`,
  - `test_expired_rate_is_rechecked_after_wait`,
  - `test_repair_flag_is_rechecked_after_vehicle_wait`.

## 9. Соответствие §5 ТЗ

| Требование | Реализация |
| --- | --- |
| ≥2 составные бизнес-операции | `start_rent`, `finish_rent` (§2) |
| Успех и полный откат при ошибке | `engine.begin()`, проверки/тесты (§3) |
| Конкурентное выполнение двумя подключениями | `RentsConcurrencyTests` (§4) |
| Аномалия конкурентного доступа | двойное бронирование авто/пользователя, гонка документов, устаревание условий (§4.1–4.4) |
| Механизм предотвращения | `FOR UPDATE`/`FOR SHARE`, повторные проверки после блокировок, partial UNIQUE, EXCLUDE, `btree_gist` (§4) |
| Поведение при конфликте и обработка ошибки | `IntegrityError`/доменные исключения → 409/422/403/404, откат, §5 |
