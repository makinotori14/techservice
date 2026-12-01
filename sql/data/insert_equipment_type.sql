INSERT INTO equipment_types (name)
VALUES (%(name)s)
RETURNING equipment_type_id;
