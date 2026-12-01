INSERT INTO equipment (
    inventory_number, equipment_type_id, room_id, model_name, is_active
)
VALUES (
    %(inventory_number)s, %(equipment_type_id)s, %(room_id)s, %(model_name)s,
    COALESCE(%(is_active)s, TRUE)
)
RETURNING equipment_id;
