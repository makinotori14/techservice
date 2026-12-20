SELECT employee_id, department_id, full_name, email, can_assign, can_repair, is_active
FROM employees
WHERE (%(is_active)s::boolean IS NULL OR is_active = %(is_active)s)
  AND (%(can_repair)s::boolean IS NULL OR can_repair = %(can_repair)s)
  AND (strpos(lower(full_name), lower(%(search)s)) > 0
       OR strpos(lower(email), lower(%(search)s)) > 0)
