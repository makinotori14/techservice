-- Исторический запрос до перехода на FastAPI: сохраняется для сопоставимости замеров.
SELECT * FROM (
    SELECT r.request_id, r.status, r.priority, r.description, r.created_at,
           e.inventory_number, e.model_name, c.name AS category,
           rm.building, rm.room_number,
           technician.full_name AS technician, result.outcome, result.conclusion
    FROM repair_requests r
    JOIN equipment e ON e.equipment_id = r.equipment_id
    JOIN rooms rm ON rm.room_id = e.room_id
    JOIN fault_categories c ON c.fault_category_id = r.fault_category_id
    LEFT JOIN request_participants assigned
        ON assigned.request_id = r.request_id AND assigned.role_in_request = 'TECHNICIAN'
    LEFT JOIN employees technician ON technician.employee_id = assigned.employee_id
    LEFT JOIN repair_results result ON result.request_id = r.request_id
    WHERE EXISTS (
        SELECT 1 FROM request_participants p
        WHERE p.request_id = r.request_id AND p.employee_id = %(employee_id)s
          AND p.role_in_request = %(role)s
    )
      AND (%(status)s::text IS NULL OR r.status = %(status)s)
      AND (%(date_from)s::date IS NULL OR r.created_at >= %(date_from)s::date)
      AND (%(date_to)s::date IS NULL OR r.created_at < %(date_to)s::date + 1)
) AS filtered
ORDER BY created_at DESC, request_id DESC
LIMIT %(limit)s OFFSET %(offset)s
