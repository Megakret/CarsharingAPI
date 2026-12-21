-- 4. Простаивающие автомобили: никогда не были в аренде и не находятся на ТО.
-- Конструкции: LEFT JOIN (внешнее соединение), NOT EXISTS, подзапрос.
SELECT
    v.id AS vehicle_id,
    v.registration_number,
    m.brand,
    m.name AS model_name,
    v.require_repair
FROM vehicles v
JOIN models m ON m.id = v.model_id
LEFT JOIN rent_sessions r ON r.vehicle_id = v.id
WHERE v.deleted_at IS NULL
  AND r.id IS NULL
  AND NOT EXISTS (
      SELECT 1
      FROM vehicle_status_history h
      WHERE h.vehicle_id = v.id
        AND h.status = 'on_maintenance'
        AND h.active_to IS NULL
  )
ORDER BY v.id;
