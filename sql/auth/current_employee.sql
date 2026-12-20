SELECT e.employee_id, e.department_id, e.full_name, e.email,
       e.can_assign, e.can_repair, e.is_active
FROM auth_sessions s
JOIN employees e USING (employee_id)
WHERE s.token_hash = %s
  AND s.expires_at > CURRENT_TIMESTAMP
  AND e.is_active
