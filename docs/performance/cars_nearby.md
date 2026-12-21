# Запрос
```sql
EXPLAIN (ANALYZE) SELECT
    v.id,
    m.base_price AS start_cost,
    m.brand,
    m.name AS model_name,
    v.require_repair,
    ST_Y(vs.location::geometry) AS latitude,
    ST_X(vs.location::geometry) AS longitude
FROM vehicles v
JOIN models m ON m.id = v.model_id
JOIN vehicle_states vs ON vs.vehicle_id = v.id
WHERE v.deleted_at IS NULL
  AND ST_Intersects(
        vs.location,
        ST_MakeEnvelope(37.50, 55.60, 37.80, 55.85, 4326)::geography
      )
  AND (
        SELECT h.status
        FROM vehicle_status_history h
        WHERE h.vehicle_id = v.id
          AND h.active_to IS NULL
          AND h.active_from <= statement_timestamp()
        ORDER BY h.active_from DESC
        LIMIT 1
      ) = 'available'
  AND NOT EXISTS (
        SELECT 1
        FROM rent_sessions r
        WHERE r.vehicle_id = v.id
          AND r.end_time IS NULL
      )
  -- при необходимости фильтр модели:
  -- AND m.name ILIKE '%Model-1%'
ORDER BY
    ST_Distance(
        vs.location,
        ST_SetSRID(ST_MakePoint(37.675, 55.725), 4326)::geography
    ),
    v.id
LIMIT 20 OFFSET 0;
```
# План EXPLAIN

```text
"QUERY PLAN"
"Limit  (cost=59887.06..59887.08 rows=8 width=49) (actual time=78.648..78.654 rows=20.00 loops=1)"
"  Buffers: shared hit=31528"
"  ->  Sort  (cost=59887.06..59887.08 rows=8 width=49) (actual time=78.646..78.650 rows=20.00 loops=1)"
"        Sort Key: (st_distance(vs.location, '0101000020E61000006666666666D64240CDCCCCCCCCDC4B40'::geography, true)), v.id"
"        Sort Method: top-N heapsort  Memory: 27kB"
"        Buffers: shared hit=31528"
"        ->  Nested Loop Anti Join  (cost=0.43..59886.94 rows=8 width=49) (actual time=2.527..77.826 rows=2252.00 loops=1)"
"              Buffers: shared hit=31528"
"              ->  Nested Loop  (cost=0.28..59781.04 rows=8 width=57) (actual time=2.504..70.152 rows=2318.00 loops=1)"
"                    Join Filter: (m.id = v.model_id)"
"                    Rows Removed by Join Filter: 136762"
"                    Buffers: shared hit=29209"
"                    ->  Seq Scan on models m  (cost=0.00..1.60 rows=60 width=24) (actual time=0.012..0.020 rows=60.00 loops=1)"
"                          Buffers: shared hit=1"
"                    ->  Materialize  (cost=0.28..59772.26 rows=8 width=41) (actual time=0.002..0.985 rows=2318.00 loops=60)"
"                          Storage: Memory  Maximum Storage: 195kB"
"                          Buffers: shared hit=29208"
"                          ->  Nested Loop  (cost=0.28..59772.22 rows=8 width=41) (actual time=0.106..51.651 rows=2318.00 loops=1)"
"                                Buffers: shared hit=29208"
"                                ->  Seq Scan on vehicles v  (cost=0.00..59333.00 rows=24 width=9) (actual time=0.031..12.342 rows=4850.00 loops=1)"
"                                      Filter: ((deleted_at IS NULL) AND ((SubPlan 1) = 'available'::vehicle_status))"
"                                      Rows Removed by Filter: 150"
"                                      Buffers: shared hit=14658"
"                                      SubPlan 1"
"                                        ->  Limit  (cost=0.29..11.85 rows=1 width=12) (actual time=0.002..0.002 rows=1.00 loops=4875)"
"                                              Buffers: shared hit=14625"
"                                              ->  Index Scan Backward using pk_vehicle_status_history on vehicle_status_history h  (cost=0.29..11.85 rows=1 width=12) (actual time=0.002..0.002 rows=1.00 loops=4875)"
"                                                    Index Cond: ((vehicle_id = v.id) AND (active_from <= statement_timestamp()))"
"                                                    Filter: (active_to IS NULL)"
"                                                    Index Searches: 4875"
"                                                    Buffers: shared hit=14625"
"                                ->  Index Scan using pk_vehicle_states on vehicle_states vs  (cost=0.28..18.30 rows=1 width=36) (actual time=0.008..0.008 rows=0.48 loops=4850)"
"                                      Index Cond: (vehicle_id = v.id)"
"                                      Filter: st_intersects(location, '0103000020E610000001000000050000000000000000C04240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCCC4B40'::geography)"
"                                      Rows Removed by Filter: 1"
"                                      Index Searches: 4850"
"                                      Buffers: shared hit=14550"
"              ->  Index Only Scan using uq_rent_sessions_active_vehicle on rent_sessions r  (cost=0.14..0.66 rows=1 width=4) (actual time=0.001..0.001 rows=0.03 loops=2318)"
"                    Index Cond: (vehicle_id = v.id)"
"                    Heap Fetches: 0"
"                    Index Searches: 2318"
"                    Buffers: shared hit=2319"
"Planning:"
"  Buffers: shared hit=22"
"Planning Time: 0.900 ms"
"Execution Time: 78.724 ms"
```

## Индекс

```sql
CREATE INDEX IF NOT EXISTS vehicle_states_location_idx
ON vehicle_states USING gist (location);
```

GiST-индекс по `geography` ускоряет предварительный поиск по bounding box (`&&`), после чего PostGIS делает точную recheck-проверку `ST_Intersects` через `Filter`.

## План после индекса

```text

"QUERY PLAN"
"Limit  (cost=36833.77..36833.79 rows=8 width=49) (actual time=53.455..53.463 rows=20.00 loops=1)"
"  Buffers: shared hit=17503"
"  ->  Sort  (cost=36833.77..36833.79 rows=8 width=49) (actual time=53.452..53.457 rows=20.00 loops=1)"
"        Sort Key: (st_distance(vs.location, '0101000020E61000006666666666D64240CDCCCCCCCCDC4B40'::geography, true)), v.id"
"        Sort Method: top-N heapsort  Memory: 27kB"
"        Buffers: shared hit=17503"
"        ->  Nested Loop Anti Join  (cost=0.57..36833.65 rows=8 width=49) (actual time=1.508..52.599 rows=2252.00 loops=1)"
"              Buffers: shared hit=17503"
"              ->  Nested Loop  (cost=0.43..36727.76 rows=8 width=57) (actual time=1.478..44.343 rows=2318.00 loops=1)"
"                    Join Filter: (m.id = v.model_id)"
"                    Rows Removed by Join Filter: 136762"
"                    Buffers: shared hit=15184"
"                    ->  Seq Scan on models m  (cost=0.00..1.60 rows=60 width=24) (actual time=0.012..0.027 rows=60.00 loops=1)"
"                          Buffers: shared hit=1"
"                    ->  Materialize  (cost=0.43..36718.98 rows=8 width=41) (actual time=0.002..0.553 rows=2318.00 loops=60)"
"                          Storage: Memory  Maximum Storage: 195kB"
"                          Buffers: shared hit=15183"
"                          ->  Nested Loop  (cost=0.43..36718.94 rows=8 width=41) (actual time=0.097..25.592 rows=2318.00 loops=1)"
"                                Buffers: shared hit=15183"
"                                ->  Index Scan using vehicle_states_location_idx on vehicle_states vs  (cost=0.15..16693.18 rows=1632 width=36) (actual time=0.067..14.569 rows=2388.00 loops=1)"
"                                      Index Cond: (location && '0103000020E610000001000000050000000000000000C04240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCCC4B40'::geography)"
"                                      Filter: st_intersects(location, '0103000020E610000001000000050000000000000000C04240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCEC4B406666666666E64240CDCCCCCCCCCC4B400000000000C04240CDCCCCCCCCCC4B40'::geography)"
"                                      Rows Removed by Filter: 418"
"                                      Index Searches: 1"
"                                      Buffers: shared hit=1035"
"                                ->  Index Scan using pk_vehicles on vehicles v  (cost=0.28..12.27 rows=1 width=9) (actual time=0.004..0.004 rows=0.97 loops=2388)"
"                                      Index Cond: (id = vs.vehicle_id)"
"                                      Filter: ((deleted_at IS NULL) AND ((SubPlan 1) = 'available'::vehicle_status))"
"                                      Rows Removed by Filter: 0"
"                                      Index Searches: 2388"
"                                      Buffers: shared hit=14148"
"                                      SubPlan 1"
"                                        ->  Limit  (cost=0.29..11.85 rows=1 width=12) (actual time=0.002..0.002 rows=1.00 loops=2328)"
"                                              Buffers: shared hit=6984"
"                                              ->  Index Scan Backward using pk_vehicle_status_history on vehicle_status_history h  (cost=0.29..11.85 rows=1 width=12) (actual time=0.002..0.002 rows=1.00 loops=2328)"
"                                                    Index Cond: ((vehicle_id = v.id) AND (active_from <= statement_timestamp()))"
"                                                    Filter: (active_to IS NULL)"
"                                                    Index Searches: 2328"
"                                                    Buffers: shared hit=6984"
"              ->  Index Only Scan using uq_rent_sessions_active_vehicle on rent_sessions r  (cost=0.14..0.66 rows=1 width=4) (actual time=0.001..0.001 rows=0.03 loops=2318)"
"                    Index Cond: (vehicle_id = v.id)"
"                    Heap Fetches: 0"
"                    Index Searches: 2318"
"                    Buffers: shared hit=2319"
"Planning:"
"  Buffers: shared hit=47"
"Planning Time: 1.638 ms"
"Execution Time: 53.549 ms"
```

# Сравнение

Замеры на наборе из `scripts/load_100k.py`, медиана 3 прогонов.

| Метрика | До индекса | После индекса |
| --- | ---: | ---: |
| Время SELECT (EXPLAIN ANALYZE) | 76.9 мс | 52.3 мс |
| Buffers | 33 846 | 19 818 |
| Ускорение | — | ~1.5× |
| Основной узел по `vehicle_states` | Seq Scan + Index Scan `pk_vehicle_states` | Index Scan `vehicle_states_location_idx` |

# Влияние на запись

Замеры на наборе из `scripts/load_100k.py`, медиана 3 прогонов, операции выполнялись в транзакции с откатом. Для INSERT временные автомобили создавались заранее вне измеряемого интервала.

| Операция | До индекса | После индекса | Изменение |
| --- | ---: | ---: | ---: |
| INSERT 1 000 строк `vehicle_states` | 25.47 мс | 29.34 мс | +15% |
| UPDATE 1 000 локаций `vehicle_states` | 9.61 мс | 15.14 мс | +58% |

GiST-индекс обновляется при каждом изменении `location` — это основная причина замедления UPDATE (примерно с 0.010 до 0.015 мс на строку). Для датчика, который обновляет состояние раз в 2 секунды, это незаметно на фоне HTTP-запроса, но в пакетных обновлениях локаций накладные расходы стоит учитывать.

# Итог

Индекс даёт ускорение пространственного запроса примерно в 1.5 раза и сокращает число читаемых буферов примерно на 41%, при этом:
- INSERT в `vehicle_states` замедляется примерно на 15%;
- UPDATE `location` замедляется примерно на 58% (около 0.015 мс на строку).
