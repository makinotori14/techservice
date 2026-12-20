-- Q2: LEFT JOIN внутри VIEW сохраняет неназначенные заявки и заявки без результата.
SELECT request_id, status, priority, inventory_number, model_name,
       building, room_number, category, reporter, technician,
       created_at, outcome, conclusion
FROM v_request_card
WHERE (%(role)s = 'REPORTER' AND reporter_id = %(employee_id)s)
   OR (%(role)s = 'TECHNICIAN' AND technician_id = %(employee_id)s)
ORDER BY created_at DESC, request_id DESC
