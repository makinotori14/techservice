SELECT e.equipment_id, e.inventory_number, e.model_name, e.equipment_type_id,
       e.room_id, e.is_active, t.name AS equipment_type, r.building, r.room_number
FROM equipment e
JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
JOIN rooms r ON r.room_id = e.room_id
WHERE (%(equipment_type_id)s::bigint IS NULL OR e.equipment_type_id = %(equipment_type_id)s)
  AND (%(is_active)s::boolean IS NULL OR e.is_active = %(is_active)s)
  AND (strpos(lower(e.inventory_number), lower(%(search)s)) > 0
       OR strpos(lower(e.model_name), lower(%(search)s)) > 0)
