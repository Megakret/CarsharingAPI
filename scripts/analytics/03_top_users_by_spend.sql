-- 3. Рейтинг пользователей по расчётной трате за завершённые аренды.
-- Оценка стоимости: default_price + округлённые вверх единицы тарификации *
-- cost_per_unit (единицы: минуты или часы по billing_unit).
-- Конструкции: CTE, INNER JOIN, агрегаты, GROUP BY, HAVING, оконная функция RANK.
WITH user_spend AS (
    SELECT
        u.id AS user_id,
        u.email,
        COUNT(*) AS rent_count,
        ROUND(SUM(r.default_price)::numeric, 2) AS base_price_sum,
        ROUND(
            SUM(
                r.default_price
                + CEIL(
                    GREATEST(
                        CASE
                            WHEN rt.billing_unit = 'minute'
                                THEN EXTRACT(EPOCH FROM (r.end_time - r.start_time)) / 60.0
                            ELSE EXTRACT(EPOCH FROM (r.end_time - r.start_time)) / 3600.0
                        END,
                        1
                    )
                ) * rt.cost_per_unit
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
