-- Миграция 2: индексы очереди, работ заявки и участий сотрудника.

CREATE INDEX idx_requests_active_created_at
    ON repair_requests (created_at DESC)
    WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS');

CREATE INDEX idx_repair_works_request_id
    ON repair_works (request_id);

CREATE INDEX idx_request_participants_employee_id
    ON request_participants (employee_id);
