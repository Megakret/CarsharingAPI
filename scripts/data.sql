-- ============================================================================
-- Тестовое наполнение базы данных Carsharing API.
--
-- Суммарно создаёт 1616 записей (не менее 1000) в операционных таблицах:
--   technical_classes         10
--   models                    30
--   rates                     10
--   users                    150  (1 админ + 149 пользователей)
--   passports                150
--   driver_licenses          150  (статусы смещены — есть смешанные)
--   vehicles                 103  (100 обычных + 3 демо)
--   vehicle_states           103
--   vehicle_passports        103
--   vehicle_status_history   503  (100 × 5 периодов + 3 демо)
--   rent_sessions            260  (10 активных + 250 завершённых)
--   parking_lots              16
--   sensor_keys + maintenance_keys  8  (5 обычных + 3 демо)
--   vehicle_commands          20
--   ИТОГО                  1616
--
-- Демо-машины, готовые к аренде (available, не требуют ремонта, не арендованы)
-- и ключи датчиков для них (роль sensor, без срока действия):
--
--   ID автомобиля   Ключ датчика (X-Api-Key)
--   -------------   ------------------------
--   101             demo-sensor-101
--   102             demo-sensor-102
--   103             demo-sensor-103
--
-- Логины: admin@example.com / admin, user@example.com / password.
-- У обоих нет незавершённых аренд и проверены документы, поэтому оба могут
-- начать аренду через API.
--
-- Скрипт идемпотентен: сначала очищает таблицы (TRUNCATE ... RESTART
-- IDENTITY CASCADE), в конце поднимает identity-последовательности до max(id).
-- Запуск: psql "$MIGRATION_DATABASE_URL" -f scripts/data.sql
-- ============================================================================

BEGIN;

TRUNCATE TABLE
    vehicle_status_history,
    vehicle_commands,
    sensor_keys,
    maintenance_keys,
    parking_lots,
    rent_sessions,
    vehicle_passports,
    vehicle_states,
    vehicles,
    rates,
    models,
    technical_classes,
    driver_licenses,
    passports,
    users
RESTART IDENTITY CASCADE;

-- ---------------------------------------------------------------------------
-- Справочник технических классов (10)
-- ---------------------------------------------------------------------------
INSERT INTO technical_classes (id, code, name) VALUES
    (1,  'A', 'Мини'),
    (2,  'B', 'Малый'),
    (3,  'C', 'Средний'),
    (4,  'D', 'Бизнес'),
    (5,  'E', 'Премиум'),
    (6,  'F', 'Внедорожник'),
    (7,  'S', 'Спорт'),
    (8,  'M', 'Минивэн'),
    (9,  'J', 'Кроссовер'),
    (10, 'L', 'Люкс');

-- ---------------------------------------------------------------------------
-- Модели автомобилей (30)
-- ---------------------------------------------------------------------------
INSERT INTO models (
    id, technical_class_id, brand, body_type, energy_type, fuel_type,
    engine_power, engine_displacement, transmission_type, seat_count,
    base_price, name
) VALUES
    (1,  2, 'Lada',          'седан',       'fuel',    'petrol', 87,  1596, 'механическая',   5, 50.00,   'Granta'),
    (2,  2, 'Lada',          'седан',       'fuel',    'petrol', 106, 1596, 'механическая',   5, 60.00,   'Vesta'),
    (3,  8, 'Lada',          'универсал',   'fuel',    'petrol', 106, 1598, 'механическая',   7, 80.00,   'Largus'),
    (4,  2, 'Kia',           'седан',       'fuel',    'petrol', 123, 1591, 'автоматическая', 5, 70.00,   'Rio'),
    (5,  2, 'Hyundai',       'седан',       'fuel',    'petrol', 123, 1591, 'автоматическая', 5, 70.00,   'Solaris'),
    (6,  9, 'Hyundai',       'кроссовер',   'fuel',    'petrol', 123, 1591, 'автоматическая', 5, 90.00,   'Creta'),
    (7,  2, 'Volkswagen',    'седан',       'fuel',    'petrol', 110, 1598, 'автоматическая', 5, 80.00,   'Polo'),
    (8,  2, 'Skoda',         'лифтбек',     'fuel',    'petrol', 110, 1598, 'автоматическая', 5, 80.00,   'Rapid'),
    (9,  4, 'Toyota',        'седан',       'fuel',    'petrol', 200, 2487, 'автоматическая', 5, 130.00,  'Camry'),
    (10, 3, 'Toyota',        'седан',       'fuel',    'petrol', 122, 1598, 'автоматическая', 5, 100.00,  'Corolla'),
    (11, 4, 'BMW',           'седан',       'fuel',    'petrol', 184, 1998, 'автоматическая', 5, 150.00,  '3 серия'),
    (12, 6, 'BMW',           'внедорожник', 'fuel',    'diesel', 249, 2993, 'автоматическая', 5, 180.00,  'X5'),
    (13, 5, 'Mercedes-Benz', 'седан',       'fuel',    'petrol', 194, 1991, 'автоматическая', 5, 180.00,  'E-класс'),
    (14, 6, 'Mercedes-Benz', 'внедорожник', 'fuel',    'diesel', 194, 1950, 'автоматическая', 5, 190.00,  'GLC'),
    (15, 4, 'Audi',          'седан',       'fuel',    'petrol', 150, 1984, 'автоматическая', 5, 140.00,  'A4'),
    (16, 9, 'Audi',          'кроссовер',   'fuel',    'diesel', 163, 1968, 'автоматическая', 5, 150.00,  'Q5'),
    (17, 2, 'Renault',       'седан',       'fuel',    'petrol', 82,  1598, 'механическая',   5, 55.00,   'Logan'),
    (18, 9, 'Renault',       'кроссовер',   'fuel',    'diesel', 109, 1461, 'механическая',   5, 90.00,   'Duster'),
    (19, 9, 'Nissan',        'кроссовер',   'fuel',    'petrol', 144, 1997, 'автоматическая', 5, 100.00,  'Qashqai'),
    (20, 9, 'Mazda',         'кроссовер',   'fuel',    'petrol', 150, 1998, 'автоматическая', 5, 120.00,  'CX-5'),
    (21, 4, 'Tesla',         'седан',       'electric', NULL,     283, NULL, 'автоматическая', 5, 160.00,  'Model 3'),
    (22, 9, 'Tesla',         'кроссовер',   'electric', NULL,     283, NULL, 'автоматическая', 5, 170.00,  'Model Y'),
    (23, 3, 'Nissan',        'хэтчбек',     'electric', NULL,     150, NULL, 'автоматическая', 5, 110.00,  'Leaf'),
    (24, 3, 'Toyota',        'хэтчбек',     'hybrid',   'petrol', 122, 1798, 'автоматическая', 5, 120.00,  'Prius'),
    (25, 9, 'Haval',         'кроссовер',   'fuel',    'petrol', 143, 1497, 'автоматическая', 5, 90.00,   'Jolion'),
    (26, 9, 'Geely',         'кроссовер',   'fuel',    'petrol', 150, 1477, 'автоматическая', 5, 95.00,   'Coolray'),
    (27, 9, 'Chery',         'кроссовер',   'fuel',    'petrol', 113, 1498, 'механическая',   5, 85.00,   'Tiggo 4'),
    (28, 6, 'Exeed',         'внедорожник', 'fuel',    'petrol', 186, 1798, 'автоматическая', 5, 150.00,  'TXL'),
    (29, 6, 'УАЗ',           'внедорожник', 'fuel',    'petrol', 150, 2693, 'механическая',   5, 90.00,   'Патриот'),
    (30, 9, 'Volkswagen',    'кроссовер',   'fuel',    'petrol', 150, 1984, 'автоматическая', 5, 130.00,  'Tiguan');

-- ---------------------------------------------------------------------------
-- Тарифы (10): активные (active_to IS NULL) имеют уникальные имена.
-- cost_per_unit — Numeric(10,2) в рублях за единицу тарификации.
-- ---------------------------------------------------------------------------
INSERT INTO rates (id, name, billing_unit, cost_per_unit, active_from, active_to) VALUES
    (1,  'Поминутный', 'minute', 15.00,   '2024-01-01T00:00:00+03:00', NULL),
    (2,  'Почасовой',  'hour',   700.00,  '2024-01-01T00:00:00+03:00', NULL),
    (3,  'Суточный',   'hour',   1500.00, '2024-01-01T00:00:00+03:00', NULL),
    (4,  'Бизнес',     'minute', 25.00,   '2024-06-01T00:00:00+03:00', NULL),
    (5,  'Эконом',     'minute', 10.00,   '2024-01-01T00:00:00+03:00', '2024-05-31T23:59:59+03:00'),
    (6,  'Пилотный',   'minute', 5.00,    '2023-01-01T00:00:00+03:00', '2023-12-31T23:59:59+03:00'),
    (7,  'Ночной',     'hour',   500.00,  '2024-01-01T00:00:00+03:00', NULL),
    (8,  'Выходной',   'hour',   800.00,  '2024-01-01T00:00:00+03:00', NULL),
    (9,  'Премиум',    'minute', 35.00,   '2024-06-01T00:00:00+03:00', NULL),
    (10, 'Тестовый',   'minute', 1.00,    '2023-06-01T00:00:00+03:00', '2023-11-30T23:59:59+03:00');

-- ---------------------------------------------------------------------------
-- Пользователи (150): 1 админ + 149 обычных
-- ---------------------------------------------------------------------------
INSERT INTO users (id, email, offer_acceptance_date, password_hash, role) VALUES
    (1, 'admin@example.com', now(), '$2b$12$ixPu6iqbYYRbJ8rl.r2x2OSbPkhDHtmn1bTJcItTaep8ELxmJ9wNy', 'admin'),
    (2, 'user@example.com',  now(), '$2b$12$nPikOTemCXxoxukpBYJJeOfKZaeYiRrsB.Et9wsBR0pAAqovGeVTS', 'user');

INSERT INTO users (id, email, offer_acceptance_date, password_hash, role)
SELECT
    gs,
    'user' || gs || '@example.com',
    now() - (gs || ' days')::interval,
    '$2b$12$' || repeat('x', 53),
    'user'::user_role
FROM generate_series(3, 150) AS gs;

-- ---------------------------------------------------------------------------
-- Паспорта (150): примерно поровну approved / pending / rejected
-- ---------------------------------------------------------------------------
INSERT INTO passports (user_id, series, number, status, confirmed_at)
SELECT
    gs,
    CASE WHEN gs % 3 = 0 THEN lpad(gs::text, 4, '0') ELSE NULL END,
    CASE WHEN gs % 3 = 0 THEN lpad(gs::text, 6, '0') ELSE NULL END,
    CASE
        WHEN gs % 3 = 0 THEN 'approved'
        WHEN gs % 3 = 1 THEN 'pending'
        ELSE 'rejected'
    END::document_status,
    CASE WHEN gs % 3 IN (0, 2) THEN now() - (gs || ' days')::interval ELSE NULL END
FROM generate_series(1, 150) AS gs;

-- ---------------------------------------------------------------------------
-- Водительские удостоверения (150): статусы смещены относительно паспортов,
-- чтобы были пользователи со смешанными статусами документов.
-- ---------------------------------------------------------------------------
INSERT INTO driver_licenses (user_id, series, number, status, confirmed_at)
SELECT
    gs,
    CASE WHEN (gs + 1) % 3 = 0 THEN lpad(gs::text, 4, '0') ELSE NULL END,
    CASE WHEN (gs + 1) % 3 = 0 THEN lpad(gs::text, 6, '0') ELSE NULL END,
    CASE
        WHEN (gs + 1) % 3 = 0 THEN 'approved'
        WHEN (gs + 1) % 3 = 1 THEN 'pending'
        ELSE 'rejected'
    END::document_status,
    CASE WHEN (gs + 1) % 3 IN (0, 2) THEN now() - (gs || ' days')::interval ELSE NULL END
FROM generate_series(1, 150) AS gs;

-- Демо-пользователи (admin@example.com id=1, user@example.com id=2) должны иметь
-- проверенные документы, чтобы могли начать аренду через ручку /cars/{id}/rents/start.
UPDATE passports
SET series = lpad(user_id::text, 4, '0'),
    number = lpad(user_id::text, 6, '0'),
    status = 'approved',
    confirmed_at = now()
WHERE user_id IN (1, 2);

UPDATE driver_licenses
SET series = lpad(user_id::text, 4, '0'),
    number = lpad(user_id::text, 6, '0'),
    status = 'approved',
    confirmed_at = now()
WHERE user_id IN (1, 2);

-- ---------------------------------------------------------------------------
-- Автомобили (100)
-- ---------------------------------------------------------------------------
INSERT INTO vehicles (id, registration_number, require_repair, model_id)
SELECT
    gs,
    'A' || lpad(gs::text, 3, '0') || 'BC' || lpad((gs + 100)::text, 3, '0'),
    (gs % 20 = 0),
    (gs % 30) + 1
FROM generate_series(1, 100) AS gs;

-- ---------------------------------------------------------------------------
-- Состояние автомобилей (100): согласовано с типом двигателя модели
-- ---------------------------------------------------------------------------
INSERT INTO vehicle_states (vehicle_id, location, mileage, fuel_level, battery_level)
SELECT
    v.id,
    ST_SetSRID(
        ST_MakePoint(
            37.4 + (v.id % 100) * 0.005,
            55.5 + (v.id % 100) * 0.005
        ),
        4326
    )::geography,
    (v.id * 137) % 200000,
    CASE WHEN m.energy_type = 'electric' THEN NULL ELSE (v.id * 7) % 101 END,
    CASE WHEN m.energy_type = 'fuel' THEN NULL ELSE (v.id * 11) % 101 END
FROM vehicles AS v
JOIN models AS m ON m.id = v.model_id;

-- ---------------------------------------------------------------------------
-- ПТС автомобилей (100)
-- ---------------------------------------------------------------------------
INSERT INTO vehicle_passports (
    vehicle_id, vin, series, number, issue_date, manufacture_year, color, technical_category
)
SELECT
    v.id,
    'VIN' || lpad(v.id::text, 14, '0'),
    lpad(v.id::text, 4, '0'),
    lpad(v.id::text, 6, '0'),
    (DATE '2019-01-01' + (v.id * 7) * INTERVAL '1 day')::date,
    (2015 + (v.id % 10))::smallint,
    (ARRAY['белый', 'чёрный', 'серый', 'синий', 'красный'])[(v.id % 5) + 1],
    (ARRAY['A', 'B', 'C', 'D', 'E'])[(v.id % 5) + 1]
FROM vehicles AS v;

-- ---------------------------------------------------------------------------
-- История статусов автомобилей (500): по 5 периодов на авто — реальные переходы
-- available / on_maintenance. Периоды ТО (2–5 дней) разделены периодами
-- available (45–134 дня), т.е. два ТО подряд не идут. Текущий статус начался
-- 1–10 дней назад; глубина истории — не более ~1.5 лет.
-- ---------------------------------------------------------------------------
WITH base AS (
    SELECT
        v.id AS vehicle_id,
        p AS p,
        CASE
            WHEN p = 1 THEN 'available'
            WHEN p = 2 THEN
                CASE WHEN v.id % 5 = 0 THEN 'on_maintenance' ELSE 'available' END
            WHEN p = 3 THEN 'available'
            WHEN p = 4 THEN
                CASE
                    WHEN v.id % 7 = 0 AND NOT (v.id % 10 = 0 AND v.id > 10)
                        THEN 'on_maintenance'
                    ELSE 'available'
                END
            ELSE
                CASE WHEN v.id % 10 = 0 AND v.id > 10 THEN 'on_maintenance' ELSE 'available' END
        END AS status
    FROM vehicles AS v
    CROSS JOIN generate_series(1, 5) AS p
),
durations AS (
    SELECT
        b.vehicle_id,
        b.p,
        b.status,
        CASE
            WHEN b.p = 5 THEN 1 + b.vehicle_id % 10
            WHEN b.status = 'on_maintenance' THEN 2 + (b.vehicle_id + b.p) % 4
            ELSE 45 + ((b.vehicle_id * 7 + b.p * 13) % 90)
        END AS duration_days
    FROM base AS b
),
offsets AS (
    SELECT
        d.*,
        SUM(d.duration_days) OVER (
            PARTITION BY d.vehicle_id
            ORDER BY d.p DESC
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ) AS cum_days
    FROM durations AS d
)
INSERT INTO vehicle_status_history (vehicle_id, status, active_from, active_to)
SELECT
    o.vehicle_id,
    o.status::vehicle_status,
    now() - (o.cum_days || ' days')::interval,
    CASE
        WHEN o.p = 5 THEN NULL
        ELSE now() - ((o.cum_days - o.duration_days) || ' days')::interval
    END
FROM offsets AS o;

-- ---------------------------------------------------------------------------
-- Аренды (260): 10 активных (end_time IS NULL) + 250 завершённых.
-- Активные аренды у пользователей 3–12, чтобы у админа (id=1) и обычного
-- пользователя (id=2) не было незавершённых аренд. Активные автомобили
-- (22, 24, 26, …) стоят внутри парковок — для отчёта по загруженности.
-- Во всех арендах используются только действующие тарифы (1,2,3,4,7,8,9).
-- ---------------------------------------------------------------------------
INSERT INTO rent_sessions (id, start_time, end_time, default_price, user_id, rate_id, vehicle_id)
SELECT
    gs,
    now() - (gs || ' hours')::interval,
    NULL,
    m.base_price,
    gs + 2,
    (ARRAY[1, 2, 3, 4, 7, 8, 9])[(gs % 7) + 1],
    v.id
FROM generate_series(1, 10) AS gs
JOIN vehicles v ON v.id = (ARRAY[22, 24, 26, 28, 32, 34, 36, 38, 42, 44])[gs]
JOIN models m ON m.id = v.model_id;

INSERT INTO rent_sessions (id, start_time, end_time, default_price, user_id, rate_id, vehicle_id)
SELECT
    10 + gs,
    now() - (gs * 10 || ' days')::interval,
    now() - (gs * 10 || ' days')::interval + (1 + gs % 5 || ' hours')::interval,
    m.base_price,
    10 + gs,
    (ARRAY[1, 2, 3, 4, 7, 8, 9])[(gs % 7) + 1],
    10 + gs
FROM generate_series(1, 50) AS gs
JOIN vehicles v ON v.id = 10 + gs
JOIN models m ON m.id = v.model_id;

-- Дополнительные завершённые аренды (200): у каждого автомобиля 11–60
-- появляется ещё 4 разных пользователя (итого 5), у пользователей — несколько
-- завершённых аренд. Раунды разнесены на 20 дней, чтобы интервалы не
-- пересекались по EXCLUDE-ограничению.
INSERT INTO rent_sessions (id, start_time, end_time, default_price, user_id, rate_id, vehicle_id)
SELECT
    60 + (r.round_no - 1) * 50 + gs,
    now() - ((gs * 10 + r.round_no * 20) || ' days')::interval,
    now() - ((gs * 10 + r.round_no * 20) || ' days')::interval
        + (1 + (gs + r.round_no) % 5 || ' hours')::interval,
    m.base_price,
    ((10 + gs + r.round_no * 25 - 1) % 150) + 1,
    (ARRAY[1, 2, 3, 4, 7, 8, 9])[((gs + r.round_no) % 7) + 1],
    10 + gs
FROM generate_series(1, 50) AS gs
CROSS JOIN generate_series(1, 4) AS r(round_no)
JOIN vehicles v ON v.id = 10 + gs
JOIN models m ON m.id = v.model_id;

-- ---------------------------------------------------------------------------
-- Парковки (16)
-- ---------------------------------------------------------------------------
INSERT INTO parking_lots (id, name, address, location, boundary)
SELECT
    p.gs,
    'Парковка №' || p.gs,
    CASE WHEN p.gs = 15 THEN NULL ELSE 'г. Москва, ул. Примерная, д. ' || p.gs END,
    ST_SetSRID(ST_MakePoint(p.lon, p.lat), 4326)::geography,
    ST_MakeEnvelope(
        p.lon - 0.0005,
        p.lat - 0.0005,
        p.lon + 0.0005,
        p.lat + 0.0005,
        4326
    )::geography
FROM (
    SELECT
        gs,
        (55.6 + (gs % 15) * 0.01)::double precision AS lat,
        (37.5 + (gs % 15) * 0.01)::double precision AS lon
    FROM generate_series(1, 15) AS gs
) AS p;

-- Парковка №16 рядом с парковкой №5 (55.65, 37.55): центр (55.652, 37.555),
-- расстояние около 0.39 км (в пределах километра).
INSERT INTO parking_lots (id, name, address, location, boundary) VALUES (
    16,
    'Парковка №16',
    'г. Москва, ул. Примерная, д. 16',
    ST_SetSRID(ST_MakePoint(37.555, 55.652), 4326)::geography,
    ST_MakeEnvelope(37.5545, 55.6515, 37.5555, 55.6525, 4326)::geography
);

-- ---------------------------------------------------------------------------
-- API-ключи (5): для датчиков и службы ТО
-- ---------------------------------------------------------------------------
INSERT INTO sensor_keys (id, key_hash, name, vehicle_id, created_at, expires_at, revoked_at) VALUES
    (1, 'seed_key_hash_sensor_1', 'Датчик №1', 1, now() - interval '30 days', NULL,                        NULL),
    (2, 'seed_key_hash_sensor_2', 'Датчик №2', 2, now() - interval '20 days', NULL,                        now() - interval '5 days'),
    (5, 'seed_key_hash_sensor_3', 'Датчик №3', 3, now() - interval '40 days', now() + interval '30 days', NULL);

INSERT INTO maintenance_keys (id, key_hash, name, created_at, expires_at, revoked_at) VALUES
    (3, 'seed_key_hash_maintenance_1',  'Служба ТО',          now() - interval '60 days', NULL,                        NULL),
    (4, 'seed_key_hash_maintenance_2',  'Служба ТО (срочный)', now() - interval '10 days', now() + interval '90 days', NULL);

-- ---------------------------------------------------------------------------
-- Команды автомобилям (20)
-- ---------------------------------------------------------------------------
INSERT INTO vehicle_commands (id, vehicle_id, type, status, created_at, expires_at, acknowledged_at)
SELECT
    gs,
    gs,
    CASE WHEN gs % 2 = 0 THEN 'unlock' ELSE 'lock' END::command_type,
    CASE
        WHEN gs % 3 = 0 THEN 'pending'
        WHEN gs % 3 = 1 THEN 'executed'
        ELSE 'failed'
    END::command_status,
    now() - (gs || ' minutes')::interval,
    CASE WHEN gs % 3 = 0 THEN now() + interval '10 minutes' ELSE NULL END,
    CASE
        WHEN gs % 3 IN (1, 2) THEN now() - (gs || ' minutes')::interval + interval '1 minute'
        ELSE NULL
    END
FROM generate_series(1, 20) AS gs;

-- ---------------------------------------------------------------------------
-- Демо-данные: автомобили, готовые к аренде, и ключи датчиков для них.
-- ---------------------------------------------------------------------------
INSERT INTO vehicles (id, registration_number, require_repair, model_id) VALUES
    (101, 'DEMO101', false, 1),
    (102, 'DEMO102', false, 2),
    (103, 'DEMO103', false, 4);

INSERT INTO vehicle_passports (
    vehicle_id, vin, series, number, issue_date, manufacture_year, color, technical_category
) VALUES
    (101, 'DEMO0000000000101', '0101', '000101', DATE '2022-01-10', 2022, 'белый',  'B'),
    (102, 'DEMO0000000000102', '0102', '000102', DATE '2022-02-10', 2022, 'серый',  'B'),
    (103, 'DEMO0000000000103', '0103', '000103', DATE '2022-03-10', 2022, 'чёрный', 'B');

INSERT INTO vehicle_states (vehicle_id, location, mileage, fuel_level, battery_level) VALUES
    (101, ST_SetSRID(ST_MakePoint(37.55, 55.65), 4326)::geography, 10000, 80, NULL),
    (102, ST_SetSRID(ST_MakePoint(37.56, 55.66), 4326)::geography, 10000, 75, NULL),
    (103, ST_SetSRID(ST_MakePoint(37.54, 55.64), 4326)::geography, 10000, 90, NULL);

INSERT INTO vehicle_status_history (vehicle_id, status, active_from, active_to) VALUES
    (101, 'available', now() - interval '1 day', NULL),
    (102, 'available', now() - interval '1 day', NULL),
    (103, 'available', now() - interval '1 day', NULL);

INSERT INTO sensor_keys (id, key_hash, name, vehicle_id, created_at, expires_at, revoked_at) VALUES
    (6, '15e795abd3cc704db8a49515cbaa84b7b51dc3753d25552555ca7b834340e567', 'Датчик демо 101', 101, now(), NULL, NULL),
    (7, 'c1d5ece3982c2f1a0aac2cecb74251922f0462ba472bb58c902c842556db2946', 'Датчик демо 102', 102, now(), NULL, NULL),
    (8, '5d75470c30e2b71a7c98d6f889046192c98a44230a177083a20195cb7092fe10', 'Датчик демо 103', 103, now(), NULL, NULL);

-- ---------------------------------------------------------------------------
-- Поднимаем identity-последовательности до max(id), чтобы приложение не
-- конфликтовало с явно заданными идентификаторами.
-- ---------------------------------------------------------------------------
SELECT setval(pg_get_serial_sequence('technical_classes', 'id'), (SELECT max(id) FROM technical_classes));
SELECT setval(pg_get_serial_sequence('models', 'id'),           (SELECT max(id) FROM models));
SELECT setval(pg_get_serial_sequence('rates', 'id'),            (SELECT max(id) FROM rates));
SELECT setval(pg_get_serial_sequence('users', 'id'),            (SELECT max(id) FROM users));
SELECT setval(pg_get_serial_sequence('vehicles', 'id'),         (SELECT max(id) FROM vehicles));
SELECT setval(pg_get_serial_sequence('rent_sessions', 'id'),    (SELECT max(id) FROM rent_sessions));
SELECT setval(pg_get_serial_sequence('parking_lots', 'id'),     (SELECT max(id) FROM parking_lots));
SELECT setval('api_key_id_seq', GREATEST(
    (SELECT COALESCE(max(id), 0) FROM sensor_keys),
    (SELECT COALESCE(max(id), 0) FROM maintenance_keys)
));
SELECT setval(pg_get_serial_sequence('vehicle_commands', 'id'), (SELECT max(id) FROM vehicle_commands));

COMMIT;

-- ---------------------------------------------------------------------------
-- Проверка: суммарно должно быть 1616 записей.
-- ---------------------------------------------------------------------------
SELECT
    (SELECT count(*) FROM technical_classes) +
    (SELECT count(*) FROM models) +
    (SELECT count(*) FROM rates) +
    (SELECT count(*) FROM users) +
    (SELECT count(*) FROM passports) +
    (SELECT count(*) FROM driver_licenses) +
    (SELECT count(*) FROM vehicles) +
    (SELECT count(*) FROM vehicle_states) +
    (SELECT count(*) FROM vehicle_passports) +
    (SELECT count(*) FROM vehicle_status_history) +
    (SELECT count(*) FROM rent_sessions) +
    (SELECT count(*) FROM parking_lots) +
    (SELECT count(*) FROM sensor_keys) +
    (SELECT count(*) FROM maintenance_keys) +
    (SELECT count(*) FROM vehicle_commands) AS total_records;
