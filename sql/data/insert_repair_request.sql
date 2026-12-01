INSERT INTO repair_requests (
    equipment_id, fault_category_id, description, priority, status, created_at
)
VALUES (
    %(equipment_id)s, %(fault_category_id)s, %(description)s,
    COALESCE(%(priority)s, 'MEDIUM'),
    COALESCE(%(status)s, 'NEW'),
    COALESCE(%(created_at)s, CURRENT_TIMESTAMP)
)
RETURNING request_id;
