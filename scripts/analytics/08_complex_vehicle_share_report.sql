-- 8. Комплексный аналитический отчёт №2: выручка (в рублях) по автомобилям,
-- их место внутри модели и доля в выручке модели (топ-3 автомобиля каждой
-- модели). Все стоимости в БД — Numeric(10,2) в рублях.
-- Стоимость = ROUND(default_price + cost_per_unit * elapsed_seconds /
-- unit_seconds, 2).
-- Этапы: выручка по авто -> оконные DENSE_RANK и SUM OVER PARTITION BY ->
-- фильтрация по рангу.
-- Конструкции: многоэтапный CTE, JOIN, агрегаты, GROUP BY, HAVING,
-- оконные функции DENSE_RANK и SUM OVER (PARTITION BY).
WITH vehicle_revenue AS (
    SELECT
        r.vehicle_id,
        COUNT(*) AS completed_rents,
        ROUND(
            SUM(
                ROUND(
                    r.default_price
                    + rt.cost_per_unit
                      * EXTRACT(EPOCH FROM (r.end_time - r.start_time))
                      / CASE
                            WHEN rt.billing_unit = 'minute' THEN 60
                            ELSE 3600
                        END,
                    2
                )
            )::numeric,
            2
        ) AS revenue
    FROM rent_sessions r
    JOIN rates rt ON rt.id = r.rate_id
    WHERE r.end_time IS NOT NULL
    GROUP BY r.vehicle_id
    HAVING COUNT(*) >= 1
),
ranked AS (
    SELECT
        m.brand,
        m.name AS model_name,
        vr.vehicle_id,
        vr.completed_rents,
        vr.revenue,
        DENSE_RANK() OVER (
            PARTITION BY m.name
            ORDER BY vr.revenue DESC
        ) AS model_rank,
        ROUND(
            SUM(vr.revenue) OVER (PARTITION BY m.name)::numeric,
            2
        ) AS model_total_revenue,
        ROUND(
            100.0 * vr.revenue
            / NULLIF(SUM(vr.revenue) OVER (PARTITION BY m.name), 0),
            2
        ) AS share_percent
    FROM vehicle_revenue vr
    JOIN vehicles v ON v.id = vr.vehicle_id
    JOIN models m ON m.id = v.model_id
    WHERE v.deleted_at IS NULL
)
SELECT
    brand,
    model_name,
    vehicle_id,
    completed_rents,
    revenue,
    model_rank,
    model_total_revenue,
    share_percent
FROM ranked
WHERE model_rank <= 3
ORDER BY model_name, model_rank, vehicle_id;
