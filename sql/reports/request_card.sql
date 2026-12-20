-- Q1: карточки заявок через VIEW с JOIN оборудования, места, участников и результата.
-- Фильтры дат, сортировка и пагинация добавляются в backend.
SELECT request_id, status, priority, inventory_number, model_name,
       equipment_type, building, room_number, category, reporter,
       dispatcher, technician, created_at, outcome, conclusion, close_hours
FROM v_request_card
WHERE (%(status)s::text IS NULL OR status = %(status)s)
  AND (%(priority)s::text IS NULL OR priority = %(priority)s)
  AND strpos(lower(inventory_number), lower(%(inventory)s)) > 0
