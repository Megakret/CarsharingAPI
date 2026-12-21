-- 7. Комплексный аналитический отчёт №1: помесячная выручка (в рублях) от
-- завершённых аренд, накопленная выручка, сравнение с предыдущим месяцем.
-- Все стоимости в БД — Numeric(10,2) в рублях.
-- Стоимость = ROUND(default_price + cost_per_unit * elapsed_seconds /
-- unit_seconds, 2).
-- Этапы: расчёт стоимости аренды -> агрегация по месяцам с HAVING ->
-- оконные SUM OVER и LAG.
-- Конструкции: многоэтапный CTE, JOIN, агрегаты, GROUP BY, HAVING,
-- оконные SUM OVER и LAG.
WITH rent_costs AS (
    SELECT
        r.id AS rent_id,
        date_trunc('month', r.start_time) AS month,
        r.user_id,
        ROUND(
            r.default_price
            + rt.cost_per_unit
              * EXTRACT(EPOCH FROM (r.end_time - r.start_time))
              / CASE
                    WHEN rt.billing_unit = 'minute' THEN 60
                    ELSE 3600
                END,
            2
        ) AS cost
    FROM rent_sessions r
    JOIN rates rt ON rt.id = r.rate_id
    WHERE r.end_time IS NOT NULL
),
monthly_revenue AS (
    SELECT
        rc.month,
        COUNT(*) AS completed_rents,
        COUNT(DISTINCT rc.user_id) AS unique_users,
        ROUND(SUM(rc.cost)::numeric, 2) AS revenue
    FROM rent_costs rc
    GROUP BY rc.month
    HAVING SUM(rc.cost) > 0
)
SELECT
    mr.month,
    mr.completed_rents,
    mr.unique_users,
    mr.revenue,
    ROUND(
        SUM(mr.revenue) OVER (
            ORDER BY mr.month
            ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
        ),
        2
    ) AS cumulative_revenue,
    ROUND(LAG(mr.revenue) OVER (ORDER BY mr.month), 2) AS prev_month_revenue,
    ROUND(
        mr.revenue - LAG(mr.revenue) OVER (ORDER BY mr.month),
        2
    ) AS revenue_delta
FROM monthly_revenue mr
ORDER BY mr.month;
