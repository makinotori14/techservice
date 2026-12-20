SELECT e.employee_id, e.department_id, e.full_name, e.email,
       e.can_assign, e.can_repair, e.is_active, d.name AS department
FROM employees e
JOIN departments d USING (department_id)
WHERE (%(is_active)s::boolean IS NULL OR is_active = %(is_active)s)
  AND (%(can_repair)s::boolean IS NULL OR can_repair = %(can_repair)s)
  AND (strpos(lower(full_name), lower(%(search)s)) > 0
       OR strpos(lower(email), lower(%(search)s)) > 0)
