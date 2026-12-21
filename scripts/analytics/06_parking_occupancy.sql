-- 6. Загруженность парковок: площадь полигона, число автомобилей внутри
-- границы, наличие среди них арендованного автомобиля.
-- Конструкции: PostGIS ST_Area/ST_Covers, скалярные подзапросы, EXISTS, агрегаты.
SELECT
    p.id AS parking_id,
    p.name,
    p.address,
    ROUND((ST_Area(p.boundary) / 1000000.0)::numeric, 4) AS area_km2,
    (
        SELECT COUNT(*)
        FROM vehicle_states vs
        WHERE p.boundary IS NOT NULL
          AND ST_Covers(p.boundary::geometry, vs.location::geometry)
    ) AS vehicles_inside,
    EXISTS (
        SELECT 1
        FROM vehicle_states vs
        WHERE p.boundary IS NOT NULL
          AND ST_Covers(p.boundary::geometry, vs.location::geometry)
          AND EXISTS (
              SELECT 1
              FROM rent_sessions r
              WHERE r.vehicle_id = vs.vehicle_id
                AND r.end_time IS NULL
          )
    ) AS has_rented_vehicle,
    p.boundary IS NULL AS boundary_missing
FROM parking_lots p
ORDER BY vehicles_inside DESC, p.id;
