SELECT e.equipment_id, e.inventory_number, e.model_name, e.equipment_type_id,
       e.room_id, e.is_active, t.name AS equipment_type, r.building, r.room_number
FROM equipment e
JOIN equipment_types t ON t.equipment_type_id = e.equipment_type_id
JOIN rooms r ON r.room_id = e.room_id
WHERE e.equipment_id = %s
