-- Общая операция создания: автор действия отделён от заявителя.
-- От своего имени может подать любой активный сотрудник, за другого - диспетчер.
CREATE OR REPLACE FUNCTION public.create_request_as(
    p_actor_id BIGINT,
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
    v_can_assign BOOLEAN;
BEGIN
    SELECT can_assign INTO v_can_assign FROM employees
    WHERE employee_id = p_actor_id AND is_active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Автор операции не найден или деактивирован';
    END IF;
    IF p_actor_id IS DISTINCT FROM p_reporter_id AND NOT v_can_assign THEN
        RAISE EXCEPTION 'Создать заявку за другого сотрудника может только диспетчер';
    END IF;

    PERFORM 1 FROM employees WHERE employee_id = p_reporter_id AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Заявитель не найден или деактивирован (employee_id=%)', p_reporter_id;
    END IF;
    PERFORM 1 FROM equipment WHERE equipment_id = p_equipment_id AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Оборудование не найдено или выведено из эксплуатации (equipment_id=%)', p_equipment_id;
    END IF;

    PERFORM set_config('app.employee_id', p_actor_id::TEXT, TRUE);
    -- NULL означает отсутствие значения: DEFAULT берётся только из таблицы.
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

-- Прежняя сигнатура сохраняется, в том числе для вызова без приоритета.
CREATE OR REPLACE FUNCTION public.create_request(
    p_reporter_id BIGINT,
    p_equipment_id BIGINT,
    p_fault_category_id BIGINT,
    p_description TEXT,
    p_priority VARCHAR DEFAULT NULL
) RETURNS BIGINT
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT public.create_request_as(
        p_reporter_id, p_reporter_id, p_equipment_id,
        p_fault_category_id, p_description, p_priority
    );
$$;
