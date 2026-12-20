-- Обновление существующей БД без пересоздания таблиц и изменения данных.
-- Сигнатура сохраняется: CREATE OR REPLACE сохраняет владельца и права.
-- NULL / отсутствие приоритета означает использование DEFAULT столбца таблицы.
DO $migration$
BEGIN
    IF to_regprocedure('public.create_request(bigint,bigint,bigint,text,varchar)') IS NULL THEN
        RAISE EXCEPTION 'Сначала установите схему с функцией public.create_request'
            USING ERRCODE = 'undefined_function';
    END IF;

    IF to_regprocedure('public.create_request_as(bigint,bigint,bigint,bigint,text,varchar)') IS NOT NULL THEN
        -- В схеме с импортом заявки проходят общую проверку и блокировки.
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
        AS $function$
            SELECT public.create_request_as(
                p_reporter_id, p_reporter_id, p_equipment_id,
                p_fault_category_id, p_description, p_priority
            );
        $function$;
    ELSE
        -- Схема до появления create_request_as использует прежнюю реализацию.
        CREATE OR REPLACE FUNCTION public.create_request(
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
    END IF;
END;
$migration$;
