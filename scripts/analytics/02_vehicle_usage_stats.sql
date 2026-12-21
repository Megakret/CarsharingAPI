-- 2. Использование автомобилей: количество завершённых аренд, часы, средняя и
-- максимальная длительность, ранг по суммарным часам.
-- Конструкции: многоэтапный CTE, агрегаты, GROUP BY, HAVING, EXISTS, подзапрос,
-- оконные функции RANK и ROW_NUMBER.
WITH completed_rents AS (
    SELECT
        r.vehicle_id,
        r.id AS rent_id,
        EXTRACT(EPOCH FROM (r.end_time - r.start_time)) / 3600.0 AS duration_hours
    FROM rent_sessions r
    WHERE r.end_time IS NOT NULL
),
vehicle_totals AS (
    SELECT
        c.vehicle_id,
        COUNT(*) AS completed_rents,
        ROUND(SUM(c.duration_hours)::numeric, 2) AS total_hours,
        ROUND(AVG(c.duration_hours)::numeric, 2) AS avg_hours,
        ROUND(MAX(c.duration_hours)::numeric, 2) AS max_hours
    FROM completed_rents c
    GROUP BY c.vehicle_id
    HAVING SUM(c.duration_hours) > 0
)
SELECT
    v.id AS vehicle_id,
    v.registration_number,
    m.brand,
    m.name AS model_name,
    t.completed_rents,
    t.total_hours,
    t.avg_hours,
    t.max_hours,
    EXISTS (
        SELECT 1
        FROM rent_sessions a
        WHERE a.vehicle_id = v.id
          AND a.end_time IS NULL
    ) AS has_active_rent,
    RANK() OVER (ORDER BY t.total_hours DESC) AS usage_rank,
    ROW_NUMBER() OVER (ORDER BY t.total_hours DESC, v.id) AS row_no
FROM vehicle_totals t
JOIN vehicles v ON v.id = t.vehicle_id
JOIN models m ON m.id = v.model_id
WHERE v.deleted_at IS NULL
ORDER BY t.total_hours DESC, v.id;
