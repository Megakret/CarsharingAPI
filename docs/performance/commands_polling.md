# Запрос

`GET /cars/{car_id}/commands` — polling датчика (`PostgresCommandsRepository.get_latest_pending`).

```sql
SELECT
    c.id,
    c.type,
    c.status,
    c.created_at,
    c.expires_at
FROM vehicle_commands c
WHERE c.vehicle_id = 250
  AND c.status = 'pending'
  AND (
        c.expires_at IS NULL
        OR c.expires_at > now()
      )
ORDER BY c.created_at DESC, c.id DESC
LIMIT 1;
```

# Индекс

```sql
CREATE INDEX IF NOT EXISTS idx_vehicle_commands_pending_poll
ON vehicle_commands USING btree (vehicle_id, created_at DESC, id DESC)
WHERE status = 'pending';
```

Частичный индекс хранит только `pending`-команды (в тестовом наборе ~2 800 из 50 000 строк), поэтому:
- запрос ищет по `vehicle_id` и сразу читает индекс в нужном порядке `created_at DESC, id DESC`, останавливаясь на `LIMIT 1`;
- условие по `expires_at` остаётся в `Filter`, но проверяется только для найденных кандидатов;
- вставка/изменение `executed`/`failed` команд не раздувают индекс.

# План до индекса

```text
Limit  (cost=1717.45..1717.46 rows=1 width=28) (actual time=3.298..3.299 rows=1 loops=1)
  Buffers: shared hit=462
  ->  Sort  (cost=1717.45..1717.46 rows=1 width=28) (actual time=3.298..3.298 rows=1 loops=1)
        Sort Key: created_at DESC, id DESC
        ->  Seq Scan on vehicle_commands c  (cost=0.00..1717.44 rows=1 width=28) (actual time=3.292..3.293 rows=1 loops=1)
              Filter: ((vehicle_id = 250) AND (status = 'pending'::command_status) AND ((expires_at IS NULL) OR (expires_at > now())))
              Rows Removed by Filter: 49999
              Buffers: shared hit=462
Planning Time: 0.079 ms
Execution Time: 3.313 ms
```

# План после индекса

```text
Limit  (cost=0.28..8.30 rows=1 width=28) (actual time=0.006..0.007 rows=1 loops=1)
  Buffers: shared hit=4
  ->  Index Scan using idx_vehicle_commands_pending_poll on vehicle_commands c  (cost=0.28..8.30 rows=1 width=28) (actual time=0.006..0.006 rows=1 loops=1)
        Index Cond: (vehicle_id = 250)
        Filter: ((expires_at IS NULL) OR (expires_at > now()))
        Index Searches: 1
        Buffers: shared hit=4
Planning Time: 0.043 ms
Execution Time: 0.030 ms
```

# Влияние на запись

Замеры на наборе из `scripts/load_100k.py`, медиана 3 прогонов, операции выполнялись в транзакции с откатом.

| Операция | До индекса | После индекса | Изменение |
| --- | ---: | ---: | ---: |
| INSERT 2 000 pending-команд | 19.95 мс | 22.35 мс | +12% |
| UPDATE 2 000 pending → executed | 20.79 мс | 22.63 мс | +9% |

# Итог

| Метрика | До | После |
| --- | ---: | ---: |
| Время SELECT (EXPLAIN ANALYZE) | ~3.3 мс | ~0.02–0.03 мс |
| Buffers | 462 | 4 |
| План | Seq Scan + Sort | Index Scan с частичным индексом |

Ускорение запроса — примерно в 100 раз. Нагрузка на запись небольшая, потому что индекс частичный и содержит только `pending`-строки.
