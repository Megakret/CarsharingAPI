-- 1. Операционный отчёт: активные аренды с пользователем, автомобилем,
-- моделью, тарифом и прошедшим временем.
-- Конструкции: VIEW, многотабличный JOIN, оконная функция ROW_NUMBER.
SELECT
    ar.rent_id,
    ar.email,
    ar.vehicle_id,
    v.registration_number,
    m.brand,
    m.name AS model_name,
    ar.rate_name,
    ROUND(
        (EXTRACT(EPOCH FROM (statement_timestamp() - ar.start_time)) / 60.0)::numeric,
        1
    ) AS elapsed_minutes,
    ROW_NUMBER() OVER (ORDER BY ar.start_time) AS seq
FROM active_rents_view ar
JOIN vehicles v ON v.id = ar.vehicle_id
JOIN models m ON m.id = v.model_id
ORDER BY ar.start_time;
