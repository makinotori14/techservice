-- Бизнес-функции жизненного цикла заявки: создание, назначение, работы,
-- завершение и отмена заявителем
--
-- Все функции SECURITY DEFINER: роль приложения не имеет прав на таблицы
-- repair_requests / request_participants / repair_works / repair_results,
-- поэтому запись возможна только через эти функции. Функции проверяют права
-- и состояние заявки, пишут связанные таблицы атомарно (тело функции - единый
-- блок транзакции вызывающего) и сигнализируют отказ исключением, которое
-- откатывает всю операцию
--
-- Автор операции передаётся в аудит и историю статусов через GUC
-- app.employee_id (читают триггеры в triggers.sql)
--
-- Чего функции не проверяют: существование категории неисправности, корректность
-- описания и приоритета, повторную активную заявку на оборудование, дубли ролей -
-- это контролируют ограничения БД (FK, CHECK, частичный уникальный индекс)

-- Создание заявки сотрудником, заявка со статусом NEW и запись заявителя
-- NULL / отсутствие приоритета означает использование DEFAULT столбца таблицы
CREATE FUNCTION public.create_request(
    p_reporter_id BIGINT,
    p_equipment_id BIGINT,
    p_fault_category_id BIGINT,
    p_description TEXT,
    p_priority VARCHAR DEFAULT NULL
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_request_id BIGINT;
BEGIN
    PERFORM set_config('app.employee_id', p_reporter_id::TEXT, TRUE);

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        WHERE e.employee_id = p_reporter_id AND e.is_active
    ) THEN
        RAISE EXCEPTION 'Заявитель не найден или деактивирован (employee_id=%)', p_reporter_id;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM equipment q
        WHERE q.equipment_id = p_equipment_id AND q.is_active
    ) THEN
        RAISE EXCEPTION 'Оборудование не найдено или выведено из эксплуатации (equipment_id=%)', p_equipment_id;
    END IF;

    IF p_priority IS NULL THEN
        INSERT INTO repair_requests (equipment_id, fault_category_id, description, status)
        VALUES (p_equipment_id, p_fault_category_id, p_description, 'NEW')
        RETURNING request_id INTO v_request_id;
    ELSE
        INSERT INTO repair_requests (equipment_id, fault_category_id, description, priority, status)
        VALUES (p_equipment_id, p_fault_category_id, p_description, p_priority, 'NEW')
        RETURNING request_id INTO v_request_id;
    END IF;

    INSERT INTO request_participants (request_id, role_in_request, employee_id)
    VALUES (v_request_id, 'REPORTER', p_reporter_id);

    RETURN v_request_id;
END;
$$;

-- Назначение исполнителя диспетчером: участники TECHNICIAN и DISPATCHER,
-- перевод статуса NEW в ASSIGNED
CREATE FUNCTION public.assign_request(
    p_request_id BIGINT,
    p_dispatcher_id BIGINT,
    p_technician_id BIGINT
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status VARCHAR(15);
BEGIN
    PERFORM set_config('app.employee_id', p_dispatcher_id::TEXT, TRUE);

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        WHERE e.employee_id = p_dispatcher_id AND e.is_active AND e.can_assign
    ) THEN
        RAISE EXCEPTION 'Диспетчер не найден, деактивирован или не имеет права назначения (employee_id=%)', p_dispatcher_id;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        WHERE e.employee_id = p_technician_id AND e.is_active AND e.can_repair
    ) THEN
        RAISE EXCEPTION 'Техник не найден, деактивирован или не имеет права ремонта (employee_id=%)', p_technician_id;
    END IF;

    -- Защита конкурентного назначения, блокируем строку заявки до конца
    -- транзакции и повторно проверяем состояние. Второе одновременное
    -- назначение ждёт освобождения блокировки и получает отказ здесь
    SELECT r.status INTO v_status
    FROM repair_requests r
    WHERE r.request_id = p_request_id
    FOR UPDATE;

    IF v_status IS NULL THEN
        RAISE EXCEPTION 'Заявка не найдена (request_id=%)', p_request_id;
    END IF;

    IF v_status <> 'NEW' THEN
        RAISE EXCEPTION 'Заявка уже обработана: ожидался статус NEW, текущий % (request_id=%)', v_status, p_request_id;
    END IF;

    INSERT INTO request_participants (request_id, role_in_request, employee_id)
    VALUES
        (p_request_id, 'TECHNICIAN', p_technician_id),
        (p_request_id, 'DISPATCHER', p_dispatcher_id);

    UPDATE repair_requests SET status = 'ASSIGNED' WHERE request_id = p_request_id;

    RETURN p_request_id;
END;
$$;

-- Регистрация выполненной работы назначенным техником, первая работа
-- переводит заявку ASSIGNED в IN_PROGRESS
CREATE FUNCTION public.add_repair_work(
    p_request_id BIGINT,
    p_technician_id BIGINT,
    p_work_kind VARCHAR,
    p_description TEXT,
    p_duration_minutes INTEGER
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status VARCHAR(15);
    v_work_id BIGINT;
BEGIN
    PERFORM set_config('app.employee_id', p_technician_id::TEXT, TRUE);

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        WHERE e.employee_id = p_technician_id AND e.is_active AND e.can_repair
    ) THEN
        RAISE EXCEPTION 'Сотрудник не найден, деактивирован или не имеет права ремонта (employee_id=%)', p_technician_id;
    END IF;

    -- Блокируем заявку, чтобы работа не записалась в параллельно закрываемую заявку
    SELECT r.status INTO v_status
    FROM repair_requests r
    WHERE r.request_id = p_request_id
    FOR UPDATE;

    IF v_status IS NULL THEN
        RAISE EXCEPTION 'Заявка не найдена (request_id=%)', p_request_id;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM request_participants p
        WHERE p.request_id = p_request_id
          AND p.role_in_request = 'TECHNICIAN'
          AND p.employee_id = p_technician_id
    ) THEN
        RAISE EXCEPTION 'Работы добавляет только назначенный техник заявки (employee_id=%)', p_technician_id;
    END IF;

    IF v_status NOT IN ('ASSIGNED', 'IN_PROGRESS') THEN
        RAISE EXCEPTION 'Работы допустимы в статусах ASSIGNED и IN_PROGRESS, текущий % (request_id=%)', v_status, p_request_id;
    END IF;

    INSERT INTO repair_works (request_id, work_kind, description, duration_minutes)
    VALUES (p_request_id, p_work_kind, p_description, p_duration_minutes)
    RETURNING work_id INTO v_work_id;

    IF v_status = 'ASSIGNED' THEN
        UPDATE repair_requests SET status = 'IN_PROGRESS' WHERE request_id = p_request_id;
    END IF;

    RETURN v_work_id;
END;
$$;

-- Завершение ремонта назначенным техником, фиксация результата и закрытие заявки
CREATE FUNCTION public.complete_request(
    p_request_id BIGINT,
    p_technician_id BIGINT,
    p_outcome VARCHAR,
    p_conclusion TEXT
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status VARCHAR(15);
BEGIN
    PERFORM set_config('app.employee_id', p_technician_id::TEXT, TRUE);

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        WHERE e.employee_id = p_technician_id AND e.is_active AND e.can_repair
    ) THEN
        RAISE EXCEPTION 'Сотрудник не найден, деактивирован или не имеет права ремонта (employee_id=%)', p_technician_id;
    END IF;

    SELECT r.status INTO v_status
    FROM repair_requests r
    WHERE r.request_id = p_request_id
    FOR UPDATE;

    IF v_status IS NULL THEN
        RAISE EXCEPTION 'Заявка не найдена (request_id=%)', p_request_id;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM request_participants p
        WHERE p.request_id = p_request_id
          AND p.role_in_request = 'TECHNICIAN'
          AND p.employee_id = p_technician_id
    ) THEN
        RAISE EXCEPTION 'Заявку закрывает только назначенный техник (employee_id=%)', p_technician_id;
    END IF;

    IF v_status <> 'IN_PROGRESS' THEN
        RAISE EXCEPTION 'Закрытие возможно из статуса IN_PROGRESS, текущий % (request_id=%)', v_status, p_request_id;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM repair_works w WHERE w.request_id = p_request_id) THEN
        RAISE EXCEPTION 'Закрытие требует хотя бы одной выполненной работы (request_id=%)', p_request_id;
    END IF;

    IF EXISTS (SELECT 1 FROM repair_results s WHERE s.request_id = p_request_id) THEN
        RAISE EXCEPTION 'Результат ремонта уже зафиксирован (request_id=%)', p_request_id;
    END IF;

    INSERT INTO repair_results (request_id, outcome, conclusion)
    VALUES (p_request_id, p_outcome, p_conclusion);

    UPDATE repair_requests SET status = 'CLOSED' WHERE request_id = p_request_id;

    RETURN p_request_id;
END;
$$;

-- Отмена заявки её заявителем: доступна только в статусе NEW, до назначения
-- техника. Переход NEW в CANCELLED разрешён триггером, история статуса и аудит
-- пишутся триггерами автоматически
CREATE FUNCTION public.cancel_request(
    p_request_id BIGINT,
    p_reporter_id BIGINT
) RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status VARCHAR(15);
BEGIN
    PERFORM set_config('app.employee_id', p_reporter_id::TEXT, TRUE);

    -- Блокируем строку заявки: параллельное назначение техника или вторая
    -- отмена той же заявки ждут блокировку и получают отказ
    SELECT r.status INTO v_status
    FROM repair_requests r
    WHERE r.request_id = p_request_id
    FOR UPDATE;

    IF v_status IS NULL THEN
        RAISE EXCEPTION 'Заявка не найдена (request_id=%)', p_request_id;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM request_participants p
        WHERE p.request_id = p_request_id
          AND p.role_in_request = 'REPORTER'
          AND p.employee_id = p_reporter_id
    ) THEN
        RAISE EXCEPTION 'Отменить заявку может только её заявитель (request_id=%)', p_request_id;
    END IF;

    IF v_status <> 'NEW' THEN
        RAISE EXCEPTION 'Отмена возможна только в статусе NEW, текущий % (request_id=%)', v_status, p_request_id;
    END IF;

    UPDATE repair_requests SET status = 'CANCELLED' WHERE request_id = p_request_id;

    RETURN p_request_id;
END;
$$;
