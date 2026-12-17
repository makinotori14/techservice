-- Миграция структуры существующей БД: индексы частых путей чтения.
--
-- Добавляет три индекса - объекты схемы БД:
--   1. очередь активных заявок (Q1, «Диспетчерская») - частичный индекс
--      по дате создания только активных статусов;
--   2. работы по заявке (Q5, сводка mv_category_summary, проверка работ
--      при закрытии в complete_request) - индекс внешнего ключа;
--   3. участия сотрудника (Q2, «Мои заявки», «Мои ремонты») - индекс
--      внешнего ключа.
--
-- Изменяется только структура: создаются объекты схемы, строки таблиц
-- не затрагиваются, поэтому миграция не может привести к потере данных.
-- Повторный запуск безопасен: CREATE INDEX IF NOT EXISTS пропускает
-- уже существующие индексы. Для новой БД отдельный запуск не требуется:
-- те же индексы входят в первоначальную настройку sql/core/schema.sql.

CREATE INDEX IF NOT EXISTS idx_requests_active_created_at
    ON repair_requests (created_at DESC)
    WHERE status IN ('NEW', 'ASSIGNED', 'IN_PROGRESS');

CREATE INDEX IF NOT EXISTS idx_repair_works_request_id
    ON repair_works (request_id);

CREATE INDEX IF NOT EXISTS idx_request_participants_employee_id
    ON request_participants (employee_id);
