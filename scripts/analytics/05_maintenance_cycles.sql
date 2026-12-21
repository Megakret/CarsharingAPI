-- 5. Циклы технического обслуживания: число периодов ТО, суммарные/максимальные
-- дни и средний интервал между окончанием прошлого ТО и началом следующего.
-- Конструкции: CTE, оконные функции LAG с PARTITION BY, агрегаты, GROUP BY, HAVING.
WITH maintenance_periods AS (
    SELECT
        h.vehicle_id,
        h.active_from,
        COALESCE(h.active_to, statement_timestamp()) AS period_end,
        LAG(h.active_to) OVER (
            PARTITION BY h.vehicle_id
            ORDER BY h.active_from
        ) AS previous_end
    FROM vehicle_status_history h
    WHERE h.status = 'on_maintenance'
)
SELECT
    v.id AS vehicle_id,
    v.registration_number,
    m.brand,
    m.name AS model_name,
    COUNT(*) AS maintenance_periods,
    ROUND(
        SUM(EXTRACT(EPOCH FROM (mp.period_end - mp.active_from)) / 86400.0)::numeric,
        2
    ) AS total_days,
    ROUND(
        MAX(EXTRACT(EPOCH FROM (mp.period_end - mp.active_from)) / 86400.0)::numeric,
        2
    ) AS max_days,
    MIN(mp.active_from) AS first_maintenance,
    MAX(mp.active_from) AS last_maintenance,
    ROUND(
        AVG(EXTRACT(EPOCH FROM (mp.active_from - mp.previous_end)) / 86400.0)::numeric,
        2
    ) AS avg_days_between
FROM maintenance_periods mp
JOIN vehicles v ON v.id = mp.vehicle_id
JOIN models m ON m.id = v.model_id
GROUP BY v.id, v.registration_number, m.brand, m.name
HAVING COUNT(*) >= 1
ORDER BY total_days DESC, v.id;
