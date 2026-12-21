# Запрос

`GET /users/{user_id}/rents/history` — история завершённых аренд (`PostgresUsersRepository.get_completed_rents`).

```sql
SELECT
    r.id AS rent_id,
    r.start_time,
    r.end_time,
    r.default_price,
    r.rate_id,
    rt.name AS rate_name,
    rt.billing_unit,
    rt.cost_per_unit,
    r.vehicle_id,
    m.brand,
    m.name AS model_name
FROM rent_sessions r
JOIN rates rt ON rt.id = r.rate_id
JOIN vehicles v ON v.id = r.vehicle_id
JOIN models m ON m.id = v.model_id
WHERE r.user_id = 12345
  AND r.end_time IS NOT NULL
ORDER BY r.end_time DESC, r.id DESC
LIMIT 20 OFFSET 0;
```

# Индекс

```sql
CREATE INDEX IF NOT EXISTS idx_rent_sessions_user_history
ON rent_sessions USING btree (user_id, end_time DESC, id DESC)
WHERE end_time IS NOT NULL;
```

Индекс частичный: активные аренды (`end_time IS NULL`) в него не попадают, хотя запрос истории их и не выбирает. По `user_id` выполняется поиск, а порядок `end_time DESC, id DESC` совпадает с сортировкой запроса.

# План до индекса

```text
Limit  (cost=1971.74..1971.75 rows=5 width=77) (actual time=5.417..5.420 rows=4 loops=1)
  Buffers: shared hit=846
  ->  Sort  (cost=1971.74..1971.75 rows=5 width=77) (actual time=5.416..5.418 rows=4 loops=1)
        Sort Key: r.end_time DESC, r.id DESC
        ->  Nested Loop  (cost=0.28..1971.68 rows=5 width=77) (actual time=5.364..5.410 rows=4 loops=1)
              Join Filter: (m.id = v.model_id)
              Rows Removed by Join Filter: 236
              ->  Seq Scan on models m  (cost=0.00..1.60 rows=60 width=19)
              ->  Materialize
                    ->  Nested Loop
                          Join Filter: (rt.id = r.rate_id)
                          Rows Removed by Join Filter: 36
                          ->  Seq Scan on rates rt  (cost=0.00..1.10 rows=10 width=29)
                          ->  Materialize
                                ->  Seq Scan on rent_sessions r  (cost=0.00..1922.20 rows=5 width=37) (actual time=0.761..5.309 rows=4 loops=1)
                                      Filter: ((end_time IS NOT NULL) AND (user_id = 12345))
                                      Rows Removed by Filter: 87212
                                      Buffers: shared hit=832
                                      ->  Index Scan using pk_vehicles on vehicles v
                                            Index Cond: (id = r.vehicle_id)
Planning Time: 0.341 ms
Execution Time: 5.453 ms
```

# План после индекса

```text
Limit  (cost=67.60..67.62 rows=5 width=77) (actual time=0.084..0.087 rows=4 loops=1)
  Buffers: shared hit=28
  ->  Sort  (cost=67.60..67.62 rows=5 width=77) (actual time=0.083..0.085 rows=4 loops=1)
        Sort Key: r.end_time DESC, r.id DESC
        ->  Nested Loop  (cost=4.88..67.55 rows=5 width=77) (actual time=0.049..0.077 rows=4 loops=1)
              ->  Nested Loop  (cost=4.74..66.75 rows=5 width=66)
                    ->  Nested Loop  (cost=4.46..25.24 rows=5 width=62)
                          Join Filter: (rt.id = r.rate_id)
                          Rows Removed by Join Filter: 36
                          ->  Seq Scan on rates rt
                          ->  Materialize
                                ->  Bitmap Heap Scan on rent_sessions r  (cost=4.46..23.38 rows=5 width=37) (actual time=0.016..0.020 rows=4 loops=1)
                                      Recheck Cond: ((user_id = 12345) AND (end_time IS NOT NULL))
                                      Heap Blocks: exact=4
                                      ->  Bitmap Index Scan on idx_rent_sessions_user_history  (cost=0.00..4.46 rows=5 width=0) (actual time=0.009..0.009 rows=4 loops=1)
                                            Index Cond: (user_id = 12345)
                    ->  Index Scan using pk_vehicles on vehicles v
                          Index Cond: (id = r.vehicle_id)
              ->  Index Scan using pk_models on models m
                    Index Cond: (id = v.model_id)
Planning Time: 0.495 ms
Execution Time: 0.126 ms
```

Для пользователя с небольшим числом аренд PostgreSQL выбирает Bitmap Index Scan + сортировку 4 строк. При большем объёме истории индекс также позволяет читать строки сразу в порядке `end_time DESC, id DESC`.

# Влияние на запись

Замеры на наборе из `scripts/load_100k.py`, медиана 3 прогонов, операции выполнялись в транзакции с откатом.

| Операция | До индекса | После индекса | Изменение |
| --- | ---: | ---: | ---: |
| INSERT 1 000 активных аренд (`end_time IS NULL`) | 52.00 мс | 52.61 мс | ~+1% (в пределах шума) |
| UPDATE 1 000 аренд: завершение (`end_time` меняется) | 33.70 мс | 38.54 мс | +14% |

Вставка активной аренды не добавляет запись в частичный индекс, потому что `end_time IS NULL`. При завершении аренды (`UPDATE ... SET end_time = ...`) строка попадает в индекс — отсюда ~+14% на обновлении.

# Итог

| Метрика | До | После |
| --- | ---: | ---: |
| Время SELECT (EXPLAIN ANALYZE) | ~5.4–6.6 мс | ~0.10–0.16 мс |
| Buffers | 846 | 28 |
| План | Seq Scan по 87k аренд | Bitmap Index Scan по частичному индексу |

Ускорение запроса — примерно в 40–50 раз. Вставка новых аренд практически не замедлилась; завершение аренды стало дороже примерно на 14%, что приемлемо для ускорения истории в десятки раз.
