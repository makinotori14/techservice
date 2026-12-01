INSERT INTO employees (
    department_id, full_name, email, password_hash,
    can_assign, can_repair, is_active
)
VALUES (
    %(department_id)s, %(full_name)s, %(email)s, %(password_hash)s,
    COALESCE(%(can_assign)s, FALSE),
    COALESCE(%(can_repair)s, FALSE),
    COALESCE(%(is_active)s, TRUE)
)
RETURNING employee_id;
