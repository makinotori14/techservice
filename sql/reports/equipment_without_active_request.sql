SELECT e.inventory_number, e.model_name, t.name AS equipment_type,
       rm.building, rm.room_number
FROM equipment e
JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
JOIN rooms rm ON rm.room_id = e.room_id
WHERE e.is_active
  AND NOT EXISTS (
      SELECT 1 FROM repair_requests r
      WHERE r.equipment_id = e.equipment_id
        AND r.status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS')
  )
  AND (strpos(lower(e.inventory_number), lower(%(search)s)) > 0
       OR strpos(lower(e.model_name), lower(%(search)s)) > 0)
ORDER BY e.inventory_number, e.equipment_id
LIMIT %(limit)s
