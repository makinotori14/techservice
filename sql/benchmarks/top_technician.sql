SELECT p.employee_id, e.full_name
FROM request_participants p
JOIN employees e ON e.employee_id = p.employee_id
WHERE p.role_in_request = 'TECHNICIAN'
GROUP BY p.employee_id, e.full_name
ORDER BY count(*) DESC, p.employee_id
LIMIT 1
