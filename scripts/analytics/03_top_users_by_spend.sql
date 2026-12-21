-- 3. Рейтинг пользователей по расчётной трате за завершённые аренды.
-- Все стоимости в БД — Numeric(10,2) в рублях.
-- Стоимость аренды: default_price + cost_per_unit * elapsed_seconds /
-- unit_seconds (фактическая длительность с дробной частью), округление
-- до копейки.
-- Конструкции: CTE, INNER JOIN, агрегаты, GROUP BY, HAVING, оконная функция RANK.
WITH user_spend AS (
    SELECT
        u.id AS user_id,
        u.email,
        COUNT(*) AS rent_count,
        ROUND(SUM(r.default_price)::numeric, 2) AS base_price_sum,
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
        ) AS total_spent,
        MAX(r.start_time) AS last_rent_at
    FROM users u
    JOIN rent_sessions r ON r.user_id = u.id
    JOIN rates rt ON rt.id = r.rate_id
    WHERE r.end_time IS NOT NULL
    GROUP BY u.id, u.email
    HAVING COUNT(*) >= 2
)
SELECT
    user_id,
    email,
    rent_count,
    base_price_sum,
    total_spent,
    last_rent_at,
    RANK() OVER (ORDER BY total_spent DESC) AS spend_rank
FROM user_spend
ORDER BY spend_rank, user_id;
